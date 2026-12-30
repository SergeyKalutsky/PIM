"""Контракт XLSX и полномочия. Для обычного запуска база не требуется."""
from contextlib import nullcontext
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path
import json
import os
import secrets
import sqlite3
import unittest

from flask import Flask, abort, g, render_template
from openpyxl import load_workbook

import catalog_export as export


class SampleCursor:
    def __init__(self):
        self.enabled = {'catalog.read','catalog.export','category.strut','cross.read',
                        'vehicle.read','article.description'}
        self.query = None
        self.raw = self

    def cursor(self,name):
        return nullcontext(self)

    def execute(self,query,params=None):
        if params is None:
            return [{'code':k} for k in self.enabled]
        self.query,self.params = query,params

    def __iter__(self):
        editable = self.params['editable']
        data = ['GS','Стойки','=1+2']
        yield dict(code='0001',section='editable' if editable else 'article',
                   cells=data+([7,'000009'] if editable else []),comment='Не для выгрузки')
        yield dict(code='0001',section='spec',cells=['Вес','mass','kg','4.25','Подтверждено'])
        if 'FROM selected a JOIN catalog.article_number' in self.query:
            yield dict(code='0001',section='number',cells=['oe','TEST','+00012','fits_assembly'])
        if 'reference.vehicle ' in self.query:
            yield dict(code='0001',section='vehicle',
                       cells=['ABCP','001','TEST','T','1.2','B',125,None,None,'=Тест'])


class Export(unittest.TestCase):
    def test_only_public_number_changes(self):
        db = sqlite3.connect(':memory:')
        self.addCleanup(db.close)
        db.executescript("""
            ATTACH ':memory:' AS audit;
            ATTACH ':memory:' AS staging;
            CREATE TABLE audit.change_log(id,entity,record_key,stamp,old_values,new_values);
            CREATE TABLE staging.article_number_history(event_id,old_decision,new_decision);
        """)
        for i,(before,after,changed) in enumerate((
                (None,'candidate',True),('candidate','rejected',False),
                ('needs_review','candidate',True),('confirmed','confirmed',False),
                ('candidate','confirmed',False),('confirmed','rejected',False),
                ('confirmed','needs_review',True),('confirmed','confirmed',True),
                (None,'confirmed',True))):
            db.execute("INSERT INTO audit.change_log VALUES(?,'article_number','GS',?,?,?)",
                       (i,i,json.dumps(dict(value='01',rev=1)),json.dumps(dict(value='02' if changed else '01',rev=2))))
            db.execute('INSERT INTO staging.article_number_history VALUES(?,?,?)',
                       (i,json.dumps(dict(status=before)) if before else None,json.dumps(dict(status=after))))
        self.assertEqual(sorted(db.execute(export.NUMBER_CHANGES)),[('GS',i) for i in range(4,9)])

    def setUp(self):
        app = self.app = Flask(__name__,template_folder=str(
            Path(__file__).resolve().parents[1]/'app/templates'))
        self.db = SampleCursor()
        self.grants = set(self.db.enabled)
        self.categories = {'strut':'Стойки','compressor':'Компрессоры'}
        app.testing = True

        @app.before_request
        def setup():
            g.db = self.db
            g.allowed = self.grants
            g.categories = ['strut']

        def require(code):
            if code not in g.allowed:
                abort(403)

        export.register(app,require,self.categories)
        self.client = app.test_client()

    def book(self,**params):
        with self.client.get('/data/export.xlsx',query_string=params) as response:
            self.assertEqual(response.status_code,200)
            self.assertEqual(response.mimetype,export.CONTENT_TYPE)
            self.assertIn('attachment',response.headers['Content-Disposition'])
            return load_workbook(BytesIO(response.data))

    def test_allowed_fields(self):
        book = self.book(category='strut',since='2026-04-03T11:10:09')
        self.assertEqual(self.db.params['since'],datetime(2026,4,3,11,10,9,tzinfo=timezone.utc))
        self.assertEqual(self.db.params['categories'],['strut'])
        self.assertIn("n.status='confirmed'",self.db.query)
        self.assertIn("o.status='confirmed'",self.db.query)
        self.assertEqual(book.sheetnames,['Артикулы','Характеристики','Номера','Применяемость'])
        self.assertEqual(list(book.active.values),[
            ('Артикул GS','Бренд','Группа','Название','Версия','Ключ GS'),
            ('0001','GS','Стойки','=1+2',7,'000009')])
        self.assertEqual(book['Номера']['D2'].value,'+00012')
        self.assertEqual(book['Характеристики']['C2'].value,'4,25 кг')
        self.assertEqual(book['Применяемость']['C2'].value,'001')
        for sheet in book:
            for row in sheet:
                for cell in row:
                    self.assertNotEqual(cell.data_type,'f')
                    self.assertNotEqual(cell.value,'Не для выгрузки')

    def test_optional_permissions_and_empty_filters(self):
        self.db.enabled.difference_update({'cross.read','article.description'})
        self.grants.remove('vehicle.read')
        book = self.book(since='',category='')
        self.assertIsNone(self.db.params['since'])
        self.assertNotIn('FROM selected a JOIN catalog.article_number',self.db.query)
        self.assertNotIn('reference.vehicle ',self.db.query)
        self.assertFalse(self.db.params['numbers'])
        self.assertEqual(book.sheetnames,['Артикулы','Характеристики'])
        self.assertEqual(book.active.max_column,4)

    def test_invalid_and_forbidden(self):
        for args in ('since=2026-04-31T12:15','since=2026-01-01','since=2026-01-01T22:00Z',
                     'category=strut&category=strut','since=&since=','extra=1'):
            self.assertEqual(self.client.get('/data/export.xlsx?'+args).status_code,400)
        self.assertEqual(self.client.get('/data/export.xlsx?category=compressor').status_code,403)
        for code in ('catalog.read','catalog.export','category.strut'):
            for source in (self.grants,self.db.enabled):
                source.remove(code)
                self.assertEqual(self.client.get('/data/export.xlsx').status_code,403)
                source.add(code)
        self.assertIsNone(self.db.query)

    def test_form(self):
        with self.app.test_request_context('/'):
            def form():
                return render_template('catalog_export.html',allowed=self.grants,
                                       export_categories={'strut':'Стойки'})
            self.assertIn('UTC',form())
            self.assertIn('/data/export.xlsx',form())
            self.grants.remove('catalog.export')
            self.assertFalse(form().strip())


@unittest.skipUnless(os.environ.get('PIM_PG_TEST')=='1','Нужен изолированный PostgreSQL')
class DatabaseExport(unittest.TestCase):
    def test_changed_since_and_scope(self):
        import admin
        from tests.test_postgres import sandbox, post
        with sandbox(create_owner=False) as (app,pwd,db):
            login = 'export_'+secrets.token_hex(7)
            grants = dict.fromkeys(('catalog.read','category.strut','catalog.export',
                                    'vehicle.read','cross.read','article.description'),'allow')
            db.execute("""INSERT INTO accounts.users(login,name,password)
                          VALUES(%s,%s,%s)""",(login,'Выгрузка',admin.PASSWORD.hash(pwd)))
            db.execute("UPDATE accounts.users SET overrides=%s WHERE login=%s",(json.dumps(grants),login))
            client = app.test_client()
            client.get('/login')
            self.assertEqual(post(client,'/login',login=login,password=pwd).status_code,302)
            db.execute('UPDATE accounts.users SET reset=0 WHERE login=%s',(login,))
            uid = db.execute("""SELECT public_id FROM catalog.article WHERE category_code='strut'
                                AND lifecycle='draft' AND brand='GS' ORDER BY code LIMIT 1""").fetchone()['public_id']
            db.execute("SELECT set_config('pim.actor',%s,true)",(login,))
            db.execute("UPDATE catalog.article SET name='=1+2',rev=rev+1 WHERE public_id=%s",(uid,))
            since = db.execute("""SELECT max(stamp) AT TIME ZONE 'UTC' AS stamp FROM audit.entries
                                  WHERE record_key->>'key'=%s""",(uid,)).fetchone()['stamp']
            def count():
                return db.execute('SELECT count(*) AS n FROM audit.entries').fetchone()['n']
            before = count()
            permitted = {r['public_id'] for r in db.execute("""SELECT public_id FROM catalog.article
                WHERE brand='GS' AND category_code='strut' AND lifecycle<>'archived'""")}
            for time,expected in ((since.isoformat(timespec='seconds'),True),('9999-12-31T23:59',False)):
                with client.get('/data/export.xlsx',query_string={'since':time}) as response:
                    self.assertEqual(response.status_code,200)
                    book = load_workbook(BytesIO(response.data))
                    rows = list(book.active.values)[1:]
                    self.assertEqual(any(r[5]==uid and r[3]=='=1+2' for r in rows),expected)
                    self.assertTrue(all(r[5] in permitted for r in rows))
                    if not expected:
                        self.assertFalse(rows)
            self.assertEqual(before,count())
            # На Windows несколько последовательных записей могут иметь одну метку времени.
            db.execute('SELECT pg_sleep(0.02)')
            number = db.execute("""INSERT INTO catalog.article_number(public_id,kind,value,search_key)
                                   VALUES(%s,'oe','TEST01','TEST01') RETURNING id""",(uid,)).fetchone()['id']
            for status,expected in ((None,False),('rejected',False),('confirmed',True),
                                    ('confirmed',False),('rejected',True)):
                if status:
                    db.execute('SELECT pg_sleep(0.02)')
                    db.execute('UPDATE catalog.article_number SET status=%s,rev=rev+1 WHERE id=%s',
                               (status,number))
                stamp = db.execute("""SELECT max(stamp) AS stamp FROM audit.entries
                                      WHERE record_key->>'key'=%s AND entity='article_number'""",(uid,)).fetchone()['stamp']
                db.execute('UPDATE catalog.article SET rev=rev+1 WHERE public_id=%s',(uid,))
                for numbers in (True,False):
                    rows = db.execute(export.BASE,dict(categories=['strut'],since=stamp,
                                                       editable=True,numbers=numbers))
                    self.assertEqual(any(r['section']=='editable' and r['cells'][-1]==uid for r in rows),
                                     expected and numbers,(status,numbers))
