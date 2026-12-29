"""Diagnostic adapter: never adjusts prices or authorizes live publication."""
import hashlib,json
from datetime import date
from pathlib import Path
from engine.corporate_actions_registry import Registry, Record, timestamp

def diagnose(seed, symbols, session, cutoff):
    day=date.fromisoformat(session); t=timestamp(cutoff)
    if day>t.date(): raise ValueError('future session')
    raw=Path(seed).read_bytes(); registry=Registry()
    records=[Record(**r) for r in json.loads(raw)]
    for r in records: registry.append(r)
    eligible=registry.asof(cutoff)
    rows=[]
    for symbol in symbols:
        known=[r for r in records if r.symbol==symbol and not r.synthetic and date.fromisoformat(r.effective)<=day]
        causal=[r for r in eligible if r.symbol==symbol and date.fromisoformat(r.effective)<=day]
        rows.append(dict(ticker=symbol, corporate_actions_coverage='UNKNOWN', reference_event_count=len(known), causal_event_count=len(causal), price_reconciliation='UNRESOLVED' if symbol=='HON' else 'NOT_TESTED', automatic_adjustment=False, financial_results_allowed=False))
    return dict(session=session,cutoff=cutoff,registry_sha256=hashlib.sha256(raw).hexdigest(),registry_digest=registry.digest(),live_archiving_allowed=False,rows=rows)
