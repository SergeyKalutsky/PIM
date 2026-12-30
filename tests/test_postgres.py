"""Сквозные проверки PostgreSQL. Все записи откатываются."""
import json
import os
import secrets
import sqlite3
import unittest
from contextlib import contextmanager
from unittest.mock import patch
import admin


@contextmanager
def sandbox(create_owner=True):
    import pg_store
    with pg_store.connection() as raw:
        with raw.transaction(force_rollback=True):
            raw.execute('SELECT pg_advisory_xact_lock(706702)')
            pwd=secrets.token_urlsafe()
            if create_owner:
                if raw.execute('SELECT 1 FROM accounts.users LIMIT 1').fetchone():
                    raise unittest.SkipTest('Для проверки нужна установка без сотрудников')
                raw.execute("SELECT accounts.first_owner('tester',%s)",(admin.PASSWORD.hash(pwd),))

            class Request(pg_store.Store):
                def __init__(self):
                    self.raw=raw
                    self.raw.execute('SAVEPOINT web_request')
                    self.done=False
                def commit(self):
                    self.done=True
                def close(self):
                    if not self.done:
                        raw.execute('ROLLBACK TO web_request')
                    raw.execute('RELEASE web_request')

            app=admin.create_app(store_factory=Request)
            app.testing=True
            yield app,pwd,raw


def post(client,url,**data):
    with client.session_transaction() as state:
        csrf=state['csrf']
    return client.post(url,data=dict(data,csrf=csrf))


@unittest.skipUnless(os.environ.get('PIM_PG_TEST')=='1','Нужен тестовый запуск PostgreSQL')
class Postgres(unittest.TestCase):
    def test_staff_visibility(self):
        with sandbox(create_owner=False) as (app,pwd,db):
            login='test_'+secrets.token_hex(10)
            db.execute("INSERT INTO accounts.users(login,name,password) VALUES(%s,%s,%s)",
                       (login,'Тест меню',admin.PASSWORD.hash(pwd)))
            grants={'catalog.read':'allow','category.strut':'allow','history.read':'allow'}
            db.execute('UPDATE accounts.users SET reset=0,overrides=%s WHERE login=%s',
                       (json.dumps(grants),login))
            c=app.test_client()
            c.get('/login')
            self.assertEqual(post(c,'/login',login=login,password=pwd).status_code,302)
            key=db.execute("SELECT public_id FROM catalog.article WHERE category_code='strut' AND brand='GS' LIMIT 1").fetchone()['public_id']
            for path in ('/catalog','/catalog/'+key):
                result=c.get(path)
                self.assertEqual(result.status_code,200)
                self.assertNotIn('Администрирование',result.get_data(as_text=True))
                self.assertNotIn(b'href="/history',result.data)
                self.assertNotIn(b'catalog.json',result.data)
                self.assertNotIn(b'name="car"',result.data)
            self.assertNotIn(b'<table',c.get('/catalog').data)
            self.assertEqual(c.get('/catalog?car=Escalade').status_code,403)
            self.assertNotIn(b'SHS2040',c.get('/catalog?q=KRAUF-WAA1324AA').data)
            self.assertEqual(c.get('/catalog/'+key+'?tab=oe').status_code,403)
            self.assertEqual(c.get('/catalog/'+key+'?tab=vehicles').status_code,403)
            choices='/catalog/vehicle-options?make=CADILLAC&model=ESCALADE'
            self.assertEqual(c.get(choices).status_code,403)
            grants['vehicle.read']='allow'
            grants['cross.read']='allow'
            db.execute('UPDATE accounts.users SET overrides=%s WHERE login=%s',(json.dumps(grants),login))
            self.assertNotIn(b'SHS2040',c.get('/catalog?q=KRAUF-WAA1324AA').data)
            self.assertNotIn(b'SHA2072',c.get('/catalog?q=A2133202300').data)
            self.assertNotIn(b'SHS2003',c.get('/catalog?q=WAA2103').data)
            self.assertEqual(c.get('/catalog/'+key+'?tab=identifier').status_code,403)
            grants['procurement.suppliers']='allow'
            db.execute('UPDATE accounts.users SET overrides=%s WHERE login=%s',(json.dumps(grants),login))
            self.assertNotIn(b'SHS2003',c.get('/catalog?q=WAA2103').data)
            grants['cross.propose']='allow'
            db.execute('UPDATE accounts.users SET overrides=%s WHERE login=%s',(json.dumps(grants),login))
            self.assertIn(b'SHS2040',c.get('/catalog?q=KRAUF-WAA1324AA').data)
            self.assertIn(b'SHS2003',c.get('/catalog?q=WAA2103').data)
            result=c.get('/catalog?car=Escalade&year=2001&engine=lo5')
            self.assertIn(b'SHS2054',result.data)
            self.assertNotIn(b'ASC0001',result.data)
            self.assertEqual(c.get('/catalog.json?car=Escalade').status_code,403)
            options=c.get(choices).json
            car=next(v for v in options if v['engine_codes']=='LO5')
            selected=c.get('/catalog',query_string=dict(make='CADILLAC',model='ESCALADE',
                variant=car['variant'],vehicle=car['vehicle'],year='2001'))
            self.assertIn(b'SHS2054',selected.data)
            self.assertNotIn(b'ASC0001',selected.data)
            self.assertIn('Артикулы не найдены',c.get('/catalog?car=missing').get_data(as_text=True))
            with patch('vehicle_search.models',side_effect=sqlite3.OperationalError()):
                self.assertIn(b'SHS2054',c.get('/catalog?q=shs2054').data)
                self.assertEqual(c.get('/catalog?car=Escalade').status_code,503)
            with patch('vehicle_search.find',side_effect=sqlite3.OperationalError()):
                self.assertEqual(c.get('/catalog?car=Escalade').status_code,503)
            with patch('vehicle_search.versions',side_effect=sqlite3.OperationalError()):
                self.assertEqual(c.get(choices).status_code,503)
            with patch('pg_store.Store.execute',autospec=True,side_effect=self.disabled_vehicle_permission):
                self.assertEqual(c.get('/catalog?car=Escalade').status_code,403)
                self.assertEqual(c.get(choices).status_code,403)
                self.assertEqual(c.get('/catalog/'+key+'?tab=oe').status_code,403)
                self.assertEqual(c.get('/catalog/'+key+'?tab=identifier').status_code,403)
                self.assertNotIn(b'name="car"',c.get('/catalog').data)
            self.assertEqual(c.get('/history').status_code,403)
            grants['admin.access']='allow'
            db.execute('UPDATE accounts.users SET overrides=%s WHERE login=%s',(json.dumps(grants),login))
            card=c.get('/catalog/'+key).get_data(as_text=True)
            self.assertIn('Администрирование',card)
            self.assertIn('История карточки',card)
            self.assertNotIn('href="/roles"',card)
            self.assertEqual(c.get('/users').status_code,403)

    @staticmethod
    def disabled_vehicle_permission(store,sql,params=()):
        if 'FROM permissions WHERE enabled' in sql:
            return store.raw.execute("SELECT code FROM permissions WHERE FALSE")
        return store.raw.execute(sql.replace('?','%s'),params)

    def test_article_history_role(self):
        with sandbox() as (app,pwd,db):
            owner=app.test_client()
            owner.get('/login')
            self.assertEqual(post(owner,'/login',login='tester',password=pwd).status_code,302)
            self.assertIn(b'name="grant" value="article.history"',owner.get('/roles').data)
            role=post(owner,'/roles',title='История стоек',
                      grant=['catalog.read','category.strut','article.history'])
            self.assertEqual(role.status_code,302)
            temporary=secrets.token_urlsafe()
            employee=post(owner,'/new',name='Читатель',login='history_reader',temporary=temporary)
            self.assertEqual(employee.status_code,302)
            self.assertIn(b'<select name="article.history"',owner.get(employee.location).data)
            settings=dict.fromkeys(admin.RIGHTS,'inherit')
            role_id=role.location.rsplit('/',1)[1]
            self.assertEqual(post(owner,employee.location,rev=1,action='access',
                                  role=role_id,**settings).status_code,302)
            reader=app.test_client()
            reader.get('/login')
            self.assertEqual(post(reader,'/login',login='history_reader',password=temporary).location,'/password')
            reader.get('/password')
            password=secrets.token_urlsafe()
            self.assertEqual(post(reader,'/password',password=temporary,new=password,repeat=password).status_code,302)
            reader.get('/login')
            self.assertEqual(post(reader,'/login',login='history_reader',password=password).status_code,302)

            def card(category):
                row=db.execute("""SELECT public_id FROM catalog.article WHERE brand='GS'
                                  AND category_code=%s AND lifecycle='draft' ORDER BY code LIMIT 1""",
                               (category,)).fetchone()
                return '/catalog/'+row['public_id']

            url=card('strut')
            history=url+'?tab=history'
            self.assertIn(b'tab=history',reader.get(url).data)
            report=reader.get(history)
            self.assertEqual(report.status_code,200)
            self.assertIn('История карточки ·',report.get_data(as_text=True))
            self.assertNotIn('Администрирование',report.get_data(as_text=True))
            self.assertEqual(reader.get(card('compressor')+'?tab=history').status_code,404)
            for path in ('/history','/users'):
                self.assertEqual(reader.get(path).status_code,403)

            settings['article.history']='deny'
            self.assertEqual(post(owner,employee.location,rev=3,action='access',
                                  role=role_id,**settings).status_code,302)
            reader.get('/login')
            self.assertEqual(post(reader,'/login',login='history_reader',password=password).status_code,302)
            overview=reader.get(url)
            self.assertEqual(overview.status_code,200)
            self.assertNotIn(b'tab=history',overview.data)
            self.assertEqual(reader.get(history).status_code,403)

    def test_panel(self):
        with sandbox() as (app,pwd,db):
            c=app.test_client()
            c.get('/login')
            for i in range(7):
                self.assertEqual(post(c,'/login',login='baduser',password=pwd).status_code,401 if i<6 else 429)
            self.assertEqual(post(c,'/login',login='tester',password=pwd).status_code,302)
            self.assertEqual(c.get('/catalog').status_code,200)
            result=post(c,'/catalog/new',name='Новая деталь',code='TEST.Z1',category='strut',action='save')
            self.assertEqual(result.status_code,302)
            url=result.location
            self.assertIn('Новая деталь',c.get('/catalog?q=деталь').get_data(as_text=True))
            self.assertEqual(len(c.get('/catalog.json?q=test.z1').json),1)
            self.assertEqual(post(c,url,rev=1,action='save',name='Изменено',category='compressor').status_code,302)
            self.assertEqual(post(c,url,rev=1,action='archive').status_code,409)
            self.assertEqual(post(c,url,rev=2,action='archive').status_code,302)
            self.assertEqual(post(c,url,rev=3,action='restore').status_code,302)
            events=c.get('/history?actor=tester&entity=article&key=TEST.Z1').get_data(as_text=True)
            self.assertIn('Изменено',events)
            self.assertIn('Новая деталь',events)
            role=post(c,'/roles',title='Проверка',grant=['catalog.read','category.strut','article.description'])
            self.assertEqual(role.status_code,302)
            tmp=secrets.token_urlsafe()
            employee=post(c,'/new',name='Тест',login='test_user',temporary=tmp)
            self.assertEqual(employee.status_code,302)
            role_id=role.location.split('/')[-1]
            settings=dict.fromkeys(admin.RIGHTS,'inherit')
            self.assertEqual(post(c,employee.location,rev=1,action='access',role=role_id,**settings).status_code,302)
            other=app.test_client()
            other.get('/login')
            self.assertEqual(post(other,'/login',login='test_user',password=tmp).location,'/password')
            other.get('/password')
            self.assertEqual(post(other,'/password',password=tmp,new=pwd,repeat=pwd).status_code,302)
            other.get('/login')
            self.assertEqual(post(other,'/login',login='test_user',password=pwd).status_code,302)
            other.get('/catalog')
            self.assertEqual(other.get(url).status_code,404)
            self.assertEqual(other.get('/catalog.json').status_code,403)
            self.assertEqual(post(other,'/catalog/new',action='save').status_code,403)
            key=db.execute("SELECT public_id FROM catalog.article WHERE category_code='strut' LIMIT 1").fetchone()['public_id']
            self.assertEqual(post(other,'/catalog/'+key,action='save',rev=1,name='x',category='compressor').status_code,403)
            self.assertEqual(post(c,employee.location,action='toggle',rev=3).status_code,302)
            self.assertEqual(other.get('/catalog').location,'/login')
            self.assertFalse(db.execute("SELECT has_table_privilege('audit.change_log','UPDATE') AS writable").fetchone()['writable'])
            self.assertNotIn('$argon2',c.get('/history').get_data(as_text=True))


@unittest.skipUnless(os.environ.get('PIM_MIGRATION_TEST')=='1','Нужна проверка переноса во временных таблицах')
class Migration(unittest.TestCase):
    def test_comment_upgrade_preserves_data(self):
        import pg_setup
        from pg_store import connection
        with connection('postgres') as db,db.transaction(force_rollback=True):
            db.execute('SELECT pg_advisory_xact_lock(706702)')
            db.execute("SELECT set_config('pim.actor','Проверка комментария',true)")
            db.execute("UPDATE catalog.article SET card_comment='Заполнено' WHERE brand='GS' AND code='ASC0006'")
            def snapshot():
                return db.execute("""SELECT public_id,rev,card_comment,
                    (SELECT count(*) FROM audit.change_log) AS events FROM catalog.article ORDER BY public_id""").fetchall()
            before=snapshot()
            pg_setup.install_card_comment(db)
            self.assertEqual(snapshot(),before)

    def test_incomplete_card_schema(self):
        import pg_setup
        from pg_store import connection
        with connection('postgres') as db,db.transaction(force_rollback=True):
            db.execute('SELECT pg_advisory_xact_lock(706702)')
            with db.transaction(force_rollback=True):
                db.execute("""ALTER TABLE catalog.article RENAME CONSTRAINT card_comment_length
                              TO original_length""")
                db.execute("""ALTER TABLE catalog.article ADD CONSTRAINT card_comment_length
                              CHECK (char_length(card_comment)>0)""")
                with self.assertRaisesRegex(ValueError,'ограничение'):
                    pg_setup.install_card_comment(db)
            with db.transaction(force_rollback=True):
                db.execute("""CREATE OR REPLACE TRIGGER record_article AFTER INSERT ON catalog.article
                              FOR EACH ROW EXECUTE FUNCTION audit.catalog_write()""")
                with self.assertRaisesRegex(ValueError,'журнал'):
                    pg_setup.install_card_comment(db)
            pg_setup.install_card_comment(db)

    def test_vehicle_permission_upgrade(self):
        import pg_setup
        from pg_store import connection
        with connection('postgres') as db,db.transaction(force_rollback=True):
            db.execute('SELECT pg_advisory_xact_lock(706702)')
            db.execute("UPDATE accounts.permissions SET enabled=false WHERE code='vehicle.read'")
            db.execute("UPDATE accounts.permissions SET enabled=false WHERE code IN ('article.description','catalog.export')")
            with db.transaction(force_rollback=True):
                db.execute("INSERT INTO accounts.roles(title,grants) VALUES(%s,%s)",
                           ('test_'+secrets.token_hex(8),'["vehicle.read"]'))
                with self.assertRaisesRegex(ValueError,'vehicle.read'):
                    pg_setup.update_catalog_rights(db)
            try:
                pg_setup.update_catalog_rights(db)
            except ValueError as exc:
                if 'Пересмотрите отложенные разрешения' in str(exc):
                    self.skipTest('Уже назначено право поиска. Проверка не меняет сотрудников и роли.')
                raise
            row=db.execute("SELECT * FROM accounts.permissions WHERE code='vehicle.read'").fetchone()
            self.assertTrue(row['enabled'])
            self.assertEqual(row['label'],admin.RIGHTS['vehicle.read'])
            self.assertFalse(db.execute("""SELECT enabled FROM accounts.permissions
                                        WHERE code='article.description'""").fetchone()['enabled'])
            self.assertFalse(db.execute("""SELECT enabled FROM accounts.permissions
                                        WHERE code='catalog.export'""").fetchone()['enabled'])
            before=db.execute("SELECT count(*) FROM audit.change_log WHERE entity='permissions'").fetchone()
            pg_setup.update_catalog_rights(db)
            self.assertEqual(db.execute("SELECT count(*) FROM audit.change_log WHERE entity='permissions'").fetchone(),before)

    def test_import(self):
        from contextlib import closing
        import history
        import pg_setup
        from pg_store import connection
        source=admin.ROOT/('test-access-'+secrets.token_hex(12)+'.sqlite3')
        password=secrets.token_urlsafe()
        admin.initialize(source,'sample',password)
        self.addCleanup(source.unlink)
        with closing(admin.connect(source)) as db,db:
            history.context(db,'sample','Проверка')
            db.execute("""INSERT INTO users(login,name,password,role,overrides,nonce,active)
                VALUES('worker','Проверка',?,1,?,'old',0)""",
                (admin.PASSWORD.hash(password),'{"category.strut":"deny"}'))
        data=pg_setup.read_access(source)
        with connection('postgres') as target, target.transaction(force_rollback=True):
            pg_setup.populate(target,data,temporary=True)
            employee=target.execute("""SELECT u.*,r.grants FROM pg_temp.users u JOIN pg_temp.roles r ON r.id=u.role""").fetchone()
            self.assertFalse(employee['active'])
            self.assertIsNone(employee['nonce'])
            self.assertTrue(admin.PASSWORD.verify(employee['password'],password))
            self.assertIn('catalog.read',admin.effective(employee))
            self.assertNotIn('category.strut',admin.effective(employee))
            self.assertTrue(target.execute('SELECT 1 FROM pg_temp.access_archive').fetchone())
        with closing(admin.connect(source)) as db,db:
            history.context(db,'sample','Проверка')
            db.execute("""UPDATE users SET overrides='{"article.create":"allow"}' WHERE login='worker'""")
        with self.assertRaises(ValueError):
            pg_setup.read_access(source)
