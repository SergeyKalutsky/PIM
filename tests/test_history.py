"""Изолированная проверка истории изменений."""
from contextlib import closing
import json
import sqlite3
import unittest

import history


class Journal(unittest.TestCase):
    def setUp(self):
        db=self.db=sqlite3.connect(':memory:')
        self.addCleanup(db.close)
        db.row_factory=sqlite3.Row
        db.executescript("""
          CREATE TABLE users(id INTEGER PRIMARY KEY, login TEXT, name TEXT, password TEXT, nonce TEXT);
          CREATE TABLE factory_formula(id INTEGER PRIMARY KEY, local_code TEXT, grade TEXT);
          CREATE TABLE category_rule(category_code TEXT,characteristic TEXT,required INT,
                                     PRIMARY KEY(category_code,characteristic)) WITHOUT ROWID;
        """)
        history.prepare(db,'тест')
        history.context(db,'ivan','панель')
        db.commit()

    def test_changes_and_rollback(self):
        db=self.db
        with db:
            db.execute("INSERT INTO users VALUES (1,'user','Анна','секрет','ключ')")
            db.execute("UPDATE users SET name='Мария',password='другой' WHERE id=1")
            db.execute("DELETE FROM users")
        db.execute("INSERT INTO users VALUES (1,'user',NULL,NULL,NULL)")
        db.rollback()
        rows=db.execute('SELECT * FROM change_log ORDER BY id').fetchall()
        self.assertEqual([r['action'] for r in rows],['INSERT','UPDATE','DELETE'])
        self.assertEqual(json.loads(rows[1]['changes'])['name'],['Анна','Мария'])
        self.assertEqual(set(json.loads(rows[1]['changes'])),{'name','password'})
        for row in rows:
            self.assertEqual(row['actor'],'ivan')
            self.assertTrue(row['stamp'].endswith('Z'))
            self.assertNotRegex(row['changes'],'секрет|другой|ключ')
        for sql in ('DELETE FROM change_log','UPDATE change_log SET actor=NULL',
                    'INSERT OR REPLACE INTO change_log SELECT * FROM change_log WHERE id=1'):
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute(sql)

    def test_private_and_anonymous(self):
        db=self.db
        db.execute("INSERT INTO factory_formula VALUES(1,'закрыто','формула')")
        self.assertNotRegex(str(tuple(db.execute('SELECT * FROM change_log').fetchone())),'закрыто|формула')
        db.commit()
        with closing(sqlite3.connect(':memory:')) as other:
            db.backup(other)
            with self.assertRaises(sqlite3.OperationalError):
                other.execute("DELETE FROM factory_formula")
            self.assertEqual(other.execute('SELECT count(*) FROM factory_formula').fetchone()[0],1)

    def test_migration_and_search(self):
        db=self.db
        history.prepare(db,'обновление',"""
            CREATE TABLE product(id INTEGER PRIMARY KEY, name TEXT);
            INSERT INTO product VALUES(1,'Деталь');
            ALTER TABLE product ADD COLUMN engineering_code TEXT;
            UPDATE product SET engineering_code='R1';
        """)
        db.execute("INSERT INTO category_rule VALUES('rack','length',1)")
        events=history.search(db,dict(key='rack',field='required'),'pim')
        self.assertEqual(events[0]['record_key'],{'category_code':'rack','characteristic':'length'})
        self.assertEqual(len(history.search(db,dict(entity='product'),'pim')),2)
        self.assertEqual(history.search(db,dict(action='UPDATE'),'pim')[0]['changes']['engineering_code'],[None,'R1'])

    def test_refresh_and_private_keys(self):
        db=self.db
        db.execute('BEGIN')
        db.execute("ALTER TABLE users ADD COLUMN extra TEXT")
        db.execute("CREATE TABLE seal_compound(code TEXT PRIMARY KEY)")
        db.execute("CREATE TABLE formula_review(id INTEGER PRIMARY KEY,decision TEXT)")
        history.install(db)
        db.execute("INSERT INTO users(id,login) VALUES(2,'user')")
        db.execute("UPDATE users SET extra='закрыто'")
        db.execute("INSERT INTO seal_compound VALUES('закрыто')")
        db.execute("INSERT INTO formula_review VALUES(1,'закрыто')")
        events=history.search(db,{},'pim')
        self.assertNotIn('закрыто',str(events))
        self.assertIn('extra',events[2]['changes'])

    def test_pagination(self):
        db=self.db
        db.executemany("INSERT INTO users(id,login) VALUES(?,?)",[(i,str(i)) for i in range(60)])
        def pages(filters):
            return history.combine([row for a in ('access','pim') for row in history.search(db,filters,a)])
        result,cursor=pages({})
        while cursor:
            rows,cursor=pages(dict(before=cursor))
            result.extend(rows)
        self.assertEqual(len(result),120)
        self.assertEqual(len(set((e['area'],e['id']) for e in result)),120)

