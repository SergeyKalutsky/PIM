"""Возврат выгрузки без обращения к рабочим данным."""
from io import BytesIO
import json
import os
import re
import secrets
import unittest
from unittest.mock import patch
from zipfile import ZipFile, ZIP_DEFLATED

from openpyxl import Workbook

import catalog_export
import catalog_upload as upload


def article(i=1,name='Новое название'):
    return [f'SHA{i}', 'GS', 'Баллоны', name, 1, f'{i:032x}']


def workbook(*rows):
    book = Workbook()
    sheet = book.active
    sheet.title = catalog_export.ARTICLE_SHEET
    sheet.append(catalog_export.EDIT_HEADERS)
    for row in rows:
        sheet.append(row)
    out = BytesIO()
    book.save(out)
    return out.getvalue()


def replace(data,name,content):
    out = BytesIO()
    with ZipFile(BytesIO(data)) as source, ZipFile(out,'w',ZIP_DEFLATED) as dest:
        for path in source.namelist():
            dest.writestr(path,content if path==name else source.read(path))
    return out.getvalue()


class Upload(unittest.TestCase):
    def test_export_roundtrip(self):
        out = BytesIO()
        rows = [dict(code=code,section='editable',cells=cells)
                for code,*cells in (article(1),article(2,None))]
        catalog_export._workbook(rows,['editable','spec','number','vehicle'],out)
        self.assertEqual(upload.parse(out.getvalue()),[
            [2,article()[5],'SHA1','Баллоны',1,'Новое название'],
            [3,article(2)[5],'SHA2','Баллоны',1,'']])

    def test_bounds_and_invalid_cells(self):
        rows = [article(i) for i in range(501)]
        self.assertEqual(len(upload.parse(workbook(*rows[:500]))),500)
        with self.assertRaises(upload.Invalid):
            upload.parse(workbook(*rows))
        for index,value in [(0,' '),(1,'Аналог'),(3,'   '),(3,'=1+1'),(3,'Н'*241),
                            (3,'Две\nстроки'),(4,0),(4,True),(5,'')]:
            with self.subTest(index=index,value=value):
                row = article()
                row[index] = value
                with self.assertRaises(upload.Invalid):
                    upload.parse(workbook(row))
        for data in (b'bad',b'x'*(upload.MAX_BYTES+1),workbook(),workbook(article(),article())):
            with self.assertRaises(upload.Invalid):
                upload.parse(data)

    def test_untrusted_xml_and_zip(self):
        data = workbook(article())
        for content in [b'<!DOCTYPE test><test/>',b'<a>'*50+b'</a>'*50,
                        b' '*(upload.MAX_UNPACKED+1),b'<a TargetMode="External"/>']:
            with self.assertRaises(upload.Invalid):
                upload.parse(replace(data,'xl/workbook.xml',content))
        with self.assertRaises(upload.Invalid):
            upload.parse(replace(data,'xl/worksheets/sheet1.xml',b'<row><f>1</f></row>'))

    def test_draft_identity_and_version(self):
        from flask import Flask, g
        from unittest.mock import Mock
        record = dict(public_id=article()[5],code='SHA1',category='Баллоны',
                      category_code='air_spring',name='Исходное',rev=1,lifecycle='draft')
        rows = upload.parse(workbook(article()))
        with Flask(__name__).app_context():
            g.db = Mock()
            g.db.execute.return_value = [record]
            changes = upload._check(rows,['air_spring'],True)
            self.assertIn('FOR UPDATE',g.db.execute.call_args.args[0])
            self.assertEqual(changes[0]['before'],'Исходное')
            self.assertEqual(changes[0]['after'],'Новое название')
            other = record | dict(public_id=article(2)[5],code='SHA2',name='Стойка\u00a0GS',lifecycle='published')
            g.db.execute.return_value = [record,other]
            mixed = upload.parse(workbook(article(),article(2,'Стойка\u00a0GS')))
            self.assertEqual(upload._check(mixed,['air_spring'],True),changes)
            mixed[1][-1] = 'Переименовать'
            with self.assertRaisesRegex(upload.Invalid,'в черновике'):
                upload._check(mixed,['air_spring'],True)
            with self.assertRaises(upload.Invalid):
                upload._check(upload.parse(workbook(article(name=None))),['air_spring'],False)
            for change in (dict(rev=2),dict(code='SHA2'),dict(category='Стойки'),dict(public_id='2')):
                g.db.execute.return_value = [record | change]
                with self.assertRaises(upload.Invalid):
                    upload._check(rows,['air_spring'],False)


@unittest.skipUnless(os.environ.get('PIM_PG_TEST')=='1','Нужен изолированный PostgreSQL')
class ImportDatabase(unittest.TestCase):
    def test_confirm_conflict_and_log(self):
        import admin
        from tests.test_postgres import sandbox, post
        with sandbox(create_owner=False) as (app,pwd,db):
            login = 'upload_'+secrets.token_hex(7)
            rights = dict.fromkeys(('catalog.read','category.air_spring'),'allow')
            db.execute("INSERT INTO accounts.users(login,name,password) VALUES(%s,%s,%s)",
                       (login,'Тест импорта',admin.PASSWORD.hash(pwd)))
            db.execute('UPDATE accounts.users SET reset=0,overrides=%s WHERE login=%s',(json.dumps(rights),login))
            client = app.test_client()
            client.get('/login')
            self.assertEqual(post(client,'/login',login=login,password=pwd).status_code,302)
            client.get('/catalog')
            path = '/data/upload'
            def preview():
                return post(client,path,action='preview',file=(BytesIO(data),'GS.xlsx'))
            def apply(token):
                return post(client,path,action='apply',preview=token)
            def current():
                return db.execute("""SELECT code,brand,category,name,rev,public_id FROM catalog.article
                    WHERE category_code='air_spring' AND lifecycle='draft' AND brand='GS' ORDER BY code LIMIT 2""").fetchall()
            before = current()
            rows = [list(r.values()) for r in before]
            for row in rows:
                row[3]='Проверка <GS> '+row[0]
            data = workbook(*rows)
            self.assertEqual(preview().status_code,403)
            rights['article.description']='allow'
            db.execute('UPDATE accounts.users SET overrides=%s WHERE login=%s',(json.dumps(rights),login))
            html = preview().get_data(as_text=True)
            self.assertIn('&lt;GS&gt;',html)
            self.assertEqual(before,current())
            token = re.search(r'name="preview" value="([^"]+)"',html)[1]
            self.assertEqual(client.post(path,data=dict(action='apply',preview=token)).status_code,403)
            self.assertEqual(apply('bad'+token).status_code,400)
            signer = upload.URLSafeTimedSerializer(app.secret_key,salt='gs-catalog-upload-v1')
            original_payload = signer.loads(token)
            with patch('itsdangerous.timed.TimestampSigner.get_timestamp',return_value=1):
                expired = signer.dumps(original_payload)
            self.assertEqual(apply(expired).status_code,400)
            db.execute('UPDATE accounts.users SET overrides=%s WHERE login=%s',
                       (json.dumps(rights | {'category.air_spring':'deny'}),login))
            self.assertEqual(apply(token).status_code,403)
            db.execute('UPDATE accounts.users SET overrides=%s WHERE login=%s',(json.dumps(rights),login))
            with db.transaction(force_rollback=True):
                db.execute('UPDATE catalog.article SET rev=rev+1 WHERE public_id=%s',(rows[1][5],))
                self.assertEqual(apply(token).status_code,409)
                self.assertEqual(current()[0],before[0])
            # Имитируем отказ записи после первого UPDATE, проверяем откат запроса.
            import pg_store
            original = pg_store.Store.execute
            def fail_second(store,sql,params=()):
                if sql.startswith('UPDATE catalog.article SET name=') and params[1]==rows[1][5]:
                    return type('Conflict',(),dict(rowcount=0))()
                return original(store,sql,params)
            with patch.object(pg_store.Store,'execute',fail_second):
                self.assertEqual(apply(token).status_code,409)
            self.assertEqual(current(),before)
            self.assertEqual(apply(token).status_code,302)
            self.assertEqual(apply(token).status_code,409)
            self.assertEqual([r['name'] for r in current()],[r[3] for r in rows])
            events = db.execute("""SELECT batch FROM audit.entries
                WHERE entity='article' AND actor=%s AND action='UPDATE'""",(login,)).fetchall()
            self.assertEqual(len(events),2)
            self.assertEqual(events[0]['batch'],events[1]['batch'])
