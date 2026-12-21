"""Historical QR-001.5.0 simulation port with the original arithmetic order."""
from pathlib import Path

import exchange_calendars as xc
import numpy as np
import pandas as pd

CONTRACT = "research-validation"
METHODOLOGY = "QR-001.5.0"
START, END = "2000-01-03", "2026-12-08"
CAPITAL = 100_000
CONTROL_SHA256 = "08433491883bb15e834adcd109b9b9c8a17cb160b4c3cc7980172cf798424efb"
MODELS = dict(M0="Buy & Hold", M1="SMA50 Daily", M2="SMA200 Daily",
              M3="SMA50 Volatility Managed", M4="SMA200 Volatility Managed")
RATES = (0, 5, 10, 25)
OPERATION_FIELDS = ("Date", "Signal_Date", "Model_ID", "Cost_bps", "Side", "Open",
                    "Nominal", "Fee", "Shares_Change", "Target", "Opening_Equity",
                    "Eligible_Equity")
EPISODE_FIELDS = ("Model_ID", "Peak_Date", "Trough_Date", "Recovery_Date", "Depth",
                  "Depth_USD", "Sessions_To_Recovery", "Recovery_From_Trough", "Censored")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def load_qqq(path: Path):
    parts = (chunk.loc[chunk.ticker.eq("QQQ")]
             for chunk in pd.read_csv(path, chunksize=100_000))
    return pd.concat(parts, ignore_index=True)


def prepare(prices, start, end):
    fields = ["open", "close", "dividends", "splits", "capital_gains"]
    require({"date", *fields} <= set(prices), "Missing required QQQ columns")
    q = prices.set_index(pd.to_datetime(prices.date, format="%Y-%m-%d", errors="raise"))
    require(len(q) and q.index.is_unique and q.index.notna().all(), "Invalid or duplicate QQQ dates")
    q = q.sort_index().loc[:end, fields].apply(pd.to_numeric, errors="raise")
    require(len(q) >= 201 and start in q.index and end in q.index, "Missing dates or warm-up")
    require(q.index.get_loc(pd.Timestamp(start)) >= 200 and end > start,
            "A comparison requires 200 prior sessions and at least two observations")
    require(np.isfinite(q).all().all(), "Nonfinite price or corporate action")
    require(q[["open", "close"]].gt(0).all().all() and q[["dividends", "splits"]].ge(0).all().all(),
            "Invalid price or distribution")
    require(q.capital_gains.eq(0).all(), "Capital gains are outside the QR input contract")
    cal = xc.get_calendar("XNYS", start=q.index[0], end=q.index[-1])
    require(q.index.equals(cal.sessions_in_range(q.index[0], q.index[-1])), "Missing or unexpected QQQ sessions")
    return q


def describe(q):
    averages = {n: q.close.rolling(n).mean() for n in (50, 200)}
    above50 = q.close.ge(averages[50])
    above200 = q.close.ge(averages[200])
    state = np.select([above50 & above200, above200, above50], ["A", "B", "C"], default="D")
    return pd.DataFrame({"RV21": signals(q).RV21, "Dual Trend": pd.Series(state, index=q.index)
                         .where(averages[200].notna())})


def run(q, bps, start=START, end=END, *, vm20=False):
    require(bps in RATES, "Unsupported conditional cost scenario")
    indicator = signals(q)
    if vm20:
        for key in ("M3", "M4"):
            indicator[key] = np.floor(indicator[key] * 5 + 0.5) / 5
    results = {}
    for model in MODELS:
        daily, operations = simulate(q, indicator, model, bps, start, end, step_only=vm20 and model in ("M3", "M4"))
        episodes = episode_table(daily, model, CAPITAL)
        summary = metrics(daily, start, end)
        summary["Longest_Recovery"] = episodes.loc[~episodes.Censored, "Recovery_From_Trough"].max()
        results[model] = daily, operations, summary, episodes
    return results


def signals(q):
    above50 = q.close.ge(q.close.rolling(50).mean())
    above200 = q.close.ge(q.close.rolling(200).mean())
    rv = ((q.close + q.dividends) / q.close.shift() - 1).rolling(21).std() * np.sqrt(252)
    weight = (.20 / rv).clip(upper=1)
    return pd.DataFrame(dict(M0=1., M1=above50.astype(float), M2=above200.astype(float),
                             M3=weight.where(above50, 0.), M4=weight.where(above200, 0.),
                             RV21=rv), index=q.index)


def simulate(q, indicator, model, bps, start, end, *, step_only=False):
    cash, reserve, qty = float(CAPITAL), 0., 0.
    fee = bps / 10000
    marks, ledger = [], []
    sig = indicator[[model, "RV21"]].shift()
    sig["Signal_Date"] = q.index.to_series().shift()
    sample = q[["open", "close", "dividends"]].join(sig).loc[start:end]
    for date, op, close, dividend, weight, rv, signal_date in sample.itertuples():
        before_qty = qty
        payout = before_qty * dividend
        asset = qty * op
        base = asset + cash
        gap = weight * base - asset if np.isfinite(weight) else 0.
        # Allow drift until the target level changes, including full exits.
        if step_only and marks and weight == marks[-1]["Target"]:
            gap = 0.0
        change = gap / (1 + np.sign(gap) * weight * fee) if abs(gap) >= 1e-8 else 0.
        if change:
            cost = abs(change) * fee
            cash -= change + cost
            qty = (asset + change) / op
            require(cash >= -1e-8 and qty >= -1e-10, "Borrowing or short position")
            cash = max(cash, 0.)
            if weight == 0:
                qty = 0.
            ledger.append(dict(Date=date, Signal_Date=signal_date, Model_ID=model, Cost_bps=bps,
                               Side="BUY" if change > 0 else "SELL", Open=op, Nominal=abs(change),
                               Fee=cost, Shares_Change=qty-before_qty, Target=weight,
                               Opening_Equity=base+reserve, Eligible_Equity=base))
        reserve += payout
        if not qty:
            cash += reserve
            reserve = 0.
        equity = cash + reserve + qty * close
        previous = marks[-1]["Equity_USD"] if marks else CAPITAL
        bridge = previous - before_qty * (q.loc[signal_date, "close"] - op)
        bridge += qty * (close - op) + payout - abs(change) * fee
        require(np.isclose(equity, bridge, rtol=1e-12, atol=1e-8), "Equity reconciliation failure")
        marks.append(dict(Date=date, Equity_USD=equity, Assets_USD=qty*close, Cash_USD=cash+reserve,
                          Free_Cash=cash, Dividend_Reserve=reserve, Dividend=payout,
                          Quantity=qty, Signal_Date=signal_date, Target=weight, RV21=rv,
                          Nominal=abs(change), Fee=abs(change)*fee, Operation=int(bool(change))))
    daily = add_stats(pd.DataFrame(marks).set_index("Date"), CAPITAL)
    require(daily.Exposure.between(0, 1).all(), "Exposure outside [0,1]")
    require(daily.Signal_Date.equals(q.index.to_series().shift().loc[start:end].rename("Signal_Date")),
            "Invalid time alignment")
    return daily, pd.DataFrame(ledger, columns=OPERATION_FIELDS)


def metrics(daily, start, end):
    d = daily.loc[start:end]
    eq = d.Equity_USD
    previous = eq.iloc[0] / (1 + d.Daily_Return.iloc[0])
    offset = daily.index.get_loc(eq.index[0])
    first = daily.index[max(0, offset - 1)]
    year_fraction = (eq.index[-1] - first).days / 365.2425
    cagr = (eq.iloc[-1] / previous)**(1 / year_fraction) - 1
    peak = eq.cummax().clip(lower=previous)
    dd = eq / peak - 1
    trough = dd.idxmin()
    after = daily.loc[trough:].Equity_USD
    hits = after[after.ge(peak.loc[trough])]
    recovery = hits.index[0] if len(hits) and dd.min() < 0 else pd.NaT
    under = dd.lt(0)
    longest = int(under.groupby((~under).cumsum()).sum().max())
    sd = d.Daily_Return.std() * np.sqrt(252)
    recovery_end = recovery if pd.notna(recovery) else daily.index[-1]
    return dict(Start=d.index[0], End=d.index[-1], Start_USD=previous, End_USD=eq.iloc[-1],
                Total_Return=eq.iloc[-1]/previous-1, CAGR=cagr, Max_Drawdown=dd.min(),
                Calmar=cagr/-dd.min() if dd.min()<0 else np.nan, Volatility=sd, Sharpe=d.Daily_Return.mean()*252/sd,
                Trough=trough, Recovery_Date=recovery, Recovery_Sessions=daily.index.get_loc(recovery_end)-daily.index.get_loc(trough)
                if dd.min()<0 else 0, Recovery_Censored=bool(pd.isna(recovery) and dd.min()<0),
                Longest_Underwater=longest, Mean_Exposure=d.Exposure.mean(),
                Turnover=d.Nominal.sum()/eq.mean(), Operations=int(d.Operation.sum()), Costs_USD=d.Fee.sum())


def add_stats(d,initial):
    d=d.copy()
    e=d.Equity_USD
    d['Daily_Return']=e/e.shift(fill_value=initial)-1
    d['Cumulative_Return']=e/initial-1
    d['Peak_USD']=e.cummax().clip(lower=initial)
    d['Drawdown']=e/d.Peak_USD-1
    d['Exposure']=d.Assets_USD/e
    return d

def episode_table(d,model,initial):
    peak=initial
    peak_date=d.index[0]
    peak_i=0
    trough=None
    rows=[]
    for i,(date,v) in enumerate(d.Equity_USD.items()):
        if v>=peak:
            if trough:
                rows.append(dict(Model_ID=model,Peak_Date=peak_date,Trough_Date=trough[0],Recovery_Date=date,
                                 Depth=trough[1]/peak-1,Depth_USD=peak-trough[1],
                                 Sessions_To_Recovery=i-peak_i,Recovery_From_Trough=i-trough[2],Censored=False))
            peak,peak_date,peak_i=v,date,i
            trough=None
        elif trough is None or v<trough[1]:
            trough=(date,v,i)
    if trough:
        rows.append(dict(Model_ID=model,Peak_Date=peak_date,Trough_Date=trough[0],Recovery_Date=pd.NaT,
                         Depth=trough[1]/peak-1,Depth_USD=peak-trough[1],
                         Sessions_To_Recovery=i-peak_i,Recovery_From_Trough=i-trough[2],Censored=True))
    return pd.DataFrame(rows, columns=EPISODE_FIELDS).astype({"Censored": bool})

