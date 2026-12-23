"""Read-only comparison. Samples never enter the price archive."""
import json
import platform
from importlib.metadata import version
import pandas as pd
import requests


class Audit:
    def __init__(self, output, clock, cutoff):
        self.path = output / "provider_audit.jsonl"
        self.cutoff = cutoff
        self.seen = set()
        self.meta = dict(clock=str(clock), cutoff=str(cutoff.date()),
                         python=platform.python_version(),
                         versions={k:version(k) for k in
                                   ("yfinance","pandas","numpy","exchange-calendars","requests")})

    def write(self, **fields):
        with self.path.open("a", encoding="utf8") as f:
            f.write(json.dumps(dict(**fields, utc=str(pd.Timestamp.now(tz="UTC"))),
                               allow_nan=False) + "\n")

    def record(self, symbol, frame):
        if not self.path.exists():
            self.write(**self.meta)
        cols = ["date","open","high","low","close","adj_close","volume"]
        rows = frame[cols].tail(3).to_json(orient="records",date_format="iso")
        self.write(source="yfinance", ticker=symbol, rows=json.loads(rows),
                   excluded=int((frame.date > self.cutoff).sum()))

    def sample(self, symbol):
        if symbol in self.seen or len(self.seen)>=3:
            return
        self.seen.add(symbol)
        try:
            end = (self.cutoff + pd.Timedelta(days=1)).tz_localize("America/New_York")
            r = requests.get("https://query1.finance.yahoo.com/v8/finance/chart/"+symbol,
                             params=dict(interval="1d",period1=int((end-pd.DateOffset(days=7)).timestamp()),
                                         period2=int(end.timestamp())), timeout=6)
            r.raise_for_status()
            data = r.json()["chart"]["result"][0]
            ind = data["indicators"]
            self.write(source="separate_yahoo_request",ticker=symbol,
                       timestamps=data["timestamp"],close=ind["quote"][0]["close"],
                       adj_close=ind["adjclose"][0]["adjclose"])
        except Exception as exc:
            self.write(source="separate_yahoo_request", ticker=symbol,
                       error=type(exc).__name__,status=getattr(getattr(exc,"response",None),"status_code",None))
