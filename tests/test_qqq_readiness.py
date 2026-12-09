import json
from pathlib import Path
import tempfile
import unittest

import numpy as np
import pandas as pd

from engine.research_freshness import schedule, session_state
from scripts import safe_price_update as safe
from scripts.publish_price_update import digest
from scripts.stage_research_update import stage
from scripts.verify_research_bundle import verify
from scripts.update_sma_ledger import json_scalar


class ReadinessTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.root = Path(self.dir.name)
        self.registry = self.root / "registry.csv"
        self.registry.write_text("ticker,enabled,technical_enabled\nX,1,1\n")
        self.archive = self.root / "initial.csv.gz"
        self.ledger = self.root / "prior.jsonl"
        self.now = pd.Timestamp("2026-12-09T18:00Z")
        self.eligible, _, _ = session_state(None, self.now)
        cal = schedule(2025, 2027).loc[:self.eligible]
        days = pd.DatetimeIndex(cal.index[-270:]).tz_localize(None)
        self.frames = {}
        for ticker in ("X", "SPY", "QQQ"):
            px = 100 + np.arange(len(days)) / 2
            self.frames[ticker] = pd.DataFrame(dict(
                date=days, ticker=ticker, open=px, high=px+1, low=px-1,
                close=px, adj_close=px, volume=100, dividends=0., splits=0., capital_gains=0.))

    def baseline(self, gap):
        pd.concat([f.iloc[:-gap if t == "QQQ" else -1]
                   for t, f in self.frames.items()]).to_csv(self.archive, index=False, compression="gzip")
        return digest(self.archive)

    def fetch(self, ticker, start):
        frame = self.frames[ticker]
        # Provider sometimes returns the running daily candle.
        unfinished = frame.tail(1).assign(date=self.eligible + pd.Timedelta(days=1))
        return pd.concat([frame.loc[frame.date >= start], unfinished], ignore_index=True)

    def test_completed_early_close_holiday_dst(self):
        for clock, latest, status in (
            ("2026-11-27T18:30Z", "2026-11-25", "PENDING"),
            ("2026-11-27T19:00Z", "2026-11-27", "CURRENT"),
            ("2026-11-29T20:00Z", "2026-11-27", "CURRENT"),
            ("2026-11-26T22:00Z", "2026-11-25", "CURRENT"),
            ("2026-07-14T20:59Z", "2026-07-13", "PENDING"),
            ("2026-07-14T21:00Z", "2026-07-14", "CURRENT"),
            ("2026-12-08T21:59Z", "2026-12-07", "PENDING"),
            ("2026-12-08T22:00Z", "2026-12-08", "CURRENT"),
            ("2026-12-09T13:00Z", "2026-12-08", "CURRENT"),
            ("2026-12-09T17:00Z", "2026-12-08", "CURRENT"),
        ):
            with self.subTest(clock=clock):
                end, _, state = session_state(latest, clock)
                self.assertEqual(str(end.date()), latest)
                self.assertEqual(state, status)

    def test_missing_sessions_and_replay(self):
        self.assertEqual(safe.registry_symbols(self.registry, True), ["QQQ", "SPY", "X"])
        with self.registry.open("a") as handle:
            handle.write("SPY,1,1\nQQQ,1,1\n")
        self.assertEqual(safe.registry_symbols(self.registry, True), ["QQQ", "SPY", "X"])
        for gap in (1, 11, 30):
            with self.subTest(gap=gap):
                checksum = self.baseline(gap)
                out = self.root / str(gap)
                info = stage(self.registry, self.archive, self.ledger, out, now=self.now, fetch=self.fetch)
                self.assertEqual(info["appended_rows"], gap + 2)
                self.assertEqual(digest(self.archive), checksum)
                self.assertEqual(str(self.eligible.date()), info["qqq_date"])
                replay = stage(self.registry, out / "daily_prices.csv.gz", out / "sma_strategy_ledger.jsonl",
                               self.root / f"replay{gap}", now=self.now, fetch=self.fetch)
                self.assertEqual(replay["appended_rows"], 0)
                self.assertEqual(info["files"], replay["files"])
                verify(out, self.archive, self.ledger)
                with (out / "sma_strategy_ledger.jsonl").open("ab") as file:
                    file.write(b"corrupt")
                with self.assertRaisesRegex(ValueError, "integrity"):
                    verify(out, self.archive, self.ledger)

    def test_failure_preserves_baseline(self):
        checksum = self.baseline(11)
        for kind in ("403", "429", "timeout", "empty", "partial", "revision"):
            def fetch(ticker, start):
                frame = self.fetch(ticker, start)
                if ticker != "QQQ":
                    return frame
                if kind in {"403", "429", "timeout"}:
                    raise OSError(kind)
                if kind == "empty":
                    return frame.iloc[:0]
                if kind == "partial":
                    return frame.loc[frame.date.ne(self.eligible - pd.Timedelta(days=1))]
                frame.loc[frame.date.eq(self.eligible - pd.Timedelta(days=19)), "open"] += 0.5
                return frame
            with self.subTest(kind=kind):
                target = self.root / kind
                with self.assertRaises(ValueError):
                    stage(self.registry, self.archive, self.ledger, target, now=self.now, fetch=fetch)
                self.assertEqual(digest(self.archive), checksum)
                self.assertFalse(self.ledger.exists())
                self.assertEqual(json.loads((target / "research_update.json").read_text())["result"], "ERROR")

    def test_json_strictness(self):
        obj = [np.int64(1), np.float64(2.5), np.bool_(True), pd.Timestamp("2026-12-09"), None]
        self.assertEqual(json.loads(json.dumps(obj, default=json_scalar, allow_nan=False)),
                         [1, 2.5, True, "2026-12-09T00:00:00", None])
        for bad in (np.float64(float("nan")), np.float32(float("inf")), pd.NA):
            with self.assertRaises((ValueError, TypeError)):
                json.dumps(bad, default=json_scalar, allow_nan=False)

    def test_freshness_stale_and_unverified(self):
        _, missing, status = session_state("2026-11-20", self.now)
        self.assertEqual((len(missing), status), (11, "STALE"))
        self.assertEqual(session_state("2026-12-09", self.now)[2], "UNVERIFIED")
