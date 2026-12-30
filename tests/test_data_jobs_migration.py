"""Проверки схемы заданий без записей в рабочий кластер."""
import os
import unittest
from unittest.mock import Mock

import pg_cross_tasks
from pg_data_jobs import SCHEMA, install
from tests.test_postgres import sandbox


class JobMigration(unittest.TestCase):
    def test_existing_entries_preserved(self):
        def view(filename):
            sql = (SCHEMA/filename).read_text(encoding='utf-8-sig')
            return sql.split('CREATE OR REPLACE VIEW audit.entries AS',1)[1].strip()

        updated = view('009_data_jobs.sql').replace(",'data_job','data_job_item'",'')
        original = '\n'.join(line for line in updated.splitlines() if "'job_id'" not in line)
        self.assertEqual(original,view('007_cross_tasks.sql'))

    def test_require_transaction_and_previous_schema(self):
        db = Mock(autocommit=True)
        with self.assertRaisesRegex(ValueError,'транзакц'):
            install(db)
        db.execute.assert_not_called()
        db.autocommit = False
        for state,version in ((dict(ready=False),'008'),(dict(ready=True,jobs=True,items=False),'009')):
            db.execute.return_value.fetchone.return_value = state
            with self.assertRaisesRegex(ValueError,version):
                install(db)
        self.assertTrue(all(call.args[0].strip().startswith('SELECT') for call in db.execute.call_args_list))


@unittest.skipUnless(os.environ.get('PIM_PG_TEST')=='1','Нужен изолированный тестовый кластер')
class JobAccess(unittest.TestCase):
    def test_lifecycle_and_audit(self):
        from psycopg.errors import CheckViolation, InsufficientPrivilege, RaiseException, UniqueViolation

        with sandbox(create_owner=False) as (_,_,db):
            if not db.execute("SELECT to_regclass('catalog.data_job') AS ready").fetchone()['ready']:
                self.skipTest('Требуется схема 009')
            keys = [r['public_id'] for r in db.execute("SELECT public_id FROM catalog.article WHERE brand='GS' LIMIT 2")]
            db.execute("SELECT set_config('pim.actor','автор',true)")
            create = """INSERT INTO catalog.data_job(kind,title,created_by)
                        VALUES('application',%s,%s) RETURNING id"""
            with self.assertRaises(RaiseException),db.transaction():
                db.execute(create,('Задание','другой'))
            for title in ('',' ','я'*151):
                with self.assertRaises(CheckViolation),db.transaction():
                    db.execute(create,(title,'автор'))
            private = 'я'*150
            job = db.execute(create,(private,'автор')).fetchone()['id']
            add = 'INSERT INTO catalog.data_job_item(job_id,public_id,ordinal) VALUES(%s,%s,%s)'
            db.execute(add,(job,keys[0],1))
            for article,ordinal,error in ((keys[0],2,UniqueViolation),(keys[1],1,UniqueViolation),
                                          (keys[1],0,CheckViolation)):
                with self.assertRaises(error),db.transaction():
                    db.execute(add,(job,article,ordinal))
            for query in ("UPDATE catalog.data_job SET title='Замена' WHERE id=%s",
                          'DELETE FROM catalog.data_job WHERE id=%s',
                          'UPDATE catalog.data_job_item SET ordinal=3 WHERE job_id=%s',
                          'DELETE FROM catalog.data_job_item WHERE job_id=%s'):
                with self.assertRaises(InsufficientPrivilege),db.transaction():
                    db.execute(query,(job,))
            db.execute("SELECT set_config('pim.actor','редактор',true)")
            toggle = 'UPDATE catalog.data_job_item SET done=NOT done WHERE job_id=%s'
            db.execute(toggle,(job,))
            close = """UPDATE catalog.data_job SET closed_by='редактор',closed_at=clock_timestamp(),
                       result=%s WHERE id=%s"""
            with self.assertRaises(CheckViolation),db.transaction():
                db.execute(close,('ю'*1001,job))
            db.execute(close,('ю'*1000,job))
            for query,args in ((toggle,(job,)),(close,(None,job)),(add,(job,keys[1],2))):
                with self.assertRaises(RaiseException),db.transaction():
                    db.execute(query,args)
            events = db.execute("""SELECT actor,entity,area,record_key,changes FROM audit.entries
                WHERE record_key->>'job_id'=%s ORDER BY id""",(str(job),)).fetchall()
            self.assertEqual([e['actor'] for e in events],['автор','автор','редактор','редактор'])
            self.assertTrue(all(e['area']=='pim' for e in events))
            self.assertEqual(events[2]['changes'],{'done':[False,True]})
            self.assertEqual(events[2]['record_key']['key'],keys[0])
            self.assertEqual(events[3]['changes'],{'closed':[False,True]})
            self.assertEqual(events[3]['record_key']['key'],str(job))
            raw = db.execute("""SELECT old_values,new_values FROM audit.change_log
                WHERE new_values->>'job_id'=%s""",(str(job),)).fetchall()
            self.assertEqual(len(raw),4)
            for row in raw:
                for values in row.values():
                    self.assertLessEqual(set(values or {}),{'job_id','kind','closed','ordinal','done'})


@unittest.skipUnless(os.environ.get('PIM_MIGRATION_TEST')=='1','Нужен изолированный тест миграций')
class JobRepeat(unittest.TestCase):
    def test_restored_title_check(self):
        from pg_store import connection

        with connection('postgres') as db,db.transaction(force_rollback=True):
            db.execute('SELECT pg_advisory_xact_lock(706702)')
            if not db.execute("SELECT to_regclass('catalog.cross_progress') AS ready").fetchone()['ready']:
                self.skipTest('Требуется схема 008')
            install(db)
            # Представление CHECK после pg_dump и повторного разбора в pg_restore.
            db.execute("""ALTER TABLE catalog.data_job DROP CONSTRAINT data_job_title_check,
                ADD CONSTRAINT data_job_title_check CHECK (((char_length(title) >= 1)
                    AND (char_length(title) <= 150) AND (btrim(title) <> ''::text)))""")
            install(db)
            db.execute("""ALTER TABLE catalog.data_job DROP CONSTRAINT data_job_title_check,
                ADD CONSTRAINT data_job_title_check CHECK (((char_length(title) >= 1)
                    AND (char_length(title) <= 151) AND (btrim(title) <> ''::text)))""")
            with self.assertRaisesRegex(ValueError,'ограничения catalog.data_job'):
                install(db)

    def test_repeat_and_drift(self):
        from pg_store import connection

        with connection('postgres') as db,db.transaction(force_rollback=True):
            db.execute('SELECT pg_advisory_xact_lock(706702)')
            if not db.execute("SELECT to_regclass('catalog.cross_progress') AS ready").fetchone()['ready']:
                self.skipTest('Требуется схема 008')
            install(db)
            db.execute("SELECT set_config('pim.actor','автор',true)")
            job = db.execute("""INSERT INTO catalog.data_job(kind,title,created_by)
                VALUES('cross','Проверка повтора','автор') RETURNING id""").fetchone()['id']
            pg_cross_tasks.install(db)
            install(db)
            self.assertEqual(db.execute('SELECT title FROM catalog.data_job WHERE id=%s',
                                        (job,)).fetchone()['title'],'Проверка повтора')
            for change in ('GRANT UPDATE(title) ON catalog.data_job TO gs_pim_app',
                           'ALTER TABLE catalog.data_job_item DISABLE TRIGGER record_data_job_item',
                           'ALTER TABLE catalog.data_job_item ALTER COLUMN done DROP DEFAULT',
                           'GRANT EXECUTE ON FUNCTION audit.data_job_write() TO PUBLIC'):
                with self.subTest(change=change),self.assertRaises(ValueError),db.transaction():
                    db.execute(change)
                    install(db)
