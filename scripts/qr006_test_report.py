"""Emit a bounded offline test artifact; no secrets, market rows, raw tracebacks or source files."""
import argparse
import hashlib
import importlib.metadata
import json
import os
import re
import sys
from pathlib import Path

def report(log, code, expected, out):
    text = Path(log).read_text(encoding="utf-8", errors="replace")
    # unittest prints the aggregate count and result as separate final lines.
    pattern = r"^Ran (\d+) tests? in (\d+(?:\.\d+)?)s\s*\n+(OK(?: \([^\n]*\))?|FAILED(?: \([^\n]*\))?)\s*$"
    found = re.search(pattern, text, flags=re.M)
    ran = int(found[1]) if found else None
    seconds = float(found[2]) if found else None
    outcome = found[3] if found else "NOT_RECOGNIZED"
    # A true PASS needs exact count, actual exit code, and no skips/expected failures.
    ids = re.findall(r"^(test_[A-Za-z0-9_]+ \([A-Za-z0-9_.]+\)) \.\.\.", text, re.M)
    fail_ids = re.findall(r"^(?:ERROR|FAIL): (test_[A-Za-z0-9_]+ \([A-Za-z0-9_.]+\))$",text,re.M)
    generic_warning = text.count("The 'generic' unit for NumPy timedelta is deprecated")
    passed = (code == 0 and ran == expected and outcome == "OK"
              and len(set(ids)) == expected and not fail_ids and generic_warning == 0)
    meta = {"status": "PASS" if passed else "FAIL", "expected": expected, "ran": ran,
            "seconds": seconds, "exit_code": code, "unittest_result": outcome,
            "github_sha": os.environ.get("GITHUB_SHA"), "github_ref": os.environ.get("GITHUB_REF"),
            "github_run_id": os.environ.get("GITHUB_RUN_ID"),
            "github_run_attempt": os.environ.get("GITHUB_RUN_ATTEMPT"),
            "python_version": sys.version.split()[0],
            "dependencies": {n:importlib.metadata.version(n) for n in
                ("numpy","pandas","streamlit","plotly","requests","yfinance","exchange-calendars")},
            "test_ids": ids, "failed_test_ids": fail_ids,
            "generic_timedelta_warning_count": generic_warning, "raw_log_included": False, "live_archiving_enabled": False}
    out = Path(out)
    out.mkdir(parents=True,exist_ok=True)
    summary = f"QR-006 OFFLINE REGRESSION\nSTATUS: {meta['status']}\nEXPECTED: {expected}\nRAN: {ran}\nEXIT CODE: {code}\nUNITTEST: {outcome}\nSECONDS: {seconds}\n"
    for name, data in (("summary.txt",summary),("results.json",json.dumps(meta,indent=2)+"\n")):
        (out/name).write_text(data,encoding="utf-8")
    (out/"SHA256SUMS").write_text("".join(f"{hashlib.sha256((out/n).read_bytes()).hexdigest()}  {n}\n" for n in ("results.json","summary.txt")),encoding="utf-8")
    print(summary,end="")
    return 0 if passed else 1

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--log",required=True)
    p.add_argument("--exit-code",required=True,type=int)
    p.add_argument("--expected",required=True,type=int)
    p.add_argument("--out",required=True)
    a=p.parse_args()
    raise SystemExit(report(a.log,a.exit_code,a.expected,a.out))

if __name__=="__main__":
    main()
