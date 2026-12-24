"""Opt-in research-only archival hook. No public upload or application deploy."""
import argparse, json, os, re, subprocess, tempfile, shutil
from pathlib import Path
from engine.live_research import capture, sha, verify
from engine.private_research_store import private_root, record_failure

def run(*args,cwd=None):
    result=subprocess.run(args,cwd=cwd,text=True,stdout=subprocess.PIPE,stderr=subprocess.PIPE,check=False)
    if result.returncode: raise RuntimeError(f'{args[0]} operation failed ({result.returncode})')
    return result.stdout.strip()

def private_repo(name,info):
    if not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+',name or ''): raise ValueError('invalid archive repository')
    if info.get('private') is not True or info.get('visibility')!='private' or info.get('full_name','').lower()!=name.lower():
        raise ValueError('archive repository not verified private')
    if name.lower()==os.environ.get('GITHUB_REPOSITORY','').lower(): raise ValueError('archive must be separate')

def publication_check(base, stage, diagnostic):
    p=json.loads(Path(diagnostic).read_text())
    if p.get('result') not in ('PUBLISHED','UNCHANGED') or p.get('target_ref')!='refs/heads/investment-score-v2.7.1':
        raise ValueError('no successful production data publication')
    if p.get('head')!=run('git','rev-parse','HEAD',cwd=base): raise ValueError('publication HEAD mismatch')
    for n in ('daily_prices.csv.gz','sma_strategy_ledger.jsonl','strategy_research.json','strategy_research_qqq.csv.gz','strategy_research_operations.csv.gz'):
        if sha(Path(base)/'data'/n)!=sha(Path(stage)/n): raise ValueError('candidate differs from published input')
    # Actual stage verification ran in previous workflow step. Recheck manifest file hashes.
    report=json.loads((Path(stage)/'research_update.json').read_text())
    if report.get('result')!='PASS' or p.get('qqq_date')!=report.get('latest_completed'): raise ValueError('publication session mismatch')
    for n,h in report['files'].items():
        if sha(Path(stage)/n)!=h: raise ValueError('stage hash mismatch')

def main():
    a=argparse.ArgumentParser()
    a.add_argument('--stage',required=True,type=Path); a.add_argument('--publication',required=True,type=Path)
    args=a.parse_args(); base=Path.cwd()
    if os.environ.get('QR006_PRIVATE_DATA_APPROVED')!='true': raise SystemExit('Private archival rights not confirmed')
    name=os.environ.get('QR006_ARCHIVE_REPO','')
    if not os.environ.get('GH_TOKEN') or not os.environ.get('SEC_CONTACT_EMAIL'): raise SystemExit('Missing configured private archive access or SEC contact')
    if not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+',name): raise SystemExit('Invalid private repository name')
    private_repo(name,json.loads(run('gh','api','repos/'+name)))
    with tempfile.TemporaryDirectory(prefix='qr006-') as temp:
        work=Path(temp); repo=work/'archive'; study=work/'study'
        run('gh','auth','setup-git')
        run('gh','repo','clone',name,str(repo),'--','--depth=1')
        root=repo/'research'
        if root.is_symlink(): raise ValueError('invalid archive directory')
        root.mkdir(mode=0o700,exist_ok=True); root.chmod(0o700)
        private_root(root)
        failed=False
        try:
            publication_check(base,args.stage,args.publication)
            from engine.research_freshness import session_state
            import pandas as pd
            session=str(session_state(None,pd.Timestamp.now(tz='UTC'))[0].date())
            if (root/session).exists():
                verify(root/session)
                print('Existing session verified; no overwrite and no second SEC refresh')
                return
            # Run the existing SEC refresh only on an isolated copy; no change to app data.
            for folder in ('engine','scripts'):
                shutil.copytree(base/folder,study/folder,ignore=shutil.ignore_patterns('__pycache__'))
            (study/'data').mkdir()
            for n in ('baseline.csv','tickers.csv','refresh_log.csv'):
                shutil.copy2(base/'data'/n,study/'data'/n)
            run('python','-m','scripts.update_data','--mode','fundamentals','--batch-size','20',cwd=study)
            capture(study,root,price_stage=args.stage)
        except Exception as exc:
            failed=True
            record_failure(root,exc)
        # Hard operator-controlled storage budget; no force push or automatic purchases.
        quota=int(os.environ.get('QR006_ARCHIVE_LIMIT_BYTES','500000000'))
        if quota<=0 or sum(p.stat().st_size for p in root.rglob('*') if p.is_file())>quota:
            raise SystemExit('Private research storage limit reached; not published')
        private_repo(name,json.loads(run('gh','api','repos/'+name)))
        run('git','add','--','research',cwd=repo)
        if run('git','status','--porcelain',cwd=repo):
            run('git','-c','user.name=github-actions[bot]','-c','user.email=41898282+github-actions[bot]@users.noreply.github.com',
                'commit','-m','Append private research observation',cwd=repo)
            run('git','push',cwd=repo)
        if failed: raise SystemExit('Research capture failed; private error recorded')
        print('Private research archive saved')

if __name__=='__main__': main()
