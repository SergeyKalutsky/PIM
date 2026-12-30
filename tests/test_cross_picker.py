"""Подбор артикулов для кроссов из каталога, заказов и загруженного файла."""
from contextlib import closing
from html.parser import HTMLParser
from io import BytesIO
import json
import os
from pathlib import Path
import secrets
import sqlite3
import unittest

import admin
from cross_picker import file_matches, orders
from tests.test_postgres import post, sandbox


PILOT = Path(__file__).resolve().parents[1]/'data/pim.sqlite3'


class CrossPicker(unittest.TestCase):
    def test_exact_match_in_file_order(self):
        articles = {'a': {'code': 'AA-001'}, 'b': {'code': 'AA-001B'}}
        rows, report = file_matches(
            ['aa-001b', 'AA-001B', 'AA001', 'AA-001', 'AA-1', 'aa001'], articles)
        self.assertEqual(rows, [articles['b'], articles['a']])
        self.assertEqual(report, {'total': 6, 'duplicates': 2, 'missing': ['AA001', 'AA-1']})
        self.assertEqual(file_matches([], articles), ([], dict(total=0, duplicates=0, missing=[])))

    def test_orders_only_for_matching_identity(self):
        with closing(sqlite3.connect(PILOT.as_uri()+'?mode=ro', uri=True)) as db:
            ids = dict(db.execute("""SELECT a.code,i.public_id FROM article a
                JOIN article_identity i ON i.article_id=a.id
                WHERE a.brand='GS' AND a.code IN ('SHA2099','ASC0009')"""))
        spring, compressor = ids['SHA2099'], ids['ASC0009']
        data = orders(PILOT, {spring: {'code': 'SHA2099'}, compressor: {'code': 'другой'}})
        self.assertEqual(set(data), {'YOUKEY', 'Linyi Tianyi'})
        for entries in data.values():
            self.assertEqual(set(entries), {spring})
        self.assertEqual(len(data['YOUKEY'][spring]), 2)
        self.assertTrue(all('\n' not in code for code in data['YOUKEY'][spring]))
        self.assertEqual(orders(PILOT, {}), {})


class Selection(HTMLParser):
    def __init__(self, response):
        super().__init__()
        self.ids = []
        self.rev = self.next_url = None
        self.feed(response.get_data(as_text=True))

    def handle_starttag(self, tag, attrs):
        fields = dict(attrs)
        if tag == 'input' and fields.get('name') == 'pick_id':
            self.ids.append(fields['value'])
        if tag == 'input' and fields.get('name') == 'selection_rev':
            self.rev = fields['value']
        if tag == 'a' and fields.get('rel') == 'next':
            self.next_url = fields['href']


@unittest.skipUnless(os.environ.get('PIM_PG_TEST') == '1', 'Нужен тестовый запуск PostgreSQL')
class PickerWorkflow(unittest.TestCase):
    def setUp(self):
        context = sandbox(create_owner=False)
        app, pwd, self.db = context.__enter__()
        self.addCleanup(context.__exit__, None, None, None)
        self.login = 'picker_'+secrets.token_hex(7)
        self.db.execute("INSERT INTO accounts.users(login,name,password) VALUES(%s,%s,%s)",
                        (self.login, 'Тест выбора', admin.PASSWORD.hash(pwd)))
        self.rights = {'catalog.read', 'category.air_spring', 'cross.read', 'cross.propose'}
        self.permissions(self.rights)
        self.client = app.test_client()
        self.client.get('/login')
        self.assertEqual(post(self.client, '/login', login=self.login, password=pwd).status_code, 302)
        self.articles = {r['code']: r for r in self.db.execute("""
            SELECT code,public_id,rev FROM catalog.article WHERE brand='GS'
            AND code IN ('SHA2099','SHA2072','SHA2006','ASC0009')""")}
        self.ids = {code: r['public_id'] for code, r in self.articles.items()}

    def permissions(self, rights):
        self.db.execute('UPDATE accounts.users SET reset=0,overrides=%s WHERE login=%s',
                        (json.dumps(dict.fromkeys(rights, 'allow')), self.login))

    def test_permissions_and_filters(self):
        for right in self.rights:
            with self.subTest(missing=right):
                self.permissions(self.rights-{right})
                self.assertEqual(self.client.get('/crosses').status_code, 403)
        self.permissions(self.rights)
        group = '/crosses?group=air_spring'
        supplier = '/crosses?supplier=YOUKEY'
        self.assertEqual(self.client.get('/crosses?group=compressor').status_code, 403)
        self.assertEqual(self.client.get(group+'&pick=file').status_code, 400)
        self.assertEqual(self.client.get(supplier).status_code, 403)
        response = self.client.get(group)
        self.assertEqual(response.status_code, 200)
        self.assertNotIn(b'YOUKEY', response.data)
        self.assertIn(self.ids['SHA2006'], Selection(response).ids)
        self.permissions(self.rights | {'procurement.suppliers', 'category.compressor'})
        by_supplier = Selection(self.client.get(supplier)).ids
        self.assertIn(self.ids['ASC0009'], by_supplier)
        self.assertIn(self.ids['SHA2072'], by_supplier)
        by_group = Selection(self.client.get(group)).ids
        combined = Selection(self.client.get(group+'&supplier=YOUKEY')).ids
        self.assertIn(self.ids['SHA2072'], combined)
        self.assertNotIn(self.ids['SHA2006'], combined)
        self.assertNotIn(self.ids['ASC0009'], combined)
        self.assertEqual(set(combined), set(by_supplier) & set(by_group))
        self.assertEqual(self.client.get('/crosses?supplier=unknown').status_code, 400)

    def test_file_selection_and_cross(self):
        selection = '/crosses/selection'
        upload = '/crosses/file'
        for path in (selection, upload, '/crosses'):
            self.assertEqual(self.client.post(path).status_code, 403)
        payload = b'code\nSHA2099\nSHA2072\nSHA2099\nASC0009\n'
        response = post(self.client, upload, file=(BytesIO(payload), 'articles.csv'))
        self.assertEqual(response.status_code, 200)
        parsed = Selection(response)
        expected = [self.ids['SHA2099'], self.ids['SHA2072']]
        self.assertEqual(parsed.ids, expected)
        self.assertNotIn(self.ids['ASC0009'].encode(), response.data)
        self.assertEqual(parsed.rev, '')
        start = dict(mode='start', pick_id=expected, selection_rev=parsed.rev)
        result = post(self.client, selection, **start)
        self.assertEqual(result.status_code, 302)
        self.assertIn('code=SHA2099', result.location)
        self.assertEqual(post(self.client, selection, **start).status_code, 409)
        page = self.client.get(result.location)
        self.assertIn('1 из 2', page.get_data(as_text=True))
        next_url = Selection(page).next_url
        self.assertIn('code=SHA2072', next_url)
        self.assertIn('2 из 2', self.client.get(next_url).get_data(as_text=True))
        current = Selection(self.client.get('/crosses?pick=current'))
        self.assertTrue(current.rev)
        self.assertEqual(current.ids, expected)
        forbidden = self.ids['ASC0009']
        self.assertEqual(post(self.client, selection, mode='append', selection_rev=current.rev,
                              pick_id=forbidden).status_code, 409)
        new = dict(brand='Example', number='PICK-'+secrets.token_hex(4), source='Тест выбора')
        self.assertEqual(post(self.client, '/crosses', article=forbidden,
                              rev=self.articles['ASC0009']['rev'], **new).status_code, 404)
        saved = post(self.client, '/crosses', article=expected[0],
                     rev=self.articles['SHA2099']['rev'], **new)
        self.assertEqual(saved.status_code, 302)
        after = self.client.get(saved.location)
        self.assertIn('1 из 2', after.get_data(as_text=True))
        self.assertEqual(Selection(after).next_url, next_url)
        self.assertEqual(Selection(self.client.get('/crosses?pick=current')).ids, expected)
        rows = self.db.execute("SELECT public_id,status FROM catalog.article_number WHERE value=%s",
                               (new['number'],)).fetchall()
        self.assertEqual(rows, [dict(public_id=expected[0], status='candidate')])
