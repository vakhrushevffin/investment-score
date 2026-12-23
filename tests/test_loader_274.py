from pathlib import Path
from tempfile import TemporaryDirectory
from collections import Counter
import unittest
import pandas as pd
from scripts.safe_price_update import run


class BatchTests(unittest.TestCase):
    def simulate(self, persistent):
        stocks = ["A%03d" % i for i in range(102)]
        days = pd.to_datetime(["2026-12-17","2026-12-18","2026-12-21","2026-12-22"])
        calls, waits = Counter(), []
        def bars(symbol):
            return pd.DataFrame(dict(date=days,ticker=symbol,open=10,high=11,low=9,
                close=10.,adj_close=10.,volume=100,dividends=0,splits=0,capital_gains=0))
        def source(symbol,start):
            calls[symbol]+=1
            frame=bars(symbol)
            if persistent or sum(calls.values())<=5:
                frame.loc[3,["close","adj_close"]]=float("nan")
            return frame
        with TemporaryDirectory() as d:
            root=Path(d)
            reg,base,out=root/"reg.csv",root/"old.csv",root/"out"
            pd.DataFrame(dict(ticker=stocks,enabled=True,technical_enabled=True)).to_csv(reg,index=False)
            pd.concat([bars(x).iloc[:3] for x in stocks+["QQQ","SPY"]]).to_csv(base,index=False)
            original=base.read_bytes()
            status=run(reg,base,out,45,7,source,research=True,now="2026-12-23T06:37Z",
                       retry_delays=(30,),sleep=waits.append)
            self.assertEqual(waits,[30])
            self.assertEqual(base.read_bytes(),original)
            self.assertEqual(status,int(persistent))
            self.assertEqual((out/"candidate_daily_prices.csv.gz").exists(),not persistent)
            self.assertEqual(sum(calls.values()),10 if persistent else 109)
            checks=pd.read_csv(out/"ticker_checks.csv")
            self.assertEqual(checks.status.value_counts().to_dict(),
                             {"FAIL":5,"SKIPPED":99} if persistent else {"PASS":104})

    def test_outage(self):
        self.simulate(True)

    def test_recovery(self):
        self.simulate(False)
