import argparse, sys
from engine.live_research import capture
from engine.private_research_store import record_failure

def main():
    p=argparse.ArgumentParser()
    p.add_argument('--root',required=True); p.add_argument('--base',default='.')
    p.add_argument('--price-stage'); p.add_argument('--example',action='store_true'); p.add_argument('--example-clock')
    a=p.parse_args()
    try:
        capture(a.base,a.root,example=a.example,now=a.example_clock,price_stage=a.price_stage)
        print('Research capture complete'); return 0
    except Exception as e:
        try: record_failure(a.root,e)
        except Exception: print('Private failure journal unavailable',file=sys.stderr)
        print('Research capture blocked: '+type(e).__name__,file=sys.stderr); return 1
if __name__=='__main__': sys.exit(main())
