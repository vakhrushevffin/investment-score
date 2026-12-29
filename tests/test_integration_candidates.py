import unittest
from engine.corporate_actions_integration import extract,stage
from engine.corporate_actions_registry import Registry
F=dict(source='https://www.sec.gov/example',accepted='2024-01-01T00:00:00+00:00',observed='2026-12-29T00:00:00+00:00')
class Integration(unittest.TestCase):
    def test_split(self): self.assertEqual(extract(b'4-for-1 stock split',F)[0]['amount'],'4')
    def test_reverse(self): self.assertEqual(extract(b'1-for-2 reverse stock split',F)[0]['amount'],'0.5')
    def test_dividend(self): self.assertEqual(extract(b'cash dividend of $0.25 per share',F)[0]['amount'],'0.25')
    def test_spin(self): self.assertEqual(extract(b'1 share of GE Vernova for every 4 shares',F)[0]['amount'],'0.25')
    def test_zero(self): self.assertEqual(extract(b'4-for-0 stock split',F),[])
    def test_hidden(self): self.assertEqual(extract(b'<script>4-for-1 stock split</script>',F),[])
    def test_no_promotion(self):
        r=Registry(); x=stage(r,F['observed'],b'proposed 4-for-1 stock split',F); self.assertFalse(x['live_enabled']); self.assertEqual(x['candidates'][0]['status'],'UNVERIFIED'); self.assertIsNone(x['candidates'][0]['effective']); self.assertEqual(r.asof(F['observed']),())
