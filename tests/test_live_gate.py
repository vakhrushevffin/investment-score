import unittest
from pathlib import Path
from engine.corporate_actions_live_gate import diagnose
class Gate(unittest.TestCase):
    def run_gate(self): return diagnose(Path('data/registry_seed.json'),['HON','AAPL','SPY'],'2026-12-28','2026-12-29T08:00:00+00:00')
    def test_seed(self): self.assertEqual([r['reference_event_count'] for r in self.run_gate()['rows']],[2,1,0])
    def test_causality(self): self.assertTrue(all(r['causal_event_count']==0 for r in self.run_gate()['rows']))
    def test_unknown(self): self.assertTrue(all(r['corporate_actions_coverage']=='UNKNOWN' for r in self.run_gate()['rows']))
    def test_hon(self): self.assertEqual(self.run_gate()['rows'][0]['price_reconciliation'],'UNRESOLVED')
    def test_gate(self): self.assertFalse(self.run_gate()['live_archiving_allowed']); self.assertTrue(all(not r['automatic_adjustment'] and not r['financial_results_allowed'] for r in self.run_gate()['rows']))
    def test_future(self):
        with self.assertRaises(ValueError): diagnose('data/registry_seed.json',[],'2027-01-01','2026-12-29T08:00:00+00:00')
    def test_determinism(self): self.assertEqual(self.run_gate(),self.run_gate())
