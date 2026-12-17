"""Causal daily technical indicators on the published US equity archive."""
from io import BytesIO

import numpy as np
import pandas as pd

from engine.research_freshness import schedule, session_state

NAMES = ("SMA200", "VSTOP", "RS100/SPY", "MACD", "DMI14", "CMF21", "SPY")
FIELDS = ("high", "low", "close", "adj_close", "volume")


def read_bars(payload):
    frame = pd.read_csv(BytesIO(payload), compression="gzip" if payload.startswith(b"\x1f\x8b") else None,
                        usecols=lambda name: name in (*FIELDS, "ticker", "date"))
    frame["date"] = pd.to_datetime(frame["date"], format="%Y-%m-%d", errors="coerce")
    for field in FIELDS:
        frame[field] = pd.to_numeric(frame.get(field, np.nan), errors="coerce")
    return frame


def runs(valid):
    """Yield continuous positional slices without imputing missing sessions."""
    edges = np.flatnonzero(np.diff(np.r_[False, valid, False]))
    return (slice(first, end) for first, end in zip(edges[::2], edges[1::2]))


def wilder(values, period):
    output = np.full(len(values), np.nan)
    if len(values) >= period:
        output[period - 1] = np.mean(values[:period])
        for i in range(period, len(values)):
            output[i] = ((period - 1) * output[i - 1] + values[i]) / period
    return output


def volatility_stop(close, atr):
    direction = np.full(len(close), np.nan)
    stops = np.full(len(close), np.nan)
    rising = True
    for i in np.flatnonzero(np.isfinite(atr)):
        price, distance = close[i], 2 * atr[i]
        if i == 0 or not np.isfinite(stops[i - 1]):
            rising = True
            extreme, stop = price, price - distance
        elif rising:
            extreme = max(extreme, price)
            stop = max(stop, extreme - distance)
            if price < stop:
                rising, extreme, stop = False, price, price + distance
        else:
            extreme = min(extreme, price)
            stop = min(stop, extreme + distance)
            if price > stop:
                rising, extreme, stop = True, price, price - distance
        direction[i], stops[i] = rising, stop
    return direction, stops


def signals(bars, spy_close):
    data = bars.replace([np.inf, -np.inf], np.nan)
    close = data.adj_close.where(data.adj_close.gt(0))
    sma = close.rolling(200).mean()
    rs = close / spy_close
    rs_sma = rs.rolling(100).mean()
    spy_sma = spy_close.rolling(200).mean()
    out = pd.DataFrame({
        "SMA200": close.ge(sma).where(sma.notna()).astype("boolean"),
        "RS100/SPY": rs.ge(rs_sma).where(rs_sma.notna()).astype("boolean"),
        "SPY": spy_close.ge(spy_sma).where(spy_sma.notna()).astype("boolean"),
    })
    for name in ("MACD", "DMI14", "VSTOP"):
        out[name] = pd.Series(pd.NA, index=bars.index, dtype="boolean")
    for block in runs(close.notna()):
        prices = close.iloc[block]
        macd = (prices.ewm(span=12, adjust=False, min_periods=26).mean()
                - prices.ewm(span=26, adjust=False, min_periods=26).mean())
        signal = macd.ewm(span=9, adjust=False, min_periods=9).mean()
        out.loc[prices.index, "MACD"] = macd.ge(signal).where(signal.notna()).astype("boolean")

    raw_close = data.close
    valid = (raw_close.gt(0) & data.low.gt(0) & data.low.le(raw_close)
             & raw_close.le(data.high))
    factor = close / raw_close.where(valid)
    high, low = data.high * factor, data.low * factor
    for block in runs(valid & close.notna() & np.isfinite(high)):
        prices = close.iloc[block]
        c = prices.to_numpy()
        h = high.iloc[block].to_numpy()
        l = low.iloc[block].to_numpy()
        tr = np.r_[h[0] - l[0], np.maximum.reduce(
            [h[1:] - l[1:], np.abs(h[1:] - c[:-1]), np.abs(l[1:] - c[:-1])])]
        direction, _ = volatility_stop(c, wilder(tr, 20))
        out.loc[prices.index, "VSTOP"] = pd.array(direction, dtype="boolean")
        up, down = np.diff(h), -np.diff(l)
        plus = wilder(np.where((up > down) & (up > 0), up, 0), 14)
        minus = wilder(np.where((down > up) & (down > 0), down, 0), 14)
        atr = wilder(tr[1:], 14)
        di_plus = np.divide(100 * plus, atr, out=np.full_like(atr, np.nan), where=atr > 0)
        di_minus = np.divide(100 * minus, atr, out=np.full_like(atr, np.nan), where=atr > 0)
        dmi = pd.Series(di_plus >= di_minus).where(np.isfinite(di_plus) & np.isfinite(di_minus))
        out.loc[prices.index[1:], "DMI14"] = pd.array(dmi, dtype="boolean")

    spread = data.high - data.low
    multiplier = ((2 * raw_close - data.high - data.low) / spread).mask(spread.eq(0), 0)
    volume = data.volume.where(data.volume.ge(0) & valid)
    denominator = volume.rolling(21).sum()
    cmf = (multiplier * volume).rolling(21).sum() / denominator.where(denominator.gt(0))
    cmf = cmf.where(np.isfinite(cmf) & cmf.abs().le(1 + 1e-12)).clip(-1, 1)
    out["CMF21"] = cmf.ge(0).where(cmf.notna()).astype("boolean")
    return out[list(NAMES)], close, sma, cmf


def archive_signals(raw, tickers, now):
    latest, _, _ = session_state(None, now)
    first = raw.date.min()
    year = min(first.year, latest.year) if pd.notna(first) else latest.year
    dates = pd.DatetimeIndex(schedule(year, latest.year).index).tz_localize(None)
    dates = dates[(dates >= first) & (dates <= latest)] if pd.notna(first) else dates[:0]
    dates = dates.union(pd.DatetimeIndex([latest]))
    # Quarantine every conflicting date, including repeated identical rows.
    unique = raw.drop_duplicates(["ticker", "date"], keep=False)
    grouped = {ticker: group.set_index("date")[list(FIELDS)]
               for ticker, group in unique.groupby("ticker")}
    empty = pd.DataFrame(index=dates, columns=FIELDS, dtype=float)
    spy = grouped.get("SPY", empty).adj_close.reindex(dates)
    spy = spy.where(np.isfinite(spy) & spy.gt(0))
    results = {
        ticker: signals(grouped.get(ticker, empty).reindex(dates), spy)
        for ticker in tickers
    }
    return latest, results
