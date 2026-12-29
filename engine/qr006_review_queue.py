"""Persistent, metadata-only review ledger. No market fetches or financial authorization."""
import hashlib
import json
import os
import re
import tempfile
from datetime import date, datetime, timezone
from pathlib import Path
from engine.corporate_actions_review import review_rows

REASONS = frozenset(("UNRESOLVED_RECONCILIATION", "UNKNOWN_EVENT",
                     "INVALID_COMPARISON", "PRICE_DISCREPANCY"))
TOKEN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:/-]{0,159}\Z")
TICKER = re.compile(r"[A-Z0-9][A-Z0-9.-]{0,19}\Z")
ZERO = "0" * 64
FIELDS = {"ticker", "reason", "action", "evidence", "source_date",
          "recorded_utc", "previous", "sha256"}
QUEUE = Path(__file__).resolve().parents[1] / "data" / "qr006_review_queue.jsonl"

def digest(row):
    return hashlib.sha256(json.dumps(row, sort_keys=True, separators=(",", ":"),
                                     ensure_ascii=True).encode()).hexdigest()

def validate(rows):
    state, seen, head = {}, set(), ZERO
    for i, row in enumerate(rows):
        if not isinstance(row, dict) or set(row) != FIELDS:
            raise ValueError("invalid ledger schema")
        if row["previous"] != head or row["sha256"] != digest({k:v for k,v in row.items() if k!="sha256"}):
            raise ValueError("ledger hash mismatch")
        ticker, reason, action, evidence = (row[k] for k in ("ticker","reason","action","evidence"))
        if not isinstance(ticker, str) or not TICKER.fullmatch(ticker) or reason not in REASONS:
            raise ValueError("invalid issue")
        if not isinstance(evidence, str) or not TOKEN.fullmatch(evidence):
            raise ValueError("evidence must be a reference token, not raw data")
        date.fromisoformat(row["source_date"])
        ts = row["recorded_utc"]
        if ts is None:
            if (i != 0 or (ticker, reason, action, evidence, row["source_date"]) !=
                    ("HON", "UNRESOLVED_RECONCILIATION", "OPEN",
                     "user-diagnostic-v4.3-2026-12-29", "2026-12-29")):
                raise ValueError("missing UTC")
        elif datetime.fromisoformat(ts).utcoffset() != timezone.utc.utcoffset(None):
            raise ValueError("UTC required")
        key = (ticker, reason)
        event = key + (action, evidence, row["source_date"])
        if event in seen:
            raise ValueError("duplicate event")
        seen.add(event)
        old = state.get(key)
        if action == "OPEN":
            if old is not None: raise ValueError("duplicate issue")
        elif action == "REOPEN":
            if old is None or old["action"] != "RESOLVE": raise ValueError("not resolved")
        elif action == "RESOLVE":
            if old is None or old["action"] == "RESOLVE" or evidence == old["evidence"]:
                raise ValueError("resolution requires new evidence")
        elif action == "OBSERVE":
            if old is None or old["action"] == "RESOLVE": raise ValueError("not open")
        else: raise ValueError("invalid action")
        state[key] = row
        head = row["sha256"]
    return state

def load(path=QUEUE):
    path = Path(path)
    if path.is_symlink(): raise ValueError("symlink ledger")
    raw = path.read_text(encoding="utf-8")
    rows = [json.loads(line) for line in raw.splitlines()]
    if not rows: raise ValueError("empty ledger; restore from version control")
    validate(rows)
    return rows

def pending(rows):
    return [row for _, row in sorted(validate(rows).items()) if row["action"] != "RESOLVE"]

def append(path, changes):
    """POSIX single-writer lock, atomic replacement, fsync; preserves existing bytes."""
    import fcntl
    path = Path(path)
    lock = path.with_name(path.name + ".lock")
    fd = os.open(lock, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        rows = load(path)
        original = path.read_bytes()
        if not original.endswith(b"\n"): raise ValueError("missing record terminator")
        added = []
        for ticker, reason, action, evidence, source_date in changes:
            matches = [r for r in rows if (r["ticker"],r["reason"],r["evidence"],r["source_date"]) ==
                       (ticker,reason,evidence,source_date)]
            if matches and (action == "DETECT" or any(r["action"] == action for r in matches)):
                continue
            old = validate(rows).get((ticker,reason))
            if action == "DETECT":
                action = "OPEN" if old is None else ("REOPEN" if old["action"] == "RESOLVE" else "OBSERVE")
            row = dict(ticker=ticker,reason=reason,action=action,evidence=evidence,source_date=source_date,
                       recorded_utc=datetime.now(timezone.utc).isoformat(),previous=rows[-1]["sha256"])
            row["sha256"] = digest(row)
            rows.append(row)
            validate(rows)
            added.append(row)
        if not added: return 0
        fd2, tmp = tempfile.mkstemp(dir=path.parent, prefix=".qr006-")
        try:
            with os.fdopen(fd2, "wb") as out:
                out.write(original)
                for row in added:
                    out.write((json.dumps(row, sort_keys=True)+"\n").encode())
                out.flush()
                os.fsync(out.fileno())
            os.replace(tmp, path)
            dirfd = os.open(path.parent, os.O_RDONLY)
            try: os.fsync(dirfd)
            finally: os.close(dirfd)
        finally:
            Path(tmp).unlink(missing_ok=True)
        return len(added)
    finally:
        os.close(fd)

def ingest(path, rows, observations, evidence, source_date):
    reviewed = review_rows(rows, observations)
    return append(path, [(r["ticker"], reason, "DETECT", evidence, source_date)
                         for r in reviewed for reason in r["reasons"]])

def warning_text(path=QUEUE, *, rows=None):
    items = pending(load(path) if rows is None else rows)
    if items:
        return "Требует проверки: " + ", ".join(sorted({r["ticker"] for r in items}))
    return "Нет открытых исключений. Полнота данных не подтверждена."
