"""Local append-only registry prototype; no live provider integration."""
from dataclasses import dataclass, asdict
from datetime import date, datetime
from decimal import Decimal
import hashlib, json

@dataclass(frozen=True)
class Record:
    event_id: str
    revision: int
    symbol: str
    effective: str
    kind: str
    amount: str
    source: str
    published: str | None = None
    observed: str | None = None
    child: str = ''
    synthetic: bool = False


def timestamp(s):
    t = datetime.fromisoformat(s)
    if t.utcoffset() is None: raise ValueError('timezone required')
    return t

class Registry:
    def __init__(self): self._rows = {}
    def append(self, r):
        if not all((r.event_id,r.symbol,r.source)) or r.revision < 1: raise ValueError('identity')
        date.fromisoformat(r.effective)
        a = Decimal(r.amount)
        if not a.is_finite() or a <= 0: raise ValueError('amount')
        if r.kind not in ('split','dividend','special_dividend','spinoff'): raise ValueError('kind')
        if r.kind == 'spinoff' and (not r.child or r.child == r.symbol): raise ValueError('child')
        if r.published: timestamp(r.published)
        if r.observed: timestamp(r.observed)
        if r.published and r.observed and timestamp(r.published)>timestamp(r.observed): raise ValueError('provenance')
        key = (r.event_id,r.revision)
        if key in self._rows:
            if self._rows[key] != r: raise ValueError('immutable revision')
            return
        if r.revision > 1:
            p = self._rows.get((r.event_id,r.revision-1))
            if not p or not p.observed or not r.observed or timestamp(r.observed)<=timestamp(p.observed): raise ValueError('revision order')
            if (p.symbol,p.synthetic)!=(r.symbol,r.synthetic): raise ValueError('identity change')
        self._rows[key]=r
    def asof(self, cutoff, synthetic=False):
        t=timestamp(cutoff); latest={}
        for k,r in sorted(self._rows.items()):
            if r.synthetic==synthetic and r.observed and timestamp(r.observed)<=t: latest[r.event_id]=r
        return tuple(r for r in latest.values() if r.published and timestamp(r.published)<=t)
    def serialize(self):
        return json.dumps([asdict(r) for _,r in sorted(self._rows.items())],sort_keys=True,ensure_ascii=False,indent=2)+'\n'
    def digest(self): return hashlib.sha256(self.serialize().encode()).hexdigest()
