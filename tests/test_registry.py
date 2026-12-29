import unittest
from dataclasses import replace
from engine.corporate_actions_registry import Registry, Record
class RegistryTests(unittest.TestCase):
    def setUp(self):
        self.g=Registry(); self.r=Record('X',1,'X','2024-01-02','split','2','fixture','2024-01-01T00:00:00+00:00','2024-01-01T01:00:00+00:00',synthetic=True)
    def test_idempotence(self):
        self.g.append(self.r); h=self.g.digest(); self.g.append(self.r); self.assertEqual(h,self.g.digest())
    def test_conflict(self):
        self.g.append(self.r)
        with self.assertRaises(ValueError): self.g.append(replace(self.r,amount='3'))
    def test_future(self):
        self.g.append(self.r); self.assertEqual(self.g.asof('2024-01-01T00:30:00+00:00',True),())
    def test_separation(self):
        self.g.append(self.r); self.assertEqual(self.g.asof('2024-01-03T00:00:00+00:00'),())
    def test_unknown(self):
        self.g.append(replace(self.r,synthetic=False,published=None)); self.assertEqual(self.g.asof('2024-01-03T00:00:00+00:00'),())
    def test_revision(self):
        self.g.append(self.r); self.g.append(replace(self.r,revision=2,amount='3',observed='2024-01-02T01:00:00+00:00'))
        self.assertEqual(self.g.asof('2024-01-01T02:00:00+00:00',True)[0].amount,'2'); self.assertEqual(self.g.asof('2024-01-03T00:00:00+00:00',True)[0].amount,'3')
    def test_invalid(self):
        for r in [replace(self.r,amount='NaN'),replace(self.r,observed='2024-01-01'),replace(self.r,revision=2),replace(self.r,kind='spinoff')]:
            with self.assertRaises(ValueError): self.g.append(r)
    def test_no_coverage_claim(self):
        self.assertEqual(self.g.asof('2024-01-03T00:00:00+00:00'),()); self.assertFalse(hasattr(self.g,'complete'))
