import hashlib
import os
from pathlib import Path
import unittest

import numpy as np
import pandas as pd

from engine import strategy_research as qr

ROOT = Path(__file__).parent / "fixtures/qr001"
ABSOLUTE = 1e-9
RELATIVE = 3e-12


class ResearchValidation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        for line in (ROOT / "SHA256SUMS").read_text().splitlines():
            digest, name = line.split()
            if hashlib.sha256((ROOT / name).read_bytes()).hexdigest() != digest:
                raise ValueError(f"Fixture hash mismatch: {name}")
        cls.raw = qr.load_qqq(ROOT / "qqq.csv.gz")
        cls.q = qr.prepare(cls.raw, qr.START, qr.END)

    def test_reference_scenarios(self):
        self.assertEqual(len(self.q), 6981)
        frames = [
            pd.read_csv(ROOT / name, float_precision="round_trip")
            for name in ("daily_equity.csv.gz", "exposure_history.csv.gz",
                         "virtual_operations.csv.gz", "model_comparison.csv")
        ]
        rows = []
        for rate in qr.RATES:
            for model, (daily, operations, stats, _) in qr.run(self.q, rate).items():
                with self.subTest(model=model, rate=rate):
                    stamp = {"Model_ID": model, "Cost_bps": rate}
                    observed = [daily.reset_index().rename(columns={"date": "Date"}).assign(**stamp),
                                daily.reset_index().rename(columns={"date": "Date"}).assign(**stamp),
                                operations, pd.DataFrame([dict(stats, **stamp)])]
                    totals = []
                    for ref, calculated in zip(frames, observed, strict=True):
                        target = ref.loc[ref.Model_ID.eq(model) & ref.Cost_bps.eq(rate)].reset_index(drop=True)
                        actual = calculated.loc[:, target.columns].reset_index(drop=True)
                        maximum = 0.
                        for col in target:
                            a, b = actual[col], target[col]
                            if pd.api.types.is_datetime64_any_dtype(a):
                                a = a.dt.strftime("%Y-%m-%d")
                            if pd.api.types.is_float_dtype(b):
                                np.testing.assert_allclose(a, b, rtol=RELATIVE, atol=ABSOLUTE,
                                                           err_msg=f"{model}/{rate} {col}")
                                maximum = max(maximum, (a-b).abs().max(skipna=True) or 0)
                            else:
                                pd.testing.assert_series_equal(a, b, check_dtype=False, check_exact=True)
                        totals.append(maximum)
                    self.assertEqual(len(daily), 6774)
                    rows.append([model, rate, len(daily), len(operations), *totals, stats["End_USD"],
                                 stats["CAGR"], stats["Max_Drawdown"], stats["Calmar"]])
        self.assertEqual(len(rows), 20)
        if output := os.environ.get("QR_VALIDATION_CSV"):
            pd.DataFrame(rows, columns=["model", "bps", "sessions", "operations", "max_daily_delta",
                                        "max_exposure_delta", "max_operations_delta", "max_metrics_delta",
                                        "capital", "cagr", "max_dd", "calmar"]).to_csv(output, index=False)

    def test_prefix_and_indicator_boundaries(self):
        signals = qr.signals(self.q)
        part = self.q.loc[:"2009-12-31"]
        pd.testing.assert_frame_equal(signals.loc[part.index], qr.signals(part))
        _, date = part.index[[0, -1]]
        full, trades, _, _ = qr.run(self.q, 0)["M4"]
        prefix, prior_trades, _, _ = qr.run(part, 0, end=str(date.date()))["M4"]
        pd.testing.assert_frame_equal(prefix, full.loc[:date])
        pd.testing.assert_frame_equal(prior_trades, trades.loc[trades.Date.le(date)])
        flat = self.q.iloc[:230].assign(close=50., dividends=0.)
        self.assertTrue(qr.signals(flat).M4.iloc[199:].eq(1).all())
        missing = flat.copy()
        missing.iloc[-2, missing.columns.get_loc("dividends")] = np.nan
        self.assertTrue(np.isnan(qr.signals(missing).M4.iloc[-1]))

    def test_invalid_prices_fail_closed(self):
        for invalid in (
            self.raw.drop(index=210),
            pd.concat([self.raw, self.raw.iloc[[210]]]),
            self.raw.assign(open=np.nan),
            self.raw.assign(capital_gains=1.),
        ):
            with self.assertRaises(ValueError):
                qr.prepare(invalid, qr.START, qr.END)
