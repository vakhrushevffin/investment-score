import unittest, copy, json, hashlib, io
from datetime import datetime, timezone
from unittest.mock import patch
from engine.corporate_actions_collector import discover,fetch
T=datetime(2026,1,2,tzinfo=timezone.utc)
def fixture():
    return {'cik':'123','filings':{'recent':{'accessionNumber':['0000000123-26-000001'],'form':['8-K'],'acceptanceDateTime':['2026-01-01T12:00:00Z'],'primaryDocument':['report.htm'],'items':['8.01']}}}
class CollectorTests(unittest.TestCase):
    def test_candidate(self):
        r=discover(fixture(),123,T)[0]; self.assertEqual(r['status'],'CANDIDATE'); self.assertFalse(r['coverage_complete']); self.assertNotIn('amount',r)
    def test_wrong_cik(self):
        with self.assertRaises(ValueError): discover(fixture(),124,T)
    def test_future(self):
        with self.assertRaises(ValueError): discover(fixture(),123,datetime(2025,1,1,tzinfo=timezone.utc))
    def test_naive(self):
        with self.assertRaises(ValueError): discover(fixture(),123,T.replace(tzinfo=None))
    def test_malformed_columns(self):
        p=fixture(); p['filings']['recent']['items']=[]
        with self.assertRaises(ValueError): discover(p,123,T)
    def test_path(self):
        p=fixture(); p['filings']['recent']['primaryDocument']=['../x']
        with self.assertRaises(ValueError): discover(p,123,T)
    def test_empty(self):
        p=fixture(); p['filings']['recent']['form']=['4']; self.assertEqual(discover(p,123,T),[])
    def test_duplicate(self):
        p=fixture(); r=p['filings']['recent']; r.update({k:v*2 for k,v in r.items()})
        with self.assertRaises(ValueError): discover(p,123,T)
    @patch('engine.corporate_actions_collector.time.sleep')
    def test_fetch_mock(self,_):
        raw=json.dumps(fixture()).encode()
        report,body=fetch(123,'test@example.com',lambda *a,**k:io.BytesIO(raw)); self.assertEqual(body,raw); self.assertEqual(report['sha256'],hashlib.sha256(raw).hexdigest()); self.assertFalse(report['coverage_complete'])
    def test_contact(self):
        with self.assertRaises(ValueError): fetch(123,'')
