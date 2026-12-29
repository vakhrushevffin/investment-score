import argparse,json
from engine.corporate_actions_live_gate import diagnose
p=argparse.ArgumentParser(); p.add_argument('--seed',default='data/registry_seed.json'); p.add_argument('--session',required=True); p.add_argument('--cutoff',required=True); p.add_argument('symbols',nargs='+'); a=p.parse_args(); print(json.dumps(diagnose(a.seed,a.symbols,a.session,a.cutoff),indent=2))
