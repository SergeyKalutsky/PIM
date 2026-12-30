"""Расчёт на условных артикулах. Все данные находятся в памяти."""
from copy import deepcopy
from datetime import date, timedelta
import unittest

from procurement_plan import plan


TODAY = date(2026, 1, 1)


def day(offset):
    return TODAY + timedelta(days=offset)


def sample():
    return dict(
        items=[dict(sku=k, code='GS'+k, name='Деталь '+k) for k in ('001','002','003','004')],
        stock=[dict(sku=k, on_hand=q, reserved=r)
               for k,q,r in [('001',42,7),('002',0,0),('003',45,5),('004',9,0)]],
        sales=[dict(sku=k, day=day(-1), qty=q) for k,q in [('001',120),('002',60),('003',30)]],
        orders=[dict(id='O1', sku='001', qty=60, cancelled=0, eta=day(6)),
                dict(id='O2', sku='003', qty=12, cancelled=12, eta=day(3))],
        receipts=[dict(id='R1', order_id='O1', qty=36, day=day(-1))])


class ProcurementPlan(unittest.TestCase):
    def test_snapshot(self):
        data = sample()
        original = deepcopy(data)
        a,b,c,d = plan(data, TODAY)
        self.assertEqual(len(a['daily']),30)
        self.assertEqual(a['daily'][6],dict(day=day(6),arrival=24,closing=31,missing=0))
        self.assertEqual(a['daily'][14],dict(day=day(14),arrival=0,closing=0,missing=1))
        self.assertEqual({k:v for k,v in a.items() if k!='daily'}, dict(code='GS001', name='Деталь 001', on_hand=42, reserved=7,
            free=35, rate=4, eta=day(6), incoming=24, gap=day(14), lost_days=16,
            shortage=61, balance=0, orders=[dict(id='O1', qty=60, cancelled=0,
                                                eta=day(6), received=36, open=24)]))
        self.assertEqual((b['gap'],b['lost_days'],b['shortage']), (TODAY,30,60))
        self.assertEqual((c['eta'],c['incoming'],c['balance'],c['orders'][0]['open']), (None,0,10,0))
        self.assertEqual((d['rate'],d['gap'],d['shortage'],d['balance'],d['orders']), (0,None,0,9,[]))
        self.assertEqual(data, original)
        self.assertEqual(plan(data, TODAY), [a,b,c,d])

    def test_delayed_and_received(self):
        data = sample()
        data['orders'][0]['eta'] = day(18)
        a = plan(data, TODAY)[0]
        self.assertEqual((a['gap'],a['lost_days'],a['shortage']), (day(8),16,61))
        self.assertEqual(sum(r['missing'] for r in a['daily'][:18]),37)
        self.assertEqual(a['daily'][18]['closing'],20)
        data['receipts'].append(dict(id='R2', order_id='O1', qty=24, day=TODAY))
        data['stock'][0]['on_hand'] += 24
        a = plan(data, TODAY)[0]
        self.assertEqual((a['free'],a['eta'],a['incoming'],a['orders'][0]['received']), (59,None,0,60))
        self.assertEqual((a['gap'],a['lost_days'],a['shortage']), (day(14),16,61))

    def test_lost_sales_do_not_consume_later_stock(self):
        data = sample()
        data['stock'][1]['on_hand'] = 10
        data['orders'].extend([dict(id='A',sku='002',qty=20,cancelled=3,eta=day(7)),
                               dict(id='B',sku='002',qty=40,cancelled=0,eta=day(7))])
        b = plan(data, TODAY)[1]
        self.assertEqual((b['eta'],b['incoming'],b['gap'],b['lost_days'],b['shortage'],b['balance']),
                         (day(7),57,day(5),2,4,11))

    def test_period_boundaries(self):
        data = sample()
        data['orders'].extend([dict(id=str(n),sku='002',qty=2,cancelled=0,eta=day(n))
                               for n in (30,29,0)])
        data['orders'][0]['eta'] = day(30)
        data['sales'].extend([dict(sku='002',day=day(n),qty=30) for n in (-31,0,1)])
        a,b = plan(data, TODAY)[:2]
        self.assertEqual((a['eta'],a['incoming'],a['shortage']), (day(30),24,85))
        self.assertEqual((b['eta'],b['incoming'],b['gap'],b['lost_days'],b['shortage'],b['balance']),
                         (TODAY,2,day(1),28,56,0))

    def test_fractional_rate_rounds_only_total_shortage(self):
        data = sample()
        data['sales'] = [dict(sku='002',day=day(-30),qty=1)]
        b = plan(data, TODAY)[1]
        self.assertEqual((b['rate'],b['lost_days'],b['shortage']), (1/30,30,1))
        data['stock'][1]['on_hand'] = 1
        b = plan(data, TODAY)[1]
        self.assertEqual((b['gap'],b['shortage'],b['balance']), (None,0,0))
        data['stock'][1]['on_hand'] = 0
        data['orders'].append(dict(id='P',sku='002',qty=1,cancelled=0,eta=day(1)))
        b = plan(data, TODAY)[1]
        self.assertEqual((b['lost_days'],b['shortage'],b['balance']), (1,1,1/30))
