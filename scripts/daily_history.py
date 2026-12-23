"""Retry a failed date window with a complete daily series from Yahoo.
No last-price proxies, synthetic adjustments or row-level fills.
"""
import pandas as pd
from scripts import safe_price_update as safe


class DailyHistory:
    def __init__(self, cutoff, audit):
        self.cutoff = pd.Timestamp(cutoff)
        self.audit = audit
        self.alternate = set()
        self.successes = set()

    def __call__(self, ticker, start):
        key = ticker
        period = None
        if ticker in self.alternate:
            # A distinct longer window for revalidation avoids reusing a cached
            # response. Long reconciliation requests must cover the full history.
            if (self.cutoff - pd.Timestamp(start)).days < 75:
                period = "6mo" if key in self.successes else "3mo"
            else:
                period = "max"
        def observe(symbol, frame):
            self.audit.record(symbol, frame)
            self.audit.write(ticker=symbol, window=period or "start_end",
                             start=str(start), cutoff=str(self.cutoff.date()))
        try:
            frame = safe.fetch_one(ticker, start, rate_retries=False,
                                   cutoff=self.cutoff, observe=observe, period=period)
            if frame.date.max() != self.cutoff:
                raise ValueError("Incomplete or unexpected completed sessions")
        except ValueError as exc:
            if str(exc) in ("Nonfinite prices", "Empty Yahoo response",
                            "Incomplete or unexpected completed sessions"):
                self.alternate.add(ticker)
                if not period:
                    # Only data gaps get a second window. Rate limits and network
                    # errors stay under the outer retry policy.
                    return self(ticker, start)
            raise
        self.successes.add(key)
        return frame
