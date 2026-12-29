"""Synthetic test only: never writes real research data or contacts providers."""
import datetime as dt, hashlib, tempfile, json, unittest
from pathlib import Path
import pandas as pd
from engine.research_freshness import session_state, schedule
from engine.live_research import capture, verify

class EndToEnd(unittest.TestCase):
    def test_capture_and_refuse_missing_receipt(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d); base=root/'base'; data=base/'data'; data.mkdir(parents=True)
            # Code files for method hashes are identical to tested source.
            import shutil
            shutil.copytree(Path(__file__).resolve().parents[1]/'engine',base/'engine')
            now=pd.Timestamp.now(tz='UTC'); latest,_,_=session_state(None,now)
            cal=schedule(latest.year-2,latest.year)
            dates=pd.DatetimeIndex(cal.index).tz_localize(None); dates=dates[dates<=latest][-300:]
            pd.DataFrame([dict(ticker='FAKE',cik=1,enabled=True,fundamental_enabled=True,technical_enabled=True)]).to_csv(data/'tickers.csv',index=False)
            end=(now.date()-dt.timedelta(days=40)).isoformat(); filing=(now.date()-dt.timedelta(days=20)).isoformat()
            row=dict(ticker='FAKE',cik=1,status='AUTOMATED_CHECK_ONLY',asof=now.date().isoformat(),
                     sec_retrieved_utc=(now-pd.Timedelta(seconds=1)).isoformat(),sec_response_sha256='a'*64,
                     shares_retrieved_utc=(now-pd.Timedelta(seconds=1)).isoformat(),shares_response_sha256='b'*64,
                     shares_outstanding=100,shares_asof=end,shares_filed=filing,revenue_yoy=.1,
                     price=10,quote_date=latest.date().isoformat(),sma50=10,sma200=10,rsi14=50,mom12_1=.1,mom6_1=.1)
            for name,val in zip(('revenue','op_income','net_income','cfo','capex'),(1000,100,80,90,20)):
                row.update({name+'_ttm':val,name+'_end':end,name+'_filed':filing})
            pd.DataFrame([row]).to_csv(data/'baseline.csv',index=False); (data/'refresh_log.csv').write_text('ticker,source,metric,result,details\n')
            stage=root/'stage'; stage.mkdir()
            bars=pd.DataFrame([dict(date=day,ticker=t,open=10,high=11,low=9,close=10,adj_close=10,volume=100,dividends=0,splits=0,capital_gains=0) for t in ('FAKE','SPY') for day in dates])
            archive=stage/'daily_prices.csv.gz'; bars.to_csv(archive,index=False,compression='gzip')
            (stage/'research_update.json').write_text(json.dumps(dict(result='PASS',latest_completed=str(latest.date()),success_utc=(now-pd.Timedelta(minutes=1)).isoformat(),files={'daily_prices.csv.gz':hashlib.sha256(archive.read_bytes()).hexdigest()})))
            audit=stage/'provider_audit.jsonl'
            entries=[dict(source='yfinance',ticker=t,utc=(now-pd.Timedelta(seconds=1)).isoformat(),rows=[dict(date=str(latest.date()),open=10,high=11,low=9,close=10,adj_close=10,volume=100)]) for t in ('FAKE','SPY')]
            audit.write_text('\n'.join(map(json.dumps,entries)))
            p=capture(base,root/'private',price_stage=stage)
            m=verify(p); self.assertEqual(m['rows'],2)
            result=pd.read_csv(p/'snapshot.csv.gz'); self.assertTrue(result.price_retrieval_utc.notna().all())
            self.assertEqual(result.loc[result.ticker.eq('FAKE'),'fundamental_provenance'].iloc[0],'RECORDED')
            audit.write_text(json.dumps(entries[0]))
            with self.assertRaisesRegex(ValueError,'missing verified daily receipts'):
                capture(base,root/'separate',price_stage=stage)
