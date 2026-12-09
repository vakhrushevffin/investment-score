from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import pandas as pd
from engine.drawdown import history
from engine.sma_strategy import model_run, prepare
from scripts.update_sma_ledger import current_records, records, update
from scripts.safe_price_update import registry_symbols


def fixture(n=235):
    import exchange_calendars as xc
    sessions=xc.get_calendar('XNYS').sessions_in_range('2024-01-02','2024-12-31')[:n]
    prices=[100+(i//8%2)*25 for i in range(len(sessions))]
    return pd.DataFrame(dict(ticker='QQQ', date=sessions, open=prices,close=prices,
                             dividends=0,capital_gains=0))


class FinalTests(unittest.TestCase):
    def test_replay_skipped_days_failure_and_revision(self):
        rows=fixture()
        with TemporaryDirectory() as folder:
            path=Path(folder)/'ledger'
            self.assertEqual(update(rows.iloc[:212],path,['QQQ']),1)
            first=path.read_bytes()
            self.assertEqual(update(rows.drop(index=213),path,['QQQ']),0)
            self.assertEqual(path.read_bytes(),first)
            with patch('scripts.update_sma_ledger.os.replace',side_effect=OSError('simulated')):
                with self.assertRaises(OSError):
                    update(rows,path,['QQQ'])
            self.assertEqual(path.read_bytes(),first)
            self.assertEqual(update(rows,path,['QQQ']),1)
            self.assertEqual(update(rows,path,['QQQ']),0)
            q=prepare(rows,'QQQ')
            new_events={}
            for name in ('SMA50','SMA200','Buy & Hold'):
                curve,events,_=model_run(q,'QQQ',name)
                self.assertGreaterEqual(history(curve.equity).hwm.iloc[-1],curve.equity.iloc[-1])
                new_events.update((event['id'],event) for event in events)
            self.assertEqual(current_records(path)['QQQ']['events'],new_events)
            rows.loc[210,'close']=108
            self.assertEqual(update(rows,path,['QQQ']),1)
            self.assertTrue(path.read_bytes().startswith(first))
            last=list(records(path))[-1]
            self.assertEqual(last['kind'],'REVISION')
            self.assertFalse(last['new'])

    def test_unfinished_bar(self):
        rows=fixture()
        with patch('engine.sma_strategy.pd.Timestamp.now',return_value=pd.Timestamp('2024-01-01T00:00Z')):
            with self.assertRaisesRegex(ValueError,'unfinished'):
                prepare(rows,'QQQ')

    def test_adj_close_not_used_and_cash_dividend(self):
        rows=fixture().assign(adj_close=200)
        q=prepare(rows,'QQQ')
        first,_,_=model_run(q,'QQQ','SMA50')
        d=first.index[first.shares.eq(0)&first.shares.shift(fill_value=0).eq(0)][0]
        rows.loc[rows.date.eq(d),'dividends']=9
        rows['adj_close']=1
        result,_,_=model_run(prepare(rows,'QQQ'),'QQQ','SMA50')
        pd.testing.assert_frame_equal(first,result)

    def test_documented_publisher_excludes_unregistered_qqq(self):
        with TemporaryDirectory() as folder:
            path=Path(folder)/'tickers.csv'
            path.write_text('ticker,enabled,technical_enabled\nAAPL,True,True\n')
            self.assertEqual(registry_symbols(path),['AAPL','SPY'])

    def test_calendar_rejects_holiday(self):
        rows=fixture()
        holiday=rows.iloc[[0]].assign(date=pd.Timestamp('2024-07-04'))
        with self.assertRaisesRegex(ValueError,'XNYS'):
            prepare(pd.concat([rows,holiday]),'QQQ')

    def test_retrospective_revision_changes_history(self):
        rows=fixture()
        baseline,_,_=model_run(prepare(rows,'QQQ'),'QQQ','Buy & Hold')
        rows.loc[204,'close']*=.9
        revised,_,_=model_run(prepare(rows,'QQQ'),'QQQ','Buy & Hold')
        self.assertNotEqual(baseline.equity.iloc[4],revised.equity.iloc[4])
