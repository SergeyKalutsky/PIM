"""Учебный обмен закупок. Все ответы формируются в памяти."""
from datetime import date, timedelta
import unittest
from unittest.mock import patch

import procurement_odata as source


def records(get, kind):
    return get(source.RESOURCES[kind][0])['value']


class ProcurementOData(unittest.TestCase):
    def test_scenarios_and_complete_daily_sales(self):
        today = date(2026,12,30)
        self.assertEqual(source.AS_OF,today)
        for scenario,days,stock,received in [('base',6,42,36),('delay',18,42,36),('received',6,66,60)]:
            data = source.snapshot(scenario)
            self.assertEqual(set(data),{'items','stock','sales','orders','receipts'})
            self.assertEqual([x['code'] for x in data['items']],[f'DEMO-{i:03d}' for i in range(1,5)])
            self.assertEqual([(x['on_hand'],x['reserved']) for x in data['stock']],
                             [(stock,7),(0,0),(45,5),(9,0)])
            for item,qty in zip(data['items'],(4,2,1,0)):
                sales = {r['day']:r['qty'] for r in data['sales'] if r['sku']==item['sku']}
                self.assertEqual(sales,{today-timedelta(days=i):qty for i in range(1,31)})
            first,second = data['orders']
            self.assertEqual(first,dict(id='O1',sku=data['items'][0]['sku'],qty=60,cancelled=0,
                                        eta=today+timedelta(days=days)))
            self.assertEqual((second['sku'],second['qty'],second['cancelled']),(data['items'][2]['sku'],12,12))
            self.assertEqual(sum(r['qty'] for r in data['receipts'] if r['order_id']=='O1'),received)
            self.assertEqual(data['receipts'][-1]['day']==today,scenario=='received')
        with self.assertRaises(ValueError):
            source.snapshot('другой')

    def test_pages_and_allowed_fields(self):
        get = source.demo_get()
        records(get,'items')[0]['СлужебноеПоле'] = 'служебный текст'
        calls = []

        def read(url):
            calls.append(url)
            return get(url)

        self.assertEqual(source.snapshot(get=read),source.snapshot())
        self.assertEqual(len([url for url in calls if url.startswith(source.RESOURCES['sales'][0])]),3)

    def test_invalid_page_stops_before_next_request(self):
        start = source.RESOURCES['items'][0]
        for link in ('https://example.invalid/items','//example.invalid','/items','../items',
                     source.RESOURCES['stock'][0]+'?$skip=4',start+'?x=1#fragment',None):
            calls = []
            def read(url):
                calls.append(url)
                return {'value':[], '@odata.nextLink':link}
            with self.subTest(link=link), self.assertRaises(ValueError):
                source.snapshot(get=read)
            self.assertEqual(calls,[start])
        for page in (None, {}, {'value':{}}, {'value':[1]}, {'value':[], 'odata.nextLink':start+'?p=1'}):
            with self.subTest(page=page), self.assertRaises(ValueError):
                source.snapshot(get=lambda url:page)
        with patch.object(source,'MAX_PAGES',2),self.assertRaisesRegex(ValueError,'страниц'):
            source.snapshot()
        with patch.object(source,'MAX_ROWS',80),self.assertRaisesRegex(ValueError,'строк'):
            source.snapshot()

    def test_required_fields_unique_keys_and_complete_snapshot(self):
        for kind,(_,fields) in source.RESOURCES.items():
            get = source.demo_get()
            rows = records(get,kind)
            rows.append(rows[0].copy())
            with self.subTest(kind=kind), self.assertRaisesRegex(ValueError,'Повтор'):
                source.snapshot(get=get)
            rows.pop()
            for field in fields.values():
                value = rows[0].pop(field)
                with self.subTest(kind=kind,field=field), self.assertRaises(ValueError):
                    source.snapshot(get=get)
                rows[0][field] = value
        for kind in ('stock','sales'):
            get = source.demo_get()
            records(get,kind).pop()
            with self.assertRaises(ValueError):
                source.snapshot(get=get)

    def test_invalid_values_and_links(self):
        for kind,field,value in (
            ('items','name',' '), ('items','sku',23), ('stock','reserved',43), ('stock','on_hand',-1),
            ('stock','sku','missing'), ('sales','qty',True), ('sales','qty',1.5), ('sales','qty','2'),
            ('sales','day','2026-12-30'), ('sales','day','2026-11-29'), ('sales','sku','missing'),
            ('orders','sku','missing'), ('orders','eta','2026-02-29'), ('orders','eta','2026-12-29'),
            ('orders','cancelled',61), ('orders','cancelled',25), ('receipts','day','2026-12-31'),
            ('receipts','order_id','missing'), ('receipts','order_id','O2'), ('receipts','qty',0),
        ):
            get = source.demo_get()
            records(get,kind)[0][source.RESOURCES[kind][1][field]] = value
            with self.subTest(kind=kind,field=field,value=value), self.assertRaises(ValueError):
                source.snapshot(get=get)

    def test_closed_order_and_total_receipts(self):
        get = source.demo_get('received')
        records(get,'orders')[0][source.RESOURCES['orders'][1]['eta']] = '2026-12-29'
        self.assertEqual(source.snapshot(get=get)['orders'][0]['eta'],date(2026,12,29))
        records(get,'receipts')[1][source.RESOURCES['receipts'][1]['qty']] = 25
        with self.assertRaisesRegex(ValueError,'приёмка'):
            source.snapshot(get=get)
