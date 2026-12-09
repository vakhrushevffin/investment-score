"""Independent educational simulations on split-adjusted OHLC."""
from hashlib import sha256
import math

import exchange_calendars as xc
import numpy as np
import pandas as pd

VERSION = '2.6.0'
MODELS = {'SMA50': 50, 'SMA200': 200, 'Buy & Hold': 0}
INITIAL = 100_000
FIELDS = ('open', 'close', 'dividends', 'capital_gains')


def prepare(source, ticker):
    fields = ('date', 'ticker', 'open', 'close', 'dividends')
    if not set(fields) <= set(source):
        raise ValueError('Required: date, ticker, open, close, dividends')
    q = source.loc[source.ticker.eq(ticker)].copy()
    if q.empty:
        raise ValueError('No history for ticker')
    q.index = pd.to_datetime(q.pop('date'), format='%Y-%m-%d', errors='raise')
    q = q.sort_index()
    if q.index.hasnans or q.index.duplicated().any() or not q.index.equals(q.index.normalize()):
        raise ValueError('Invalid or duplicate dates')
    if 'capital_gains' not in q:
        q['capital_gains'] = 0.
    q['capital_gains'] = q['capital_gains'].fillna(0.)
    q = q[list(FIELDS)].apply(pd.to_numeric, errors='raise')
    distribution = q[['dividends','capital_gains']]
    if not np.isfinite(distribution).all().all() or (distribution < 0).any().any():
        raise ValueError('Missing or invalid distribution history')
    for field in ('open','close'):
        q[field] = q[field].where(np.isfinite(q[field]) & q[field].gt(0))
    cal = xc.get_calendar('XNYS', start=q.index[0], end=q.index[-1])
    sessions = cal.sessions_in_range(q.index[0], q.index[-1])
    if not q.index.isin(sessions).all():
        raise ValueError('Bars outside XNYS calendar')
    if not q.index.equals(sessions):
        raise ValueError(f'Missing XNYS sessions: {len(sessions.difference(q.index))}')
    if cal.session_close(sessions[-1]) > pd.Timestamp.now(tz='UTC'):
        raise ValueError('Latest bar is from an unfinished session')
    if q.close.isna().any():
        raise ValueError('Missing or invalid close')
    return q


def model_run(q, ticker, model, cost_bps=0, initial=INITIAL, *, start_index=200):
    if not math.isfinite(initial) or initial <= 0 or not math.isfinite(cost_bps) or not 0 <= cost_bps <= 100:
        raise ValueError('Invalid model parameters')
    n = MODELS[model]
    if not 0 <= start_index < len(q) or (n and start_index < 200):
        raise ValueError('At least 201 sessions required for comparable SMA')
    average = q.close.rolling(n).mean() if n else pd.Series(index=q.index,dtype=float)
    state = (q.close >= average).astype(float).where(average.notna())
    fee = cost_bps / 10_000
    cash, quantity, realized = float(initial), 0., 0.
    position = pending = None
    events, marks = [], []
    if start_index == 0:
        key = f'{VERSION}|{ticker}|{model}|{cost_bps:g}|{initial:g}|first-open'
        pending = dict(id=sha256(key.encode()).hexdigest()[:24],ticker=ticker,model=model,
                       methodology=VERSION,event_date=None,side='BUY',event_kind='INITIAL',
                       event_close=None,event_sma=None,status='PENDING')
        events.append(pending)
    for i in range(max(0,start_index-1), len(q)):
        day = q.index[i]
        bar = q.iloc[i]
        if i >= start_index:
            if quantity and pd.isna(bar.dividends):
                raise ValueError('Missing session while holding: distribution entitlement unknown')
            entitlement = quantity * (bar.dividends + bar.capital_gains) if quantity else 0.
            if position:
                position['distributions'] += entitlement
            if pending is not None:
                if pd.isna(bar.open):
                    pending.update(status='NO_OPEN', execution_session=day.date().isoformat())
                else:
                    buy = pending['side'] == 'BUY'
                    before = cash + quantity * bar.open
                    if buy:
                        nominal = cash/(1+fee)
                        quantity = nominal/bar.open
                        shares = quantity
                        cash = 0.
                        position = dict(entry_date=day.date().isoformat(), entry_price=bar.open,
                                        entry_capital=before, distributions=0.)
                    else:
                        shares = quantity
                        nominal = shares * bar.open
                        cash += nominal * (1-fee)
                        quantity = 0.
                        pnl = cash + entitlement - position['entry_capital']
                        realized += pnl
                        pending.update(position, exit_date=day.date().isoformat(), exit_price=bar.open,
                                       holding_days=(day-pd.Timestamp(position['entry_date'])).days,
                                       pnl_usd=pnl, pnl_pct=pnl/position['entry_capital'])
                        position = None
                    pending.update(status='EXECUTED' if buy else 'CLOSED', execution_date=day.date().isoformat(),
                                   execution_price=bar.open, shares=shares, costs=nominal*fee,
                                   equity_before=before, equity_after=cash + quantity*bar.open + entitlement)
                pending = None
            cash += entitlement
            equity = cash + quantity*bar.close if quantity else cash
            marks.append(dict(date=day, equity=equity, cash=cash, shares=quantity,
                              realized=realized, unrealized=equity-initial-realized,
                              close=bar.close, sma=average.iloc[i]))
        prev, now = (state.iloc[i-1], state.iloc[i])
        initial_signal = i == start_index-1 and (not n or now == 1)
        crossing = i >= start_index and n and pd.notna(prev) and pd.notna(now) and prev != now
        if initial_signal or (crossing and bool(now) != bool(quantity)):
            side = 'BUY' if initial_signal or now == 1 else 'SELL'
            event_date = day.date().isoformat()
            key = f'{VERSION}|{ticker}|{model}|{cost_bps:g}|{initial:g}|{event_date}|{side}'
            pending = dict(id=sha256(key.encode()).hexdigest()[:24], ticker=ticker, model=model,
                           methodology=VERSION, event_date=event_date, side=side,
                           event_kind='INITIAL' if initial_signal else 'CROSS',
                           event_close=float(bar.close) if pd.notna(bar.close) else None,
                           event_sma=float(average.iloc[i]) if pd.notna(average.iloc[i]) else None,
                           status='PENDING')
            events.append(pending)
    return pd.DataFrame(marks).set_index('date'), events, average


def statistics(curve, events, initial=INITIAL):
    equity = curve.equity
    final = float(equity.iloc[-1])
    days = (equity.index[-1]-equity.index[0]).days
    returns = equity/equity.shift(fill_value=initial)-1
    trades = [item for item in events if item['status']=='CLOSED']
    profits = [x['pnl_usd'] for x in trades]
    loss = -sum(min(x,0) for x in profits)
    avg = lambda series: float(np.mean(series)) if len(series) else None
    return dict(initial_capital=initial, final_equity=final, total_return=final/initial-1,
                cagr=(final/initial)**(365.2425/days)-1 if days and np.isfinite(final) else None,
                max_drawdown=float((equity/equity.cummax().clip(lower=initial)-1).min()) if equity.notna().all() else None,
                sharpe=float(returns.mean()/returns.std()*math.sqrt(252)) if returns.notna().all() and returns.std()>0 else None,
                profit_factor=sum(max(x,0) for x in profits)/loss if loss else None,
                completed_trades=len(trades), win_rate=avg([x>0 for x in profits]),
                average_trade_return=avg([x['pnl_pct'] for x in trades]),
                average_holding_days=avg([x['holding_days'] for x in trades]),
                time_in_market=float(curve.shares.gt(0).mean()))
