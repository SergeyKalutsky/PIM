"""Экран закупок доступен только на сервере разработки и только по правам."""
from contextlib import closing
import secrets
import unittest
from unittest.mock import patch

import admin
import procurement_odata


class ProcurementDemo(unittest.TestCase):
    url='/procurement/demo'

    def setUp(self):
        path=admin.ROOT/('test-access-'+secrets.token_hex(12)+'.sqlite3')
        self.path=path
        password=secrets.token_urlsafe(24)
        admin.initialize(path,'tester',password)
        self.addCleanup(path.unlink)
        app=admin.create_app(path,dev=True)
        app.testing=True
        self.client=app.test_client()
        self.assertEqual(self.client.get(self.url).location,'/login')
        self.client.get('/login')
        with self.client.session_transaction() as state:
            csrf=state['csrf']
        response=self.client.post('/login',data=dict(login='tester',password=password,csrf=csrf))
        self.assertEqual(response.status_code,302)

    def test_requires_development_and_permissions(self):
        self.assertEqual(admin.create_app(self.path).test_client().get(self.url).status_code,404)
        self.assertEqual(self.client.get(self.url+'?scenario=x').status_code,400)
        with patch.object(admin,'effective',return_value={'catalog.read','category.strut'}):
            self.assertEqual(self.client.get(self.url,headers={'HX-Request':'true'}).status_code,403)
        with patch.object(admin,'effective',return_value={'catalog.read','procurement.suppliers'}):
            self.assertEqual(self.client.get(self.url).status_code,403)

    def test_scenarios_are_read_only(self):
        def count():
            with closing(admin.connect(self.path)) as db:
                return db.execute('SELECT count(*) FROM audit').fetchone()[0]
        before=count()
        full=self.client.get(self.url).get_data(as_text=True)
        self.assertIn('Закупки · Демо',full)
        self.assertIn('13.01.2027',full)
        self.assertIn('Риск дефицита · 2 из 4',full)
        for scenario,expected in [('delay','До поставки не хватит 37 шт.'),
                                  ('received','Принято 60 · Ожидается 0'),
                                  ('base','Принято 36 · Ожидается 24')]:
            part=self.client.get(self.url+'?scenario='+scenario,headers={'HX-Request':'true'})
            self.assertIn('X-PIM-Scope',part.headers)
            self.assertNotIn(b'<body',part.data)
            self.assertIn(expected,part.get_data(as_text=True))
        self.assertEqual(count(),before)

    def test_incomplete_snapshot_stops_calculation(self):
        with patch.object(procurement_odata,'snapshot',side_effect=ValueError('Ошибка источника')):
            response=self.client.get(self.url)
        self.assertEqual(response.status_code,502)
        self.assertIn('Расчёт остановлен',response.get_data(as_text=True))
        self.assertNotIn(b'DEMO-001',response.data)
