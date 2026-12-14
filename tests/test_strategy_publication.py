import json
from pathlib import Path
import tempfile
import unittest

import pandas as pd

from engine.strategy_publication import JOURNAL, META, SNAPSHOT, file_hash, published_snapshot
from scripts.stage_strategy_research import stage
from scripts.verify_strategy_publication import verify
from scripts.safe_price_update import load_archive

ROOT = Path(__file__).resolve().parents[1]


class StrategyPublicationTests(unittest.TestCase):
    def test_increment_fallback_and_corruption(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            sample = load_archive(ROOT / "data/daily_prices.csv.gz")
            sample = sample.loc[sample.ticker.isin({"QQQ", "SPY", "AAPL"}) & sample.date.le("2026-12-11")]
            # Use the archived December 11 historical observation as a simulated provider.
            clock = pd.Timestamp("2026-12-14T13:00:00Z")
            baseline = root / "daily_prices.csv.gz"
            sample.loc[sample.date.lt("2026-12-11")].to_csv(baseline, index=False)
            original = file_hash(baseline)
            registry = root / "registry.csv"
            registry.write_text("ticker,enabled,technical_enabled\nAAPL,1,1\n")
            prior = root / "sma_strategy_ledger.jsonl"
            manifest = root / META

            def fetch(ticker, start):
                frame = sample.loc[sample.ticker.eq(ticker) & sample.date.ge(start)].copy()
                frame["capital_gains"] = frame.capital_gains.fillna(0.)
                return frame

            out = root / "valid"
            report = stage(registry, baseline, prior, manifest, out, fetch=fetch, now=clock)
            self.assertEqual(report["through"], "2026-12-11")
            self.assertEqual(json.loads((out / "research_update.json").read_text())["appended_rows"], 3)
            self.assertEqual(published_snapshot(out)[1], report)
            self.assertEqual(verify(out, root), report)
            replay = stage(registry, out / "daily_prices.csv.gz", out / "sma_strategy_ledger.jsonl",
                           out / META, root / "replay", fetch=fetch, now=clock)
            self.assertEqual(report, replay)

            def incomplete(ticker, start):
                return fetch(ticker, start).iloc[:-1]

            failed = root / "failed"
            with self.assertRaises(ValueError):
                stage(registry, baseline, prior, manifest, failed, fetch=incomplete, now=clock)
            self.assertFalse((failed / META).exists())
            self.assertEqual(published_snapshot(out)[1], report)
            self.assertEqual(verify(out, root), report)
            self.assertEqual(file_hash(baseline), original)
            (out / JOURNAL).write_bytes(b"invalid")
            with self.assertRaisesRegex(ValueError, "checksum"):
                published_snapshot(out)
            self.assertTrue((out / SNAPSHOT).is_file())
