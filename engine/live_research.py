"""QR-006.1.0: offline capture from verified published inputs; no trading."""
import hashlib, json, os, tempfile, shutil, gzip
from pathlib import Path
import pandas as pd
import numpy as np
from engine.price_sync import synchronize
from engine.technical_risk import archive_signals, NAMES
from engine.research_freshness import session_state
from scripts.update_data import registry, snapshot_from_registry
from engine.research_provenance import validate_sec, validate_shares, utc
from engine.private_research_store import private_root, record_failure

def sha(p): return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def dump(p, obj): Path(p).write_text(json.dumps(obj,ensure_ascii=False,indent=2,sort_keys=True),encoding='utf-8')
def verify(path):
    p=Path(path); m=json.loads((p/'manifest.json').read_text());
    if set(m['files']) != {'snapshot.csv.gz','inputs.json'}: raise ValueError('invalid manifest')
    for n,h in m['files'].items():
        if (p/n).is_symlink() or sha(p/n)!=h: raise ValueError('checksum mismatch: '+n)
    inputs=json.loads((p/'inputs.json').read_text())
    if inputs!={k:v for k,v in m.items() if k not in ('files','rows')}: raise ValueError('manifest metadata mismatch')
    frame=pd.read_csv(p/'snapshot.csv.gz')
    if len(frame)!=m['rows'] or frame.ticker.isna().any() or frame.ticker.duplicated().any(): raise ValueError('snapshot keys or count mismatch')
    if m.get('example') is False:
        for h in m['input_hashes'].values():
            blob=p.parent/'inputs'/h
            if blob.is_symlink() or sha(blob)!=h: raise ValueError('input blob mismatch')
    return m

def store(root, frame, meta, revision=None):
    root=private_root(root)
    key=pd.Timestamp(meta['session']).date().isoformat()
    if revision is not None:
        if not isinstance(revision,int) or revision<1: raise ValueError('invalid revision')
        parent=verify(root/key); meta={**meta,'supersedes':sha(root/key/'manifest.json')}; key+=f'.r{revision}'
    dest=root/key
    if dest.exists():
        old=verify(dest)
        if old['input_hashes']!=meta['input_hashes'] or old.get('methodology_hashes')!=meta.get('methodology_hashes') or old.get('example')!=meta.get('example'): raise ValueError('conflicting observation; explicit revision required')
        return dest
    if frame.empty or frame.ticker.isna().any() or frame.ticker.duplicated().any(): raise ValueError('invalid snapshot keys')
    tmp=Path(tempfile.mkdtemp(prefix='.stage-',dir=root))
    try:
        (tmp/'snapshot.csv.gz').write_bytes(gzip.compress(frame.to_csv(index=False).encode(),mtime=0))
        dump(tmp/'inputs.json',meta)
        dump(tmp/'manifest.json',{**meta,'rows':len(frame),'files':{n:sha(tmp/n) for n in ('snapshot.csv.gz','inputs.json')}})
        verify(tmp)
        for p in tmp.iterdir(): p.chmod(0o600)
        for p in tmp.iterdir():
            with p.open('rb') as f: os.fsync(f.fileno())
        os.rename(tmp,dest) # nonempty destination cannot be replaced on POSIX
        fd=os.open(root,os.O_RDONLY); os.fsync(fd); os.close(fd)
        return dest
    finally:
        if tmp.exists(): shutil.rmtree(tmp)

def capture(base, root, *, example=False, revision=None, now=None, price_stage=None):
    base=Path(base); data=base/'data'; price_data=Path(price_stage) if price_stage else data; clock=pd.Timestamp.now(tz='UTC') if now is None else pd.Timestamp(now)
    if now is not None and not example: raise ValueError('historical clock prohibited')
    names=['baseline.csv','tickers.csv','daily_prices.csv.gz','research_update.json','refresh_log.csv']
    paths={n:(price_data if n in ('daily_prices.csv.gz','research_update.json') else data)/n for n in names}; hashes={n:sha(p) for n,p in paths.items()}; manifest=json.loads(paths['research_update.json'].read_text())
    if manifest['result']!='PASS' or manifest['files']['daily_prices.csv.gz']!=hashes['daily_prices.csv.gz']: raise ValueError('unverified price archive')
    retrieved=pd.Timestamp(manifest['success_utc']); latest,_,_=session_state(None,clock)
    if retrieved>clock or str(latest.date())!=manifest['latest_completed']: raise ValueError('stale or future publication')
    reg=registry(data/'tickers.csv'); active=reg[reg.enabled]; baseline=pd.read_csv(data/'baseline.csv')
    if baseline.ticker.duplicated().any(): raise ValueError('duplicate baseline')
    h=pd.read_csv(paths['daily_prices.csv.gz'],parse_dates=['date']); h=h[h.ticker.isin(list(active.ticker)+['SPY'])]
    if h.date.max()>latest or h.duplicated(['ticker','date']).any(): raise ValueError('future or duplicate bars')
    raw=snapshot_from_registry(reg,baseline); raw=raw.merge(baseline[['ticker','cik']].rename(columns={'cik':'source_cik'}),on='ticker',how='left');
    if (raw.source_cik.notna() & raw.cik.ne(raw.source_cik)).any(): raise ValueError('CIK mismatch')
    for col in [c for c in raw if c.endswith('_filed') or c=='asof']:
        if (pd.to_datetime(raw[col],errors='coerce')>clock.tz_localize(None)).any(): raise ValueError('future fundamental data')
    raw['sec_provenance_ok']=raw.apply(lambda r:validate_sec(r,clock),axis=1)
    raw['shares_provenance_ok']=raw.apply(lambda r:validate_shares(r,clock),axis=1)
    scored=synchronize(raw,h,asof=clock.date()); scored['group']=np.where(scored.completeness.ge(.75),'A','B'); scored['group_a_computable_rank']=scored.loc[scored.group.eq('A'),'ranking_score'].rank(method='first',ascending=False)
    symbols=list(active.ticker)+['SPY']; _, signals=archive_signals(h,symbols,clock)
    rows=[]
    for t in symbols:
        v=signals[t][0].loc[latest]; row={'ticker':t,**{'trm_'+k:None if pd.isna(v[k]) else bool(v[k]) for k in NAMES}}; row['trm_sma50_adjusted']=signals[t][1].rolling(50).mean().loc[latest]; row['trm_sma200_adjusted']=signals[t][2].loc[latest]; row['trm_missing']=int(v.isna().sum()); row['trm_state']='RED' if v.eq(False).sum()>=4 else 'GREEN' if v.eq(True).sum()>=4 else 'NO_DATA'; rows.append(row)
    bars=h[h.date.eq(latest)].drop(columns='date'); fields=['open','high','low','close','adj_close','volume','dividends','splits']; bars=bars[['ticker',*fields,'capital_gains']];
    if 'SPY' not in set(bars.ticker): raise ValueError('missing SPY')
    vals=bars[fields].apply(pd.to_numeric,errors='coerce'); invalid=~np.isfinite(vals).all(axis=1)|vals[['open','high','low','close','adj_close']].le(0).any(axis=1)|vals[['volume','dividends','splits']].lt(0).any(axis=1)|vals.low.gt(vals[['open','close']].min(axis=1))|vals.high.lt(vals[['open','close']].max(axis=1));
    if invalid.any(): raise ValueError('invalid session bars')
    frame=pd.DataFrame({'ticker':symbols}).merge(scored,on='ticker',how='left').merge(pd.DataFrame(rows),on='ticker').merge(bars,on='ticker',how='left'); frame['cik']=frame['ticker'].map(reg.set_index('ticker').cik); frame['stable_id']=frame.cik.map(lambda x: f'SEC-CIK:{int(x):010d}' if pd.notna(x) else None); frame.loc[frame.ticker.eq('SPY'),'stable_id']='ETF:US:SPY'; frame['session']=str(latest.date()); frame['observed_utc']=clock.isoformat(); frame['price_stage_started_utc']=retrieved.isoformat(); frame['fundamental_retrieval_utc']=frame.get('sec_retrieved_utc',pd.Series(None,index=frame.index)); frame['price_source']='Yahoo Finance'; frame['fundamental_source']='SEC EDGAR'; frame['app_version']='v2.7.1'; frame['methodology']='Investment Score v1.1 / QR-006.1.0'; frame['observation_type']='ARCHIVE_EXAMPLE' if example else 'LIVE'; frame['bar_missing']=frame.close.isna(); frame['capital_gains_unavailable']=frame.capital_gains.isna(); frame['fundamental_provenance']=np.where(frame.sec_provenance_ok.eq(True),'RECORDED','UNKNOWN');
    frame.loc[frame.ticker.eq('SPY'),'sma50']=frame.loc[frame.ticker.eq('SPY'),'trm_sma50_adjusted']; frame.loc[frame.ticker.eq('SPY'),'sma200']=frame.loc[frame.ticker.eq('SPY'),'trm_sma200_adjusted']
    frame['price_retrieval_utc']=None
    frame['provenance_gate_pass']=False
    frame['eligible_rank']=np.nan
    frame['evaluation_completed_utc']=pd.Timestamp.now(tz='UTC').isoformat()
    if not example:
        if not price_stage: raise ValueError('current verified stage required; old archive is not LIVE')
        from engine.price_receipts import receipts
        audit=price_data/'provider_audit.jsonl'
        hashes['provider_audit.jsonl']=sha(audit); paths['provider_audit.jsonl']=audit
        received=receipts(audit,bars,latest,clock)
        frame['price_retrieval_utc']=frame.ticker.map(received)
        if frame.bar_missing.any() or frame.price_retrieval_utc.isna().any(): raise ValueError('missing verified daily receipts')
        if not frame.loc[frame.ticker.ne('SPY'),'sec_provenance_ok'].eq(True).all(): raise ValueError('SEC provenance incomplete; refresh required')
        # Preserve application scores, but do not label unverified share-based valuation as reliable.
        frame['research_quality_status']=np.where(frame.shares_provenance_ok.eq(True),'RECORDED','SHARES_PROVENANCE_UNKNOWN')
        frame['provenance_gate_pass']=frame.group.eq('A') & frame.shares_provenance_ok.eq(True) & frame.status.eq('AUTOMATED_CHECK_ONLY')
        # A/B is computational completeness; no approved new model eligibility rule.
        frame['eligible_rank']=frame['group_a_computable_rank'].where(frame.provenance_gate_pass)
    else:
        frame['research_quality_status']='EXAMPLE_ONLY'
    if hashes!={n:sha(p) for n,p in paths.items()}: raise ValueError('inputs changed during capture')
    meta={'session':str(latest.date()),'observed_utc':clock.isoformat(),'input_hashes':hashes,'example':example,'app_version':'v2.7.1','methodology_hashes':{n:sha(base/'engine'/n) for n in ('scoring.py','price_sync.py','technical_risk.py','refresh.py','research_provenance.py','live_research.py','price_receipts.py','private_research_store.py')}}
    if not example:
        from engine.private_research_store import retain_inputs
        retain_inputs(root,paths,hashes)
    return store(root,frame,meta,revision)
