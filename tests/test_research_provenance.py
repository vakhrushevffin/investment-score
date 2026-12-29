import datetime as dt
import hashlib, json, tempfile, unittest
from pathlib import Path
from unittest.mock import Mock, patch
import pandas as pd
from engine.research_provenance import validate_sec, validate_shares
from engine.private_research_store import private_root, retain_inputs, record_failure
from engine.price_receipts import receipts
from engine.refresh import refresh

class Provenance(unittest.TestCase):
    def test_guard(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'public'; p.mkdir(mode=0o755)
            with self.assertRaises(ValueError): private_root(p)
    def test_retention_and_failure(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'input'; p.write_bytes(b'test'); h=hashlib.sha256(b'test').hexdigest()
            r=Path(d)/'private'; retain_inputs(r,{'x':p},{'x':h}); retain_inputs(r,{'x':p},{'x':h})
            self.assertEqual((r/'inputs'/h).read_bytes(),b'test')
            record_failure(r,ValueError('secret')); self.assertNotIn('secret',next((r/'failures').iterdir()).read_text())
    def test_invalid_timestamp(self):
        self.assertFalse(validate_sec({'sec_retrieved_utc':'2026-12-24'},'2026-12-24T10:00Z'))
        self.assertFalse(validate_sec({'sec_retrieved_utc':'2026-12-24T11:00Z','sec_response_sha256':'a'*64},'2026-12-24T10:00Z'))
    def test_receipt_matches_only_exact_price(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'a'; bar=dict(open=10,high=11,low=9,close=10,adj_close=10,volume=12)
            p.write_text(json.dumps(dict(source='yfinance',ticker='X',utc='2026-12-24T08:00Z',rows=[dict(bar,date='2026-12-23')]))+'\n')
            f=pd.DataFrame([dict(bar,ticker='X')]); self.assertIn('X',receipts(p,f,'2026-12-23','2026-12-24T09:00Z'))
            f.loc[0,'close']=11; self.assertEqual(receipts(p,f,'2026-12-23','2026-12-24T09:00Z'),{})
    def test_refresh_success_and_failure(self):
        raw=pd.DataFrame([dict(ticker='X',cik=1),dict(ticker='GOOGL',cik=2,shares_retrieved_utc='2020-01-01T00:00Z')])
        session=Mock(); a=Mock(); a.json.return_value={'cik':1,'facts':{}}; a.content=b'{"cik":1,"facts":{}}'
        b=Mock(); b.json.return_value={'cik':2,'facts':{}}; b.content=b'{"cik":2,"facts":{}}'
        session.get.side_effect=[a,b]
        with patch('engine.refresh.requests.Session',return_value=session),patch('engine.refresh.time.sleep'):
            result,_=refresh(raw,'test@example.org',refresh_prices=False)
        x=result.set_index('ticker'); self.assertTrue(validate_sec(x.loc['X'],pd.Timestamp.now(tz='UTC')))
        self.assertEqual(x.loc['X','sec_response_sha256'],hashlib.sha256(a.content).hexdigest())
        self.assertEqual(x.loc['GOOGL','shares_retrieved_utc'],'2020-01-01T00:00Z')
        session.get.side_effect=RuntimeError('failed')
        with patch('engine.refresh.requests.Session',return_value=session),patch('engine.refresh.time.sleep'):
            second,_=refresh(result,'test@example.org',refresh_prices=False)
        self.assertEqual(second.set_index('ticker').loc['X','sec_retrieved_utc'],x.loc['X','sec_retrieved_utc'])
        self.assertFalse(validate_sec(second.set_index('ticker').loc['X'],pd.Timestamp.now(tz='UTC')))
