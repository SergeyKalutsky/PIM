"""Проверки общей отметки в изолированном тестовом кластере с откатом."""
import os
import secrets
import unittest

from tests.test_postgres import sandbox


@unittest.skipUnless(os.environ.get('PIM_PG_TEST')=='1','Нужен тестовый запуск PostgreSQL')
class CrossProgress(unittest.TestCase):
    def test_upsert_and_audit(self):
        from psycopg.errors import CheckViolation, InsufficientPrivilege

        with sandbox(create_owner=False) as (_,_,db):
            if not db.execute("SELECT to_regclass('catalog.cross_progress') AS ready").fetchone()['ready']:
                self.skipTest('Требуется схема 008')
            key=db.execute("""INSERT INTO catalog.article(brand,code,category,category_code)
                VALUES('GS',%s,'Компрессоры','compressor') RETURNING public_id""",
                ('TEST'+secrets.token_hex(7),)).fetchone()['public_id']

            def save(actor,checked,notes):
                db.execute("SELECT set_config('pim.actor',%s,true)",(actor,))
                db.execute("""INSERT INTO catalog.cross_progress(public_id,checked,notes)
                    VALUES(%s,%s,%s) ON CONFLICT(public_id) DO UPDATE
                    SET checked=excluded.checked,notes=excluded.notes""",(key,checked,notes))

            private='я'*1000
            save('Первый',False,private)
            save('Второй',True,private)
            save('Первый',True,'')
            with self.assertRaises(CheckViolation), db.transaction():
                save('Первый',False,private+'я')
            with self.assertRaises(InsufficientPrivilege), db.transaction():
                db.execute('DELETE FROM catalog.cross_progress WHERE public_id=%s',(key,))
            current=db.execute('SELECT checked,notes FROM catalog.cross_progress WHERE public_id=%s',
                               (key,)).fetchall()
            self.assertEqual(current,[{'checked':True,'notes':''}])
            events=db.execute("""SELECT actor,area,changes FROM audit.entries
                WHERE entity='article_details' AND record_key->>'key'=%s ORDER BY id""",(key,)).fetchall()
            self.assertEqual([e['actor'] for e in events],['Первый','Второй','Первый'])
            self.assertTrue(all(e['area']=='pim' for e in events))
            self.assertEqual(events[0]['changes']['notes_changed'],[None,True])
            self.assertEqual(events[1]['changes'],{'checked':[False,True]})
            self.assertEqual(events[2]['changes'],{'notes_changed':[None,True]})
            raw=db.execute("""SELECT old_values,new_values FROM audit.change_log
                WHERE entity='article_details' AND record_key=%s""",(key,)).fetchall()
            self.assertEqual(len(raw),3)
            for event in raw:
                for values in event.values():
                    self.assertLessEqual(set(values or {}),{'checked','notes_changed'})
