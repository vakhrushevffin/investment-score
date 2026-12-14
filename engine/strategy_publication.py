"""Verified QQQ input and independent QR operation journal."""
from hashlib import file_digest
import json
from pathlib import Path

import pandas as pd

from engine import strategy_research as qr

META = "strategy_research.json"
SNAPSHOT = "strategy_research_qqq.csv.gz"
JOURNAL = "strategy_research_operations.csv.gz"


def file_hash(path):
    with path.open("rb") as handle:
        return file_digest(handle, "sha256").hexdigest()


def write_publication(archive: Path, output: Path):
    source_hash = file_hash(archive)
    prices = qr.load_qqq(archive)
    end = str(prices.date.max())
    q = qr.prepare(prices, qr.START, end)
    snapshot = output / SNAPSHOT
    fields = ["ticker", "date", *q.columns]
    prices[fields].sort_values("date").to_csv(
        snapshot, index=False, compression={"method": "gzip", "mtime": 0}, float_format="%.17g"
    )
    # Bind calculations to the serialized input read back by the application.
    q = read_snapshot(snapshot, qr.START, end)
    journal = pd.concat([item[1] for rate in qr.RATES
                         for item in qr.run(q, rate, end=end).values()], ignore_index=True)
    journal_path = output / JOURNAL
    journal.to_csv(journal_path, index=False, compression={"method": "gzip", "mtime": 0})
    qr.require(file_hash(archive) == source_hash, "Price archive changed during QR calculation")
    report = {"contract": qr.CONTRACT, "methodology": qr.METHODOLOGY, "source_archive_sha256": source_hash,
              "start": qr.START, "through": end,
              "files": {name: file_hash(output / name) for name in (SNAPSHOT, JOURNAL)}}
    (output / META).write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    return report


def read_snapshot(path, start, end):
    return qr.prepare(pd.read_csv(path, float_precision="round_trip"), start, end)


def published_snapshot(directory):
    report = json.loads((directory / META).read_text())
    qr.require(report["contract"] == qr.CONTRACT and report["methodology"] == qr.METHODOLOGY
               and report["start"] == qr.START, "Unknown publication contract")
    for name in (SNAPSHOT, JOURNAL):
        qr.require(file_hash(directory / name) == report["files"][name], f"Publication checksum: {name}")
    return directory / SNAPSHOT, report
