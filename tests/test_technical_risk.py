import unittest

import numpy as np
import pandas as pd

from engine.research_freshness import schedule
from engine.technical_risk import archive_signals, signals, volatility_stop, wilder


class TechnicalRiskTests(unittest.TestCase):
    def setUp(self):
        self.index = pd.DatetimeIndex(schedule(2025, 2026).index).tz_localize(None)[:260]

    def bars(self, prices):
        return pd.DataFrame({"high": prices + 2, "low": prices - 2, "close": prices,
                             "adj_close": prices, "volume": 100.}, index=self.index)

    def test_trends_and_flat_series(self):
        for drift, expected in ((1, True), (-1, False), (0, True)):
            bars = self.bars(400 + drift * np.arange(260))
            votes, _, _, cmf = signals(bars, pd.Series(100., index=self.index))
            for name in ("SMA200", "RS100/SPY", "VSTOP", "DMI14"):
                self.assertEqual(votes.iloc[-1][name], expected, (name, drift))
            self.assertEqual(votes.iloc[-1]["SPY"], True)
            self.assertEqual(cmf.iloc[-1], 0)
            self.assertEqual(votes.iloc[-1]["CMF21"], True)
            if drift == 0:
                self.assertEqual(votes.iloc[-1]["MACD"], True)

    def test_gap_and_expanding_atr_with_stop_reversal(self):
        bars = self.bars(np.r_[np.full(258, 100.), 65., 130.])
        votes = signals(bars, bars.adj_close)[0]
        self.assertEqual(votes.VSTOP.iloc[-3:].tolist(), [True, False, True])
        self.assertEqual(votes.MACD.iloc[-2:].tolist(), [False, True])
        tr = np.r_[np.full(20, 4.), 37., 67.]
        np.testing.assert_allclose(wilder(tr, 20)[-3:], [4, 5.65, 8.7175])

    def test_stop_equality_and_ratchet_in_both_directions(self):
        prices = [100, 102, 98, 97, 93, 97, 98]
        votes, stops = volatility_stop(prices, np.ones(7) * 2)
        np.testing.assert_array_equal(votes, [1, 1, 1, 0, 0, 0, 1])
        np.testing.assert_array_equal(stops, [96, 98, 98, 101, 97, 97, 94])

    def test_flat_candle_zero_range_and_zero_denominator(self):
        bars = self.bars(100.).assign(high=100., low=100.)
        votes, _, _, cmf = signals(bars, bars.adj_close)
        self.assertEqual(cmf.iloc[-1], 0)
        self.assertTrue(pd.isna(votes.DMI14.iloc[-1]))
        self.assertEqual(votes.VSTOP.iloc[-1], True)
        self.assertTrue(pd.isna(signals(bars.assign(volume=0), bars.adj_close)[0].CMF21.iloc[-1]))

    def test_volume_missing_invalid_and_zero_in_mixed_window(self):
        bars = self.bars(100.).assign(high=101., low=98.)
        for value in (np.nan, np.inf, -1, 0):
            broken = bars.copy()
            broken.loc[self.index[-14], "volume"] = value
            votes, _, _, cmf = signals(broken, bars.adj_close)
            if value == 0:
                self.assertAlmostEqual(cmf.iloc[-1], 1 / 3)
            else:
                self.assertTrue(pd.isna(votes.CMF21.iloc[-1]))
                self.assertFalse(votes.drop(columns="CMF21").iloc[-1].isna().any())

    def test_warmup(self):
        bars = self.bars(100.)
        votes = signals(bars, bars.adj_close)[0]
        expected = dict(SMA200=199, VSTOP=19, **{"RS100/SPY": 99},
                        MACD=33, DMI14=14, CMF21=20, SPY=199)
        self.assertEqual({name: column.first_valid_index() for name, column in votes.items()},
                         {name: self.index[i] for name, i in expected.items()})

    def test_split_and_distribution_preserve_coherent_scales(self):
        bars = self.bars(100 + np.arange(260.)).assign(low=lambda d: d.close - 4)
        adjusted = bars.copy()
        adjusted.loc[self.index[:220], ["high", "low", "close"]] *= 4
        adjusted.loc[self.index[:250], ["high", "low", "close"]] *= 1.125
        native = signals(bars, bars.adj_close)
        changed = signals(adjusted, bars.adj_close)
        pd.testing.assert_frame_equal(native[0], changed[0])
        np.testing.assert_allclose(native[3], changed[3], equal_nan=True)

    def test_repeat_and_prefix_are_identical(self):
        rng = np.random.default_rng(42)
        bars = self.bars(100 + rng.normal(size=260).cumsum())
        full = signals(bars, bars.adj_close)[0]
        pd.testing.assert_frame_equal(full, signals(bars, bars.adj_close)[0])
        for ix in (15, 50, 199, 221):
            prefix = bars.iloc[:ix]
            pd.testing.assert_frame_equal(full.iloc[:ix], signals(prefix, prefix.adj_close)[0])

    def test_calendar_stale_missing_spy_duplicate_and_unfinished(self):
        base = self.bars(100.).rename_axis("date").reset_index()
        archive = pd.concat([base.assign(ticker="AAA"), base.assign(ticker="SPY")])
        date = self.index[-1]
        now = date.tz_localize("UTC") + pd.Timedelta(days=1)
        current = archive_signals(archive, ("AAA", "MISSING"), now)[1]
        self.assertTrue(current["AAA"][0].loc[date].all())
        self.assertTrue(current["MISSING"][0].loc[date].drop("SPY").isna().all())
        early = archive_signals(archive, ("AAA",), date.tz_localize("UTC") + pd.Timedelta(hours=15))
        self.assertEqual(early[0], self.index[-2])
        no_spy_today = archive.loc[~(archive.ticker.eq("SPY") & archive.date.eq(date))]
        votes = archive_signals(no_spy_today, ("AAA",), now)[1]["AAA"][0]
        self.assertTrue(votes.loc[date, ["SPY", "RS100/SPY"]].isna().all())
        self.assertEqual(votes.loc[date, "SMA200"], True)
        duplicate = pd.concat([archive, archive.loc[archive.ticker.eq("AAA") & archive.date.eq(date)]])
        votes = archive_signals(duplicate, ("AAA",), now)[1]["AAA"][0]
        self.assertTrue(votes.loc[date].drop("SPY").isna().all())
        self.assertEqual(votes.loc[date, "SPY"], True)
        stale_date, stale = archive_signals(archive, ("AAA",), now + pd.Timedelta(days=6))
        self.assertTrue(stale["AAA"][0].loc[stale_date].isna().all())
