"""SEC filing discovery only: candidates are never confirmed events."""
import hashlib, json, re, time
from datetime import datetime, timezone
from urllib.request import Request, urlopen

FORMS={'8-K','8-K/A','6-K','6-K/A','10-Q','10-K','20-F','40-F','10-12B','10-12B/A','N-CSR','N-CSRS','497','485BPOS'}

def discover(payload, cik, observed):
    if observed.utcoffset() is None: raise ValueError('timezone required')
    if int(payload['cik']) != int(cik): raise ValueError('CIK mismatch')
    rows=payload['filings']['recent']; keys=('accessionNumber','form','acceptanceDateTime','primaryDocument','items')
    if len({len(rows[k]) for k in keys}) != 1: raise ValueError('column mismatch')
    result=[]; seen=set()
    for acc,form,accepted,doc,items in zip(*(rows[k] for k in keys)):
        if form not in FORMS: continue
        if not re.fullmatch(r'\d{10}-\d{2}-\d{6}',acc) or not re.fullmatch(r'[A-Za-z0-9_.-]+',doc) or doc in ('.','..'): raise ValueError('unsafe document identity')
        t=datetime.fromisoformat(accepted.replace('Z','+00:00'))
        if t.utcoffset() is None or t>observed: raise ValueError('invalid acceptance timestamp')
        if acc in seen: raise ValueError('duplicate accession')
        seen.add(acc)
        result.append(dict(cik=str(int(cik)),accession=acc,form=form,items=items,accepted=t.isoformat(),observed=observed.isoformat(),source=f'https://www.sec.gov/Archives/edgar/data/{int(cik)}/{acc.replace("-", "")}/{doc}',status='CANDIDATE',coverage_complete=False))
    return sorted(result,key=lambda r:r['accession'])

def fetch(cik, contact, opener=urlopen):
    if not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+',contact): raise ValueError('contact email required')
    if not re.fullmatch(r'\d{1,10}',str(cik)) or int(cik)<=0: raise ValueError('CIK')
    url=f'https://data.sec.gov/submissions/CIK{int(cik):010d}.json'
    time.sleep(.25)
    with opener(Request(url,headers={'User-Agent':f'Investment Score Research {contact}','Accept':'application/json'}),timeout=30) as response:
        raw=response.read(20_000_001)
    observed=datetime.now(timezone.utc)
    if len(raw)>20_000_000: raise ValueError('response too large')
    payload=json.loads(raw)
    return dict(source=url,observed=observed.isoformat(),sha256=hashlib.sha256(raw).hexdigest(),coverage_complete=False,candidates=discover(payload,cik,observed)),raw
