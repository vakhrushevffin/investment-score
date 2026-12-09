"""Stage a one-time append from the checked QQQ pilot. No baseline writes."""
import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

from engine.research_freshness import session_state
from engine.research_instruments import BENCHMARK, RESEARCH
from scripts import safe_price_update as safe
from scripts.publish_price_update import digest


def sync(archive, pilot, target, now):
    manifest = json.loads(pilot.with_name("QQQ_PILOT_REPORT.json").read_text())
    if digest(pilot) != manifest["sha256"]:
        raise ValueError("Pilot hash mismatch")
    if target.exists():
        raise FileExistsError(target)
    baseline = safe.load_archive(archive)
    old = baseline[baseline.ticker.eq(RESEARCH)].set_index("date")
    frame = pd.read_csv(pilot, parse_dates=["Date"])
    frame.columns = frame.columns.str.lower().str.replace(" ", "_")
    frame = frame.rename(columns={"stock_splits": "splits"}).assign(ticker=RESEARCH)
    safe.check_prices(frame, "Pilot", [RESEARCH])
    frame = safe.normalize(frame).set_index("date")
    cols = [*safe.NUM[:-2], *safe.ACTION_FIELDS]
    if not np.allclose(old[cols], frame.loc[old.index, cols], atol=1e-10, rtol=0):
        raise ValueError("Pilot historical OHLC/actions mismatch")
    if not np.allclose(old.adj_close, frame.loc[old.index, "adj_close"], atol=2e-5, rtol=5e-5):
        raise ValueError("Pilot historical Adj Close mismatch")
    cutoff, needed, _ = session_state(old.index.max(), now)
    add = frame.loc[(frame.index > old.index.max()) & (frame.index <= cutoff)].reset_index()
    if set(add.date) != set(needed):
        raise ValueError("Pilot does not cover all eligible sessions")
    candidate = pd.concat([baseline, add[baseline.columns]], ignore_index=True)
    safe.check_prices(candidate, "Candidate")
    pd.testing.assert_frame_equal(candidate.iloc[:len(baseline)], baseline, check_dtype=False)
    candidate.to_csv(target, index=False, compression="gzip", date_format="%Y-%m-%d")
    verified = safe.load_archive(target)
    pd.testing.assert_frame_equal(verified, candidate, check_dtype=False)
    return {symbol: str(verified.loc[verified.ticker.eq(symbol), "date"].max().date())
            for symbol in (RESEARCH, BENCHMARK)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("archive", "pilot", "target"):
        parser.add_argument(f"--{key}", type=Path, required=True)
    parser.add_argument("--as-of", required=True)
    args = parser.parse_args()
    print(sync(args.archive, args.pilot, args.target, args.as_of))
