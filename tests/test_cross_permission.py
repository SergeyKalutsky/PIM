"""Проверки обновления каталога прав без подключения к рабочему PostgreSQL."""
import json
import sqlite3
import unittest
from unittest.mock import patch
from pathlib import Path

import admin
import pg_setup


RIGHTS=tuple(code for code in admin.CATALOG_ACTIONS if code!='vehicle.read')


class Registry(sqlite3.Connection):
    """Запускаем запросы установщика на снимке в памяти с функциями JSON PostgreSQL."""
    def execute(self, query, params=()):
        return super().execute(query.replace('::jsonb','').replace('%s','?'),params)


class CrossPermission(unittest.TestCase):
    def setUp(self):
        db=self.db=sqlite3.connect(':memory:',factory=Registry)
        self.addCleanup(db.close)
        db.row_factory=sqlite3.Row
        db.create_function('pg_advisory_xact_lock',1,lambda key: None)
        db.create_function('set_config',3,lambda *args: None)
        db.create_function('jsonb_exists',2,lambda data,key: key in json.loads(data))
        db.create_function('jsonb_extract_path_text',2,lambda data,key: json.loads(data).get(key))
        db.executescript("""
            PRAGMA foreign_keys=ON;
            ATTACH ':memory:' AS accounts;
            CREATE TABLE accounts.permissions(code TEXT PRIMARY KEY,section TEXT,label TEXT,enabled INTEGER);
            CREATE TABLE accounts.roles(grants TEXT);
            CREATE TABLE accounts.users(overrides TEXT);
            INSERT INTO accounts.roles VALUES('["vehicle.read"]');
            INSERT INTO accounts.users VALUES('{"cross.read":"deny","procurement.suppliers":"deny"}');
        """)
        for code in ('vehicle.read','catalog.export',*RIGHTS):
            db.execute("INSERT INTO accounts.permissions VALUES(?,'Прежняя группа','Право',?)",
                       (code,code not in RIGHTS))

    def test_pending_access_blocks_whole_update(self):
        for code in RIGHTS:
            for table,assignment in [('roles',[code]),('users',{code:'allow'})]:
                with self.subTest(code=code,table=table):
                    self.db.execute('SAVEPOINT pending')
                    self.db.execute('INSERT INTO accounts.'+table+' VALUES(?)',(json.dumps(assignment),))
                    before=self.db.total_changes
                    with self.assertRaisesRegex(ValueError,code):
                        pg_setup.update_catalog_rights(self.db)
                    self.assertEqual(self.db.total_changes,before)
                    self.db.execute('ROLLBACK TO pending')
                    self.db.execute('RELEASE pending')

    def test_update_preserves_assignments_and_rerun(self):
        before=self.db.total_changes
        pg_setup.update_catalog_rights(self.db)
        self.assertEqual(self.db.total_changes-before,len(RIGHTS)+2)
        for code in RIGHTS:
            row=self.db.execute('SELECT * FROM accounts.permissions WHERE code=?',(code,)).fetchone()
            self.assertEqual(row['enabled'],1)
            self.assertNotIn(row['section'],admin.PLANNED)
            self.assertEqual(row['label'],admin.GROUPS[row['section']][code])
        self.assertEqual(json.loads(self.db.execute('SELECT grants FROM accounts.roles').fetchone()[0]),['vehicle.read'])
        self.assertEqual(json.loads(self.db.execute('SELECT overrides FROM accounts.users').fetchone()[0]),
                         dict.fromkeys(('cross.read','procurement.suppliers'),'deny'))
        self.db.execute('INSERT INTO accounts.roles VALUES(?)',(json.dumps(RIGHTS),))
        before=self.db.total_changes
        pg_setup.update_catalog_rights(self.db)
        self.assertEqual(self.db.total_changes,before)

    def test_fresh_install_refuses_legacy_grants(self):
        for code in RIGHTS:
            self.assertFalse(any(code in grants for _,grants in admin.DEFAULT_ROLES))
            for via_role in (True,False):
                with self.subTest(code=code,via_role=via_role):
                    source=sqlite3.connect(':memory:')
                    source.executescript('PRAGMA foreign_keys=ON;'+admin.SCHEMA)
                    source.execute('INSERT INTO roles(title,grants) VALUES(?,?)',
                                   ('Роль',json.dumps([code] if via_role else [])))
                    source.execute("INSERT INTO users(login,name,password,owner,overrides) VALUES('owner','Владелец','',1,?)",
                                   (json.dumps({} if via_role else {code:'allow'}),))
                    source.commit()
                    with patch.object(pg_setup.sqlite3,'connect',return_value=source):
                        with self.assertRaisesRegex(ValueError,'Пересмотрите'):
                            pg_setup.read_access(Path(__file__))
