import unittest
from unittest.mock import Mock, patch
import pandas as pd
from scripts.daily_history import DailyHistory


class AlternateTests(unittest.TestCase):
    def setUp(self):
        self.source = DailyHistory("2026-12-22",Mock())
        self.frame = pd.DataFrame({"Open":2,"High":3,"Low":1,"Close":2.,
           "Adj Close":1.8,"Volume":100,"Stock Splits":0.,"Dividends":0.},
           index=pd.DatetimeIndex(["2026-12-18","2026-12-21","2026-12-22","2026-12-23"],
                                  tz="America/New_York",name="Date"))
        self.bad = self.frame.copy()
        self.bad.iloc[2,3:5]=float("nan")
        p=patch("yfinance.Ticker")
        self.history=p.start().return_value.history
        self.addCleanup(p.stop)
        s=patch("time.sleep")
        s.start()
        self.addCleanup(s.stop)

    def load(self):
        return self.source("AAPL","2026-12-21")

    def test_dual_gap_13(self):
        self.history.side_effect=[self.bad,self.bad]
        with self.assertRaisesRegex(ValueError,"Nonfinite prices"):
            self.load()
        self.assertEqual(self.history.call_count,2)

    def test_window_and_full_replacement(self):
        self.history.side_effect=[self.bad,self.frame,self.frame]
        out=self.load()
        self.assertEqual(len(out),2)
        self.assertEqual(out.iloc[-1].adj_close,1.8)
        self.assertEqual(out.iloc[-1].close,2.)
        self.source("AAPL","2026-12-18")
        self.assertEqual([x.kwargs.get("period") for x in self.history.call_args_list],
                         [None,"3mo","6mo"])

    def test_missing_day(self):
        self.history.return_value=self.frame.iloc[:2]
        with self.assertRaisesRegex(ValueError,"Incomplete"):
            self.load()

    def test_normal(self):
        self.history.return_value=self.frame
        self.load()
        self.assertEqual(self.history.call_count,1)

    def test_network(self):
        self.history.side_effect=TimeoutError
        with self.assertRaises(TimeoutError):
            self.load()
        self.assertEqual(self.history.call_count,1)

    def test_full(self):
        self.history.side_effect=[self.bad,self.frame]
        self.source("AAPL","1999-01-01")
        self.assertEqual(self.history.call_args.kwargs["period"],"max")
