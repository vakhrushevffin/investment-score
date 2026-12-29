"""Isolated synthetic research kernel. No provider or production integration."""
from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal

D = Decimal

def utc(t):
    if not isinstance(t, datetime) or t.utcoffset() is None:
        raise ValueError('timezone required')
    return t.astimezone(timezone.utc)

def number(x, positive=False):
    if not isinstance(x, Decimal) or not x.is_finite() or x < 0 or (positive and x == 0):
        raise ValueError('invalid decimal')
    return x

@dataclass(frozen=True)
class Event:
    id: str
    symbol: str
    effective: date
    published: datetime
    observed: datetime
    kind: str
    amount: Decimal
    source: str
    child: str = ''
    currency: str = 'USD'
    synthetic: bool = True

@dataclass(frozen=True)
class Coverage:
    symbol: str
    session: date
    observed: datetime
    complete: bool
    synthetic: bool = True

@dataclass(frozen=True)
class Result:
    shares: Decimal
    dividend_receivable: Decimal
    child_shares: tuple
    value: Decimal
    total_return: Decimal
    applied_ids: tuple

def evaluate(symbol, session, asof, previous_close, close, shares, events, coverage, child_prices=None, price_basis='raw'):
    """One-session pure calculation; dividends accrue on ex-date, not cash settlement.
    Combined same-day events deliberately blocked until ordering is validated.
    Coverage is an explicit assertion, not inferred from an empty event list.
    """
    cutoff = utc(asof)
    if price_basis != 'raw':
        raise ValueError('raw prices required; double adjustment risk')
    for x in (previous_close, close, shares): number(x, True)
    if not (coverage.synthetic and coverage.complete and coverage.symbol == symbol and coverage.session == session and utc(coverage.observed) <= cutoff):
        raise ValueError('coverage unconfirmed')
    selected = {}
    for e in events:
        if not e.synthetic: raise ValueError('real event not enabled')
        if utc(e.published) > utc(e.observed): raise ValueError('invalid provenance')
        if e.symbol != symbol or e.effective != session: continue
        if utc(e.observed) > cutoff: raise ValueError('event unavailable as of cutoff')
        if not e.id or not e.source or e.currency != 'USD': raise ValueError('invalid provenance or currency')
        if e.id in selected and selected[e.id] != e: raise ValueError('conflicting duplicate')
        selected[e.id] = e
    if len(selected) > 1: raise ValueError('combined events require validated ordering')
    initial = shares * previous_close
    receivable = D(0)
    children = []
    for e in selected.values():
        number(e.amount, True)
        if e.kind == 'split': shares *= e.amount
        elif e.kind in ('dividend', 'special_dividend'): receivable += shares * e.amount
        elif e.kind == 'spinoff':
            if not e.child or e.child == symbol or e.child not in (child_prices or {}): raise ValueError('child valuation missing')
            children.append((e.child, shares * e.amount))
        else: raise ValueError('unsupported event')
    value = shares * close + receivable + sum((q * number(child_prices[s], True) for s,q in children), D(0))
    return Result(shares, receivable, tuple(children), value, value / initial - 1, tuple(sorted(selected)))
