import unittest
from engine.corporate_actions_review import review_rows
class Review(unittest.TestCase):
    def setUp(self): self.rows=[dict(ticker='HON',price_reconciliation='UNRESOLVED',corporate_actions_coverage='UNKNOWN'),dict(ticker='AAPL',price_reconciliation='NOT_TESTED',corporate_actions_coverage='UNKNOWN')]
    def test_hon(self): self.assertEqual(review_rows(self.rows)[0]['status'],'Требует проверки')
    def test_unknown(self): self.assertEqual(review_rows(self.rows,[dict(ticker='AAPL',unknown_event=True)])[1]['status'],'Требует проверки')
    def test_difference(self): self.assertIn('PRICE_DISCREPANCY',review_rows(self.rows,[dict(ticker='AAPL',relative_difference=-.002)])[1]['reasons'])
    def test_boundary(self): self.assertFalse(review_rows(self.rows,[dict(ticker='AAPL',relative_difference=.001)])[1]['reasons'])
    def test_nan(self): self.assertIn('INVALID_COMPARISON',review_rows(self.rows,[dict(ticker='AAPL',relative_difference=float('nan'))])[1]['reasons'])
    def test_no_permission(self): self.assertTrue(all(not x['financial_results_allowed'] for x in review_rows(self.rows)))
    def test_duplicate(self):
        with self.assertRaises(ValueError): review_rows(self.rows+self.rows)
    def test_unknown_ticker(self):
        with self.assertRaises(KeyError): review_rows(self.rows,[dict(ticker='ZZZ',unknown_event=True)])
