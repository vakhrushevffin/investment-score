import csv, unittest
from pathlib import Path
from datetime import date, datetime, timezone
from decimal import Decimal as D
from engine.corporate_actions import Event, Coverage, evaluate

class HistoricalFixtures(unittest.TestCase):
    def test_documented_parameters(self):
        with (Path(__file__).resolve().parents[1]/'data/historical_event_fixtures.csv').open() as f:
            rows=list(csv.DictReader(f))
        self.assertEqual(len(rows),3)
        for r in rows:
            with self.subTest(symbol=r['symbol']):
                day=date.fromisoformat(r['session'])
                # Artificial clock, not actual historical publication or retrieval.
                t=datetime.combine(day,datetime.min.time(),timezone.utc)
                a=D(r['amount']); sym=r['symbol']; child=r['child']
                e=Event(sym,sym,day,t,t,r['kind'],a,r['source'],child=child)
                c=Coverage(sym,day,t,True)
                for market_move in (D('0'),D('0.03'),D('-0.07')):
                    prev=D(100); child_prices={child:D(40)} if child else {}
                    close=(prev*(1+market_move)-a*D(40)) if child else prev*(1+market_move)/a
                    result=evaluate(sym,day,t,prev,close,D(4),[e],c,child_prices)
                    self.assertEqual(result.total_return,market_move)
                    self.assertEqual(result.shares,D(4) if child else D(4)*a)
                    if child: self.assertEqual(result.child_shares,((child,D(1)),))
