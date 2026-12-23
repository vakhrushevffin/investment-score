import unittest
from unittest.mock import patch, Mock
from pathlib import Path
from tempfile import TemporaryDirectory
import pandas as pd
from scripts.safe_price_update import fetch_one
from scripts.provider_audit import Audit
from engine.research_freshness import session_state

class Loader(unittest.TestCase):
    def setUp(self):
        d=TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.day=pd.Timestamp("2026-12-22")
        self.audit=Audit(Path(d.name),"2026-12-23T06:37Z",self.day)
        self.frame=pd.DataFrame({"Open":2,"High":3,"Low":1,"Close":[2,None],
          "Adj Close":[2,None],"Volume":10,"Stock Splits":0,"Dividends":0},
          index=pd.date_range(self.day,periods=2,tz="America/New_York",name="Date"))

    def fetch(self):
        with patch("yfinance.Ticker") as t, patch("time.sleep"):
            h=t.return_value.history
            h.return_value=self.frame
            result=fetch_one("TEST","2026-12-01",cutoff=self.day,observe=self.audit.record)
            self.assertEqual(h.call_args.kwargs["end"],"2026-12-23")
            return result

    def test_extra(self):
        self.assertEqual(self.fetch().date.tolist(),[self.day])
        self.assertIn('"excluded": 1',self.audit.path.read_text())

    def test_missing_required(self):
        self.frame.iloc[0,3:5]=float("nan")
        with self.assertRaisesRegex(ValueError,"Nonfinite prices"):
            self.fetch()

    def test_clock(self):
        for stamp in ["2026-12-23T06:37Z","2026-12-23T08:32Z"]:
            self.assertEqual(session_state(None,stamp)[0],self.day)
        self.assertEqual(str(session_state(None,"2026-12-22T21:59Z")[0].date()),"2026-12-21")

    def test_probe(self):
        with patch("requests.get",side_effect=TimeoutError) as g:
            for t in ["A","A","B","C","D"]:
                self.audit.sample(t)
            self.assertEqual(g.call_count,3)
            self.assertIn("TimeoutError",self.audit.path.read_text())
