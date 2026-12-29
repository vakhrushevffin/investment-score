"""Public SEC document metadata and raw companyfacts collection; no scoring."""
import csv, json, hashlib, os, re, time, sys
from pathlib import Path
from datetime import datetime, timezone, date
from urllib.request import Request, urlopen
from urllib.error import HTTPError

BASE='https://data.sec.gov/'
FORMS={'10-K','10-Q','10-K/A','10-Q/A','20-F','20-F/A','40-F','40-F/A'}
def sha(b): return hashlib.sha256(b).hexdigest()
def utc(): return datetime.now(timezone.utc).isoformat()
def atomic(p,b):
    p.parent.mkdir(parents=True,exist_ok=True); tmp=p.with_suffix(p.suffix+'.tmp'); tmp.write_bytes(b); tmp.replace(p)
def dump(p,obj): atomic(p,json.dumps(obj,ensure_ascii=False,indent=2).encode())
def accepted(s):
    try:
        t=datetime.fromisoformat(s.replace('Z','+00:00'))
        return t.astimezone(timezone.utc).isoformat() if t.utcoffset() is not None else None
    except (ValueError,AttributeError,TypeError): return None
class Fetcher:
    def __init__(self,root,email):
        if not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+',email): raise ValueError('SEC_CONTACT_EMAIL missing or invalid')
        self.root=root; self.agent='Investment Score Research '+email
    def get(self,path):
        if not re.fullmatch(r'(submissions/CIK\d{10}(?:-submissions-\d+)?\.json|api/xbrl/companyfacts/CIK\d{10}\.json)',path): raise ValueError('invalid SEC path')
        p=self.root/'raw'/path; m=p.with_suffix('.receipt.json')
        if p.exists() and m.exists():
            b=p.read_bytes(); r=json.loads(m.read_text())
            if r['sha256']==sha(b) and r['url']==BASE+path: return json.loads(b)
            raise ValueError('cache integrity failure')
        for attempt in range(4):
            time.sleep(.55)
            try:
                with urlopen(Request(BASE+path,headers={'User-Agent':self.agent,'Accept':'application/json'}),timeout=60) as response:
                    b=response.read(100_000_001)
                if len(b)>100_000_000: raise ValueError('response too large')
                obj=json.loads(b); atomic(p,b); dump(m,{'url':BASE+path,'retrieved_utc':utc(),'sha256':sha(b),'bytes':len(b)}); return obj
            except HTTPError as e:
                if e.code==403: raise PermissionError('SEC access denied; stop run') from None
                if e.code not in (429,500,502,503,504) or attempt==3: raise
                time.sleep(max(15*2**attempt,int(e.headers.get('Retry-After','0')) if e.headers.get('Retry-After','').isdigit() else 0))

def rows(obj,cik):
    keys=['accessionNumber','form','filingDate','reportDate','acceptanceDateTime','primaryDocument']
    if any(not isinstance(obj.get(k),list) for k in keys) or len({len(obj[k]) for k in keys})!=1: raise ValueError('invalid filing columns')
    for acc,form,day,period,ts,doc in zip(*(obj[k] for k in keys)):
        if form not in FORMS: continue
        d=date.fromisoformat(day)
        if not 2009<=d.year<=2026: continue
        if not re.fullmatch(r'\d{10}-\d{2}-\d{6}',acc): raise ValueError('invalid accession')
        t=accepted(ts)
        if t and t>utc(): t=None
        yield {'cik':cik,'accession':acc,'form':form,'filed':day,'period':period,'accepted_utc':t,'primary_document':doc,'amendment':form.endswith('/A')}

def collect(fetch,cik):
    stem=f'CIK{cik:010d}'; sub=fetch.get(f'submissions/{stem}.json')
    if int(sub['cik'])!=cik: raise ValueError('CIK mismatch')
    filing=sub['filings']; allrows=list(rows(filing['recent'],cik))
    for page in filing['files']:
        if page['filingTo']<'2009-01-01' or page['filingFrom']>'2026-12-31': continue
        if not page['name'].startswith(stem+'-submissions-'): raise ValueError('page CIK mismatch')
        allrows.extend(rows(fetch.get('submissions/'+page['name']),cik))
    unique={}
    for r in allrows:
        a=r['accession']
        if a in unique and unique[a]!=r: raise ValueError('conflicting accession')
        unique[a]=r
    facts=fetch.get(f'api/xbrl/companyfacts/{stem}.json')
    if int(facts['cik'])!=cik: raise ValueError('facts CIK mismatch')
    linked=set(); unmatched=set()
    for namespace in facts['facts'].values():
        for concept in namespace.values():
            for unit in concept['units'].values():
                for f in unit:
                    if f.get('form') in FORMS and '2009-01-01'<=f.get('filed','')<='2026-12-31':
                        a=f.get('accn'); r=unique.get(a)
                        if r and r['accepted_utc'] and r['filed']==f['filed'] and r['form']==f['form']: linked.add(a)
                        else: unmatched.add(str(a))
    return list(unique.values()), {'filings':len(unique),'missing_acceptance':sum(not r['accepted_utc'] for r in unique.values()),'linked_accessions':len(linked),'unmatched_accessions':len(unmatched),'years':sorted({r['filed'][:4] for r in unique.values()})}

def main():
    root=Path('sec_history_output'); root.mkdir(exist_ok=True)
    with open('data/tickers.csv',newline='') as f: universe=list(csv.DictReader(f))
    ciks=[int(r['cik']) for r in universe if r['fundamental_enabled'].lower()=='true']
    if len(ciks)!=102 or len(set(ciks))!=102: raise ValueError('expected 102 unique CIKs')
    fetch=Fetcher(root,os.environ.get('SEC_CONTACT_EMAIL','')); summary=[]
    for cik in ciks:
        try:
            records,stats=collect(fetch,cik); dump(root/'filings'/f'{cik}.json',records); summary.append({'cik':cik,'status':'FETCHED',**stats})
        except PermissionError:
            summary.append({'cik':cik,'status':'ACCESS_DENIED'}); dump(root/'summary.json',summary); break
        except Exception as e: summary.append({'cik':cik,'status':'ERROR','error':type(e).__name__})
        dump(root/'summary.json',summary)
    manifest=''.join(f'{sha(p.read_bytes())}  {p.relative_to(root)}\n' for p in sorted(root.rglob('*')) if p.is_file() and p.name!='SHA256SUMS'); atomic(root/'SHA256SUMS',manifest.encode())
    print('Fetched',sum(r['status']=='FETCHED' for r in summary),'of',len(ciks),'— completeness not certified')
    return 0 if len(summary)==len(ciks) and all(r['status']=='FETCHED' for r in summary) else 1
if __name__=='__main__': sys.exit(main())
