"""Validate incremental prices and stage a single v2.7.0 publication."""
import argparse
import json
from pathlib import Path

from engine.strategy_publication import META, file_hash, published_snapshot, write_publication
from scripts import safe_price_update as safe
from scripts.stage_research_update import stage as stage_prices
from scripts.verify_research_bundle import verify as verify_prices


def stage(registry, archive, ledger, previous_manifest, output, *, fetch=safe.fetch_one, now=None, retry_delays=()):
    previous_hash = file_hash(previous_manifest) if previous_manifest.exists() else None
    stage_prices(registry, archive, ledger, output, fetch=fetch, now=now, retry_delays=retry_delays)
    try:
        base = verify_prices(output, archive, ledger)
        report = write_publication(output / "daily_prices.csv.gz", output)
        _, verified = published_snapshot(output)
        if report != verified or report["source_archive_sha256"] != base["files"]["daily_prices.csv.gz"]:
            raise ValueError("QR data and publication prices differ")
        if previous_hash != (file_hash(previous_manifest) if previous_manifest.exists() else None):
            raise ValueError("Previous QR publication changed")
        verify_prices(output, archive, ledger)
        (output / "research_update.json").write_text(
            json.dumps({**base, "source_strategy_sha256": previous_hash}, indent=2)
        )
        return report
    except Exception as error:
        (output / META).unlink(missing_ok=True)
        (output / "research_update.json").write_text(json.dumps({"result": "ERROR", "error": str(error)}))
        raise


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("registry", "archive", "ledger", "previous-manifest", "out"):
        parser.add_argument("--" + key, type=Path, required=True)
    parser.add_argument("--retry", action="store_true")
    args = parser.parse_args()
    import pandas as pd
    from engine.research_freshness import session_state
    from scripts.provider_audit import Audit
    clock = pd.Timestamp.now(tz="UTC")
    cutoff, _, _ = session_state(None, clock)
    audit = Audit(args.out, clock, cutoff)
    def fetch(ticker, start):
        try:
            return safe.fetch_one(ticker, start, rate_retries=not args.retry,
                                  cutoff=cutoff, observe=audit.record)
        except ValueError as exc:
            if str(exc) == "Nonfinite prices":
                audit.sample(ticker)
            raise
    print(stage(args.registry, args.archive, args.ledger, args.previous_manifest, args.out, fetch=fetch, now=clock,
                retry_delays=(60, 180, 300) if args.retry else ()))
