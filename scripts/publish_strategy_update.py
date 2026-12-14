"""Publish a verified v2.7.0 candidate as one commit on the target ref."""
import argparse
import json
import re
from pathlib import Path
import shutil
import subprocess

from engine.strategy_publication import JOURNAL, META, SNAPSHOT, file_hash
from scripts.verify_strategy_publication import verify

TARGET_REF = "refs/heads/investment-score-v2.7.0"
CONTENT = ("daily_prices.csv.gz", "sma_strategy_ledger.jsonl", META, SNAPSHOT, JOURNAL)
REPORT = "research_update.json"


def publish(candidate, repository, expected_sha):
    def git(*args):
        return subprocess.check_output(["git", *args], cwd=repository, text=True).strip()

    if not re.fullmatch(r"[0-9a-f]{40}", expected_sha) or git("rev-parse", "HEAD") != expected_sha:
        raise ValueError("Checkout does not match the recorded base SHA")
    if git("status", "--porcelain", "--untracked-files=no"):
        raise ValueError("Tracked working tree or index has changes")
    data = repository / "data"
    verified = verify(candidate, data)
    git("fetch", "--no-tags", "origin", TARGET_REF)
    if git("rev-parse", "FETCH_HEAD") != expected_sha:
        raise ValueError("Remote target branch changed since staging")
    paths = [f"data/{name}" for name in (*CONTENT, REPORT)]
    if all((data / name).is_file() and file_hash(data / name) == file_hash(candidate / name)
           for name in CONTENT):
        return {"result": "UNCHANGED", "base": expected_sha, "head": expected_sha,
                "target_ref": TARGET_REF, "qqq_date": verified["through"]}

    for name in (*CONTENT, REPORT):
        shutil.copyfile(candidate / name, data / name)
    git("add", "--", *paths)
    git("-c", "user.name=github-actions[bot]",
        "-c", "user.email=41898282+github-actions[bot]@users.noreply.github.com",
        "commit", "-m", "Update validated v2.7.0 research data")
    if git("rev-parse", "HEAD^") != expected_sha:
        raise ValueError("Publication commit is not a direct child of the verified base")
    # The exact lease is a compare-and-swap. The parent check above ensures a fast-forward.
    git("push", f"--force-with-lease={TARGET_REF}:{expected_sha}",
        "origin", f"HEAD:{TARGET_REF}")
    return {"result": "PUBLISHED", "base": expected_sha, "head": git("rev-parse", "HEAD"),
            "target_ref": TARGET_REF, "qqq_date": verified["through"]}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("--base", required=True)
    parser.add_argument("--diagnostic", type=Path, required=True)
    options = parser.parse_args()
    try:
        result = publish(options.candidate.resolve(), Path.cwd(), options.base)
    except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as error:
        options.diagnostic.write_text(json.dumps({"result": "ERROR", "error": str(error),
                                                   "base": options.base, "target_ref": TARGET_REF}) + "\n")
        raise
    options.diagnostic.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result, indent=2))
