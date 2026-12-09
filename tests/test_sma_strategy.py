from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import exchange_calendars as xc
import numpy as np
import pandas as pd
from engine.sma_strategy import model_run, prepare, statistics
from scripts.update_sma_ledger import records, update


def fixture():
    dates = xc.get_calendar('XNYS').sessions_in_range('2024-01-02','2024-12-31')[:210]
    close = np.r_[np.full(199,10.), 10., 12.,9.,9.,np.full(7,11.)]
    return pd.DataFrame(dict(date=dates,ticker='SPY',open=close,close=close,
                             dividends=0.,capital_gains=0.))


class StrategyTests(unittest.TestCase):
    def test_rolling_equality_and_both_directions(self):
        q = prepare(fixture(),'SPY')
        for name,n in [('SMA50',50),('SMA200',200)]:
            c,e,a = model_run(q,'SPY',name)
            self.assertEqual(a.first_valid_index(),q.index[n-1])
            self.assertEqual(a.iloc[199],10)
            self.assertAlmostEqual(a.iloc[200],10+2/n)
            self.assertEqual([x['side'] for x in e][:3],['BUY','SELL','BUY'])
            self.assertEqual([x['event_kind'] for x in e][:3],['INITIAL','CROSS','CROSS'])
            self.assertEqual(e[1]['event_date'],q.index[201].date().isoformat())
            self.assertEqual(e[1]['execution_date'],q.index[202].date().isoformat())
            self.assertEqual(e[1]['execution_price'],9)
            self.assertAlmostEqual(e[1]['pnl_usd'],-25_000)
            self.assertAlmostEqual(statistics(c,e)['max_drawdown'],-.25)

    def test_costs_dividends_and_conservation(self):
        data=fixture()
        data.loc[202,'dividends']=1
        q=prepare(data,'SPY')
        curve,events,_=model_run(q,'SPY','SMA50',10)
        sale=events[1]
        qty=100000/1.001/12
        expected=qty*(9*.999+1)-100000
        self.assertAlmostEqual(sale['pnl_usd'],expected)
        self.assertAlmostEqual(sale['costs'],qty*9*.001)
        np.testing.assert_allclose(curve.equity,curve.cash+curve.shares*curve.close)
        np.testing.assert_allclose(curve.equity-100000,curve.realized+curve.unrealized)

    def test_prior_run_unchanged_by_future(self):
        q=prepare(fixture(),'SPY')
        short,old,_=model_run(q.iloc[:202],'SPY','SMA50')
        longer,current,_=model_run(q,'SPY','SMA50')
        self.assertEqual(old[-1]['status'],'PENDING')
        self.assertEqual(old[-1]['id'],current[1]['id'])
        pd.testing.assert_frame_equal(short,longer.loc[short.index])

    def test_missing_open_and_rejection_of_missing_session(self):
        data=fixture()
        data.loc[202,'open']=np.nan
        q=prepare(data,'SPY')
        _,events,_=model_run(q,'SPY','SMA50')
        self.assertEqual(events[1]['status'],'NO_OPEN')
        self.assertNotIn('execution_date',events[1])
        with self.assertRaisesRegex(ValueError,'Missing XNYS'):
            prepare(data.drop(index=202),'SPY')
        with self.assertRaisesRegex(ValueError,'201'):
            model_run(q.iloc[:200],'SPY','SMA50')

    def test_independent_benchmark(self):
        q=prepare(fixture(),'SPY')
        benchmark,events,_=model_run(q,'SPY','Buy & Hold')
        sma,_,_=model_run(q,'SPY','SMA200')
        self.assertEqual(len(events),1)
        self.assertTrue(benchmark.shares.gt(0).all())
        self.assertFalse(benchmark.equity.equals(sma.equity))

    def test_persistence_append_revision_and_replay(self):
        data=fixture()
        with TemporaryDirectory() as tmp:
            path=Path(tmp)/'ledger.jsonl'
            self.assertEqual(update(data.iloc[:201],path,['SPY']),1)
            self.assertEqual(update(data.iloc[:201],path,['SPY']),0)
            self.assertEqual(update(data,path,['SPY']),1)
            edited=data.copy()
            edited.loc[199,'close']=8
            self.assertEqual(update(edited,path,['SPY']),1)
            self.assertEqual(update(edited,path,['SPY']),0)
            first,second,third=list(records(path))
            self.assertEqual([r['kind'] for r in (first,second,third)],['INITIAL','UPDATE','REVISION'])
            self.assertTrue(second['new'])
            self.assertTrue(third['retired'])
            self.assertNotEqual(first['hash'],third['hash'])
            self.assertEqual(third['previous_hash'],second['hash'])
