import unittest
from historical_sec_loader import accepted,rows,collect
class Tests(unittest.TestCase):
    def test_timezone(self): self.assertEqual(accepted('2020-01-01T12:00:00-05:00'),'2020-01-01T17:00:00+00:00')
    def test_naive(self): self.assertIsNone(accepted('2020-01-01T12:00:00'))
    def test_missing(self): self.assertIsNone(accepted(None))
    def test_columns(self):
        with self.assertRaises(ValueError): list(rows({},1))
    def test_amendment(self):
        obj=dict(accessionNumber=['0000000001-20-000001'],form=['10-K/A'],filingDate=['2020-03-01'],reportDate=['2019-12-31'],acceptanceDateTime=['2020-03-01T12:00:00Z'],primaryDocument=['a.htm'])
        self.assertTrue(list(rows(obj,1))[0]['amendment'])
    def test_mismatch(self):
        class F:
            def get(self,p): return {'cik':2}
        with self.assertRaises(ValueError): collect(F(),1)
if __name__=='__main__': unittest.main()
