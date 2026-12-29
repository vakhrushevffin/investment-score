"""Offline administrative CLI; use in a local/private checkout, never in Render."""
import argparse
import json
from pathlib import Path
from engine.qr006_review_queue import QUEUE, append, ingest, load, pending

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--queue", type=Path, default=QUEUE)
    sub = p.add_subparsers(dest="command", required=True)
    sub.add_parser("list")
    detect = sub.add_parser("ingest")
    detect.add_argument("diagnostic", type=Path)
    detect.add_argument("--evidence", required=True)
    detect.add_argument("--source-date", required=True)
    resolve = sub.add_parser("resolve")
    for name in ("ticker","reason","evidence","source_date"):
        resolve.add_argument(name)
    a = p.parse_args()
    if a.command == "list":
        print(json.dumps(pending(load(a.queue)), ensure_ascii=False, indent=2))
    elif a.command == "ingest":
        doc = json.loads(a.diagnostic.read_text(encoding="utf-8"))
        print("appended", ingest(a.queue, doc["rows"], doc.get("observations", []), a.evidence, a.source_date))
    else:
        print("appended", append(a.queue, [(a.ticker,a.reason,"RESOLVE",a.evidence,a.source_date)]))
if __name__ == "__main__":
    main()
