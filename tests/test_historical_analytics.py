from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import pandas as pd
from engine.historical_analytics import cycles, high_low
from engine.sma_strategy import model_run, prepare
from scripts.update_sma_ledger import records, update
from scripts.backfill_history import extend
from test_sma_strategy import fixture


class HistoricalTests(unittest.TestCase):
    def test_cycles_and_tied_peak(self):
        index=pd.date_range('2020-01-01',periods=9)
        result=cycles(pd.Series([100,100,80,90,70,100,120,110,115],index=index))
        self.assertEqual(result.status.tolist(),['RECOVERED','OPEN'])
        self.assertEqual(result.peak_date.iloc[0],index[1])
        self.assertEqual(result.trough_date.iloc[0],index[4])
        self.assertEqual(result.recovery_days.iloc[0],1)

    def test_high_low_does_not_order_same_day(self):
        index=pd.date_range('2020-01-01',periods=3)
        result=high_low(pd.Series([100,200,150],index=index),pd.Series([90,95,100],index=index))
        self.assertTrue(pd.isna(result.iloc[0]))
        self.assertAlmostEqual(result.iloc[1],-.05)

    def test_first_open_and_custom_reset(self):
        q=prepare(fixture(),'SPY')
        full,events,_=model_run(q,'SPY','Buy & Hold',start_index=0)
        self.assertEqual(full.index[0],q.index[0])
        self.assertIsNone(events[0]['event_close'])
        curve,events,_=model_run(q,'SPY','SMA200',start_index=205)
        self.assertEqual(curve.index[0],q.index[205])
        self.assertTrue(all(e['event_date']>=q.index[204].strftime('%F') for e in events))

    def test_history_rebuild_does_not_report_new_events(self):
        q=fixture()
        with TemporaryDirectory() as root:
            file=Path(root)/'ledger.jsonl'
            update(q.iloc[2:],file,['SPY'])
            update(q,file,['SPY'])
            self.assertEqual(update(q,file,['SPY']),0)
            old,new=list(records(file))
            self.assertEqual(new['kind'],'REVISION')
            self.assertEqual(new['new'],[])
            self.assertTrue(old['changes'])

    def test_backfill_keeps_old_bars_and_checks_overlap(self):
        q=fixture().assign(high=lambda x:x.close,low=lambda x:x.close,
                           adj_close=lambda x:x.close,volume=100,splits=0)
        old=q.iloc[2:].copy()
        merged=extend(old,q,'SPY')
        pd.testing.assert_frame_equal(merged.reset_index(drop=True),q)
        candidate=q.copy()
        candidate.loc[3,'adj_close']+=1
        with self.assertRaisesRegex(ValueError,'Overlap differs'):
            extend(old,candidate,'SPY')
