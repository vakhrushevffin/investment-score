import unittest
import numpy as np
import pandas as pd
from engine.drawdown import history, summary


def series(values):
    return pd.Series(values,index=pd.date_range('2025-01-03',periods=len(values),freq='B'))


class DrawdownTests(unittest.TestCase):
    def test_growth_decline_and_recovery(self):
        self.assertEqual(summary(history(series([1,2,3])))['max_drawdown'], 0)
        falling = summary(history(series([100,75,50])))
        self.assertEqual(falling['max_drawdown'], -.5)
        self.assertEqual(falling['current_drawdown_usd'], -50)
        self.assertEqual(falling['recovery_required'], 1)
        healed = summary(history(series([100,60,120])))
        self.assertEqual(healed['current_drawdown'], 0)
        self.assertEqual(healed['underwater_sessions'], 0)
        self.assertEqual(healed['recovery_required'], 0)

    def test_ties_count_and_independent_cycles(self):
        prices = series([100,80,100,75,100,120,90])
        result = history(prices)
        self.assertEqual(result.hwm_date.iloc[3], prices.index[2])
        self.assertEqual(result.hwm_date.iloc[-1], prices.index[5])
        self.assertEqual(result.underwater_sessions.iloc[3], 1)
        self.assertEqual(result.underwater_days.iloc[1], 3)
        self.assertEqual(summary(result)['max_drawdown'], -.25)
        pd.testing.assert_frame_equal(result.iloc[:4], history(prices.iloc[:4]))

    def test_windows_and_short_history(self):
        s = pd.Series([200,160,100,75,60,50,40],
                      index=pd.to_datetime(['2020-01-02','2021-01-02','2022-01-02',
                                             '2023-01-02','2024-01-02','2025-01-02','2026-01-02']))
        out = summary(history(s))
        self.assertAlmostEqual(out['current_drawdown'], -.8)
        for years, hwm in [(1,50),(3,75),(5,160)]:
            self.assertAlmostEqual(out[f'max_drawdown_{years}y'], 40/hwm-1)
        self.assertIsNone(summary(history(s.iloc[-1:]))['max_drawdown_1y'])

    def test_invalid_marks_and_dates(self):
        for values in ([], [1,0], [-1,2], [np.nan,1], [np.inf]):
            with self.subTest(values=values), self.assertRaises(ValueError):
                history(series(values))
        with self.assertRaises(ValueError):
            history(series([1,2]).iloc[::-1])

    def test_three_models_independent(self):
        for values, expected in [([100,50],-.5),([50,100],0),([100,75],-.25)]:
            self.assertEqual(summary(history(series(values)))['current_drawdown'],expected)
