"""Use the production ticker validation loop with controlled upstream failures."""
from collections import Counter
from pathlib import Path
import tempfile
import unittest

import numpy as np
import pandas as pd

from scripts import safe_price_update as safe


class YFRateLimitError(Exception):
    pass


class ReleaseRetryTests(unittest.TestCase):
    def check(self, failures, expected, waits, success=True):
        dates = pd.to_datetime(["2026-12-14", "2026-12-15", "2026-12-16", "2026-12-17"])
        symbols = ("AAPL", "MSFT", "QQQ", "SPY")
        full = pd.DataFrame([
            dict(ticker=ticker, date=day, open=10, high=11, low=9, close=10, adj_close=10,
                 volume=100, dividends=0, splits=0, capital_gains=0)
            for ticker in symbols for day in dates
        ])
        calls, sleeps = Counter(), []
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            reg, baseline, output = root/"registry.csv", root/"source.csv", root/"stage"
            pd.DataFrame(dict(ticker=["AAPL","MSFT"], enabled=True, technical_enabled=True)).to_csv(reg,index=False)
            full.loc[full.date.lt(dates[-1])].to_csv(baseline, index=False)
            before = baseline.read_bytes()

            def fetch(ticker, start):
                calls[ticker] += 1
                bars = full.loc[full.ticker.eq(ticker)].copy()
                planned = failures.get(ticker, ())
                index = calls[ticker]-1
                if index < len(planned):
                    issue = planned[index]
                    if isinstance(issue, Exception):
                        raise issue
                    if issue == "nan":
                        bars.loc[bars.index[-1], "adj_close"] = np.nan
                    elif issue == "inf":
                        bars["volume"] = np.inf
                    elif issue == "ohlc":
                        bars["high"] = 4
                    elif issue == "stale":
                        bars = bars.iloc[:-1]
                return bars

            code = safe.run(reg, baseline, output, 45, 7, fetch, research=True,
                            now="2026-12-18T06:00Z", retry_delays=(60,180,300), sleep=sleeps.append)
            self.assertEqual(code, 0 if success else 1)
            self.assertEqual(baseline.read_bytes(), before)
            self.assertEqual((output/"candidate_daily_prices.csv.gz").exists(), success)
            self.assertEqual(calls, Counter({t: expected.get(t, 1) for t in symbols}))
            self.assertEqual(sleeps, waits)

    def test_first_attempt(self):
        self.check({}, {}, [])

    def test_retries_and_selectivity(self):
        self.check({"AAPL": ["nan"], "MSFT": [TimeoutError(), YFRateLimitError()],
                    "SPY": ["ohlc", "inf", "stale"]},
                   {"AAPL":2,"MSFT":3,"SPY":4}, [60,180,300])

    def test_all_fail_then_recover(self):
        tickers = ("AAPL","MSFT","QQQ","SPY")
        self.check({ticker:["nan"] for ticker in tickers}, {ticker:2 for ticker in tickers}, [60])

    def test_exhaustion(self):
        self.check({"AAPL":["nan"]*4}, {"AAPL":4}, [60,180,300], False)

    def test_permanent_failure_is_not_retried(self):
        self.check({"AAPL":[ValueError("Missing provider field dividends")]}, {}, [], False)
