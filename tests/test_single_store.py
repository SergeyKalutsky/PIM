"""Сквозной запуск панели без подключения к файлам исходного пилота."""
import os
import unittest
from unittest.mock import patch

from tests.test_postgres import sandbox,post


@unittest.skipUnless(os.environ.get('PIM_PG_TEST')=='1','Нужен изолированный PostgreSQL')
class SingleStore(unittest.TestCase):
    def test_panel_without_sqlite(self):
        with sandbox() as (app,pwd,db),patch('sqlite3.connect',side_effect=AssertionError('Запрос к SQLite')):
            client=app.test_client()
            client.get('/login')
            self.assertEqual(post(client,'/login',login='tester',password=pwd).status_code,302)
            path='/catalog/'+db.execute("SELECT public_id FROM catalog.article WHERE code='ASC0006'").fetchone()['public_id']
            for url,text in [
                ('/catalog','Найти'), ('/catalog?q=XLB3024','SHA2072'),
                ('/catalog?car=AUDI','ASC0006'), ('/catalog/vehicle-options?make=AUDI&model=A6','['),
                (path,'Обзор'), (path+'?tab=vehicles','AutoDoc'),
                (path+'?tab=drawings','Чертежи'), (path+'?tab=photos','data:image/webp'),
                ('/crosses?pick=catalog','YOUKEY'), ('/crosses?find=XLB3035&code=SHA2074','SHA2074'),
                ('/crosses/tasks','Задачи'), ('/factories?review=1','YOUKEY'),
                ('/factories/1?review=1&book=compressors-new','YOUKEY'), ('/history','История'),
                ('/profiles.html','<html'), ('/materials.html','<html'), ('/seal-search.html','<html')
            ]:
                with self.subTest(url=url):
                    response=client.get(url)
                    self.assertEqual(response.status_code,200)
                    self.assertTrue(text in response.get_data(as_text=True),text)
                    if url==path:
                        self.assertNotIn(b'data:image/webp',response.data)
                    self.assertNotIn('reference',db.execute("SHOW search_path").fetchone()['search_path'])


@unittest.skipUnless(os.environ.get('PIM_MIGRATION_TEST')=='1','Нужен изолированный PostgreSQL')
class TaskGuards(unittest.TestCase):
    def test_damaged_constraints(self):
        import pg_cross_tasks
        from pg_store import connection
        with connection('postgres') as db,db.transaction(force_rollback=True):
            for ddl in (
                'ALTER TABLE catalog.cross_task DROP CONSTRAINT cross_task_number_id_fkey',
                'ALTER TABLE catalog.cross_task DROP CONSTRAINT cross_task_closure, ADD CONSTRAINT cross_task_closure CHECK (true)',
            ):
                with self.subTest(ddl=ddl), db.transaction(force_rollback=True):
                    db.execute(ddl)
                    with self.assertRaisesRegex(ValueError,'ссылки задач'):
                        pg_cross_tasks.install(db)
