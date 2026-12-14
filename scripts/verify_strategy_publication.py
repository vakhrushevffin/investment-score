"""Check the complete candidate before applying its files to a branch."""
import argparse
import json
from pathlib import Path

from engine.strategy_publication import file_hash, published_snapshot
from scripts.verify_research_bundle import verify as verify_prices


def verify(candidate, data):
    base = verify_prices(candidate, data / "daily_prices.csv.gz",
                         data / "sma_strategy_ledger.jsonl")
    _, research = published_snapshot(candidate)
    old_manifest = data / "strategy_research.json"
    if research["source_archive_sha256"] != base["files"]["daily_prices.csv.gz"]:
        raise ValueError("QR manifest refers to a different candidate price archive")
    old_hash = file_hash(old_manifest) if old_manifest.exists() else None
    if old_hash != base["source_strategy_sha256"]:
        raise ValueError("Previous QR publication changed")
    if research["through"] != base["qqq_date"]:
        raise ValueError("Research and legacy publication dates differ")
    return research


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("--data", type=Path, default=Path("data"))
    options = parser.parse_args()
    print(json.dumps(verify(options.candidate, options.data), indent=2))
