"""Build a verified publication bundle. The caller publishes one Git commit."""
import argparse
import json
from pathlib import Path
import shutil

import pandas as pd

from scripts import publish_price_update as publisher, safe_price_update as safe
from scripts.update_sma_ledger import current_records, digest, update
from engine.research_instruments import RESEARCH
from engine.sma_strategy import prepare


def stage(registry, archive, prior_ledger, output, *, fetch=safe.fetch_one, now=None, retry_delays=()):
    clock = pd.Timestamp.now(tz="UTC") if now is None else pd.Timestamp(now)
    output.mkdir(parents=True, exist_ok=False)
    source_hash = None
    try:
        source_hash = publisher.digest(archive)
        ledger_hash = publisher.digest(prior_ledger) if prior_ledger.exists() else None
        if safe.run(registry, archive, output, 45, 7, fetch, research=True, now=clock, retry_delays=retry_delays):
            raise ValueError("Price loader failed; see errors.csv")
        verifier = safe.verification_fetch(fetch, output / "verification_attempts.jsonl", retry_delays) if retry_delays else fetch
        report = publisher.validate(archive, registry, output, source_hash, clock, verifier, research=True)
        price = output / "daily_prices.csv.gz"
        shutil.copyfile(output / "publish_daily_prices.csv.gz" if
                        report["appended_rows"] or report["revised_rows"] else archive, price)
        ledger = output / "sma_strategy_ledger.jsonl"
        if prior_ledger.exists():
            shutil.copyfile(prior_ledger, ledger)
        data = safe.load_archive(price)
        update(data, ledger, [RESEARCH])
        checkpoint = current_records(ledger, RESEARCH)[RESEARCH]
        q = prepare(data, RESEARCH)
        if checkpoint["hash"] != digest(q) or checkpoint["through"] != str(q.index[-1].date()):
            raise ValueError("Ledger checkpoint does not match prices")
        if (publisher.digest(archive) != source_hash or
                (publisher.digest(prior_ledger) if prior_ledger.exists() else None) != ledger_hash):
            raise ValueError("Baseline changed during staging")
        stats = {**report, "source_ledger_sha256": ledger_hash, "qqq_date": checkpoint["through"],
                 "success_utc": clock.isoformat(), "source_archive_sha256": source_hash,
                 "files": {p.name: publisher.digest(p) for p in (price, ledger)}}
        (output / "research_update.json").write_text(json.dumps(stats, indent=2))
    except Exception as error:
        (output / "research_update.json").write_text(json.dumps(
            {"result": "ERROR", "attempt": clock.isoformat(), "source_archive_sha256": source_hash,
             "error": str(error)[:500]}, indent=2))
        raise
    return stats


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    for arg in ("registry", "archive", "ledger", "out"):
        p.add_argument(f"--{arg}", type=Path, required=True)
    a = p.parse_args()
    stage(a.registry, a.archive, a.ledger, a.out)
