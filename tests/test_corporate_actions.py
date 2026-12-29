import unittest
from dataclasses import replace
from datetime import date, datetime, timezone, timedelta
from decimal import Decimal as D
from engine.corporate_actions import Event, Coverage, evaluate

class TestActions(unittest.TestCase):
    def setUp(self):
        self.t = datetime(2026,1,5,22,tzinfo=timezone.utc)
        self.day = self.t.date()
        self.c = Coverage('TEST',self.day,self.t,True)
        self.e = Event('1','TEST',self.day,self.t,self.t,'split',D(4),'SYNTHETIC')
    def calc(self, events=(), close='100', prev='100', **kw):
        return evaluate('TEST',self.day,self.t,D(prev),D(close),D(10),events,kw.pop('coverage',self.c),**kw)
    def test_no_event(self): self.assertEqual(self.calc(close='110').total_return,D('.1'))
    def test_split(self):
        r=self.calc([self.e],prev='400'); self.assertEqual((r.shares,r.value,r.total_return),(D(40),D(4000),D(0)))
    def test_reverse(self): self.assertEqual(self.calc([replace(self.e,amount=D('.5'))],close='200').total_return,0)
    def test_dividend(self):
        r=self.calc([replace(self.e,kind='dividend',amount=D(2))],close='98'); self.assertEqual((r.dividend_receivable,r.total_return),(D(20),D(0)))
    def test_special(self): self.assertEqual(self.calc([replace(self.e,kind='special_dividend',amount=D(20))],close='80').total_return,0)
    def test_spinoff(self): self.assertEqual(self.calc([replace(self.e,kind='spinoff',amount=D('.5'),child='CHILD')],close='90',child_prices={'CHILD':D(20)}).total_return,0)
    def test_missing_child(self):
        with self.assertRaises(ValueError): self.calc([replace(self.e,kind='spinoff',child='CHILD')])
    def test_duplicate(self): self.assertEqual(self.calc([self.e,self.e],prev='400').shares,40)
    def test_conflict(self):
        with self.assertRaises(ValueError): self.calc([self.e,replace(self.e,amount=D(2))])
    def test_combined(self):
        with self.assertRaises(ValueError): self.calc([self.e,replace(self.e,id='2')])
    def test_future(self):
        with self.assertRaises(ValueError): self.calc([replace(self.e,observed=self.t+timedelta(days=1))])
    def test_missing_coverage(self):
        with self.assertRaises(ValueError): self.calc(coverage=replace(self.c,complete=False))
    def test_adjusted(self):
        with self.assertRaises(ValueError): self.calc(price_basis='splits')
    def test_real(self):
        with self.assertRaises(ValueError): self.calc([replace(self.e,synthetic=False)])
    def test_bad_amount(self):
        for x in ('0','-1','NaN','Infinity'):
            with self.subTest(x=x), self.assertRaises(ValueError): self.calc([replace(self.e,amount=D(x))])
    def test_bad_provenance(self):
        with self.assertRaises(ValueError): self.calc([replace(self.e,published=self.t+timedelta(days=1))])
    def test_wrong_currency(self):
        with self.assertRaises(ValueError): self.calc([replace(self.e,currency='EUR')])
    def test_unsupported(self):
        with self.assertRaises(ValueError): self.calc([replace(self.e,kind='merger')])
    def test_repeat_pure(self): self.assertEqual(self.calc([self.e]),self.calc([self.e]))
    def test_naive(self):
        with self.assertRaises(ValueError): self.calc([replace(self.e,observed=self.t.replace(tzinfo=None))])
