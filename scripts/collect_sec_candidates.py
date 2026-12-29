import argparse, os, json
from pathlib import Path
from engine.corporate_actions_collector import fetch

def main():
    p=argparse.ArgumentParser(); p.add_argument('cik'); p.add_argument('output'); a=p.parse_args()
    report,raw=fetch(a.cik,os.environ['SEC_CONTACT_EMAIL'])
    dest=Path(a.output); dest.mkdir(parents=True,exist_ok=False)
    (dest/'response.json').write_bytes(raw)
    (dest/'candidates.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
if __name__=='__main__': main()
