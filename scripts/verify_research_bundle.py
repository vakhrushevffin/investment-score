"""Verify bundle files before staging them together in a single Git commit."""
import argparse
import json
from pathlib import Path

from scripts.publish_price_update import digest
from scripts.safe_price_update import load_archive
from scripts.update_sma_ledger import current_records, digest as price_digest
from engine.research_instruments import RESEARCH
from engine.sma_strategy import prepare


def verify(directory, baseline, baseline_ledger=None):
    report = json.loads((directory / "research_update.json").read_text())
    if report["result"] != "PASS" or digest(baseline) != report["source_archive_sha256"]:
        raise ValueError("Bundle failed or was built against a different baseline")
    if baseline_ledger is not None:
        actual = digest(baseline_ledger) if baseline_ledger.exists() else None
        if actual != report["source_ledger_sha256"]:
            raise ValueError("Baseline ledger changed")
    files = {"daily_prices.csv.gz", "sma_strategy_ledger.jsonl"}
    if report["files"].keys() != files or any(
            digest(directory / name) != report["files"][name] for name in files):
        raise ValueError("Bundle file integrity check failed")
    frame = load_archive(directory / "daily_prices.csv.gz")
    q = prepare(frame, RESEARCH)
    checkpoint = current_records(directory / "sma_strategy_ledger.jsonl", RESEARCH)[RESEARCH]
    if checkpoint["hash"] != price_digest(q) or checkpoint["through"] != str(q.index[-1].date()):
        raise ValueError("Ledger/price mismatch")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("--baseline-ledger", type=Path)
    args = parser.parse_args()
    verify(args.directory, args.baseline, args.baseline_ledger)
