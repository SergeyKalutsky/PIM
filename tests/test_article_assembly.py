"""Проверка состава узла на снимке и изолированной копии структуры каталога."""
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path

from article_assembly import related


ROOT = Path(__file__).resolve().parents[1]
CATEGORIES = ['compressor', 'valve_block', 'strut', 'air_spring']


class Assembly(unittest.TestCase):
    def test_pilot(self):
        uri = (ROOT/'data/pim.sqlite3').as_uri()+'?mode=ro'
        with closing(sqlite3.connect(uri, uri=True)) as src:
            src.row_factory = sqlite3.Row

            def links(code):
                key = src.execute("SELECT id FROM article WHERE brand='GS' AND code=?", (code,)).fetchone()['id']
                return [(r['code'], r['relation']) for r in related(src, key, None, CATEGORIES)]

            self.assertEqual(links('ASC0009'), [('AVB0006', 'Компонент')])
            self.assertIn(('ASC0009', 'Входит в узел'), links('AVB0006'))
            self.assertNotIn(('SHA2041', 'Компонент'), links('SHS2058'))

    def setUp(self):
        self.src = sqlite3.connect(':memory:')
        self.addCleanup(self.src.close)
        self.src.row_factory = sqlite3.Row
        self.src.execute('PRAGMA foreign_keys=ON')
        for file in ('schema.sql', 'categories.sql', 'suspension.sql'):
            self.src.executescript((ROOT/'database/sqlite'/file).read_text(encoding='utf-8-sig'))
        self.src.executescript("""
            INSERT INTO article(id,brand,code,category,category_code) VALUES
                (1,'GS','SHS1','Стойки','strut'), (2,'GS','SHA2','Баллоны','air_spring'),
                (3,'GS','SHA3','Баллоны','air_spring'), (4,'GS','SHA4','Баллоны','air_spring'),
                (5,'GS','SHA5','Баллоны','air_spring'), (6,'GS','SHA6','Баллоны','air_spring'),
                (7,'OTHER','SHA7','Баллоны','air_spring'), (8,'GS','AVB8','Блоки клапанов','valve_block');
            INSERT INTO assembly_pair(parent,child,active) VALUES
                (1,2,1),(1,3,1),(1,4,0),(1,5,1),(1,6,1),(1,7,1),(1,8,1);
            INSERT INTO assembly_review(parent,child,status) VALUES
                (1,2,'pending'),(1,2,'confirmed'),(1,3,'confirmed'),(1,3,'rejected'),
                (1,4,'confirmed'),(1,5,'confirmed'),(1,5,'pending'),(1,7,'confirmed'),(1,8,'confirmed');
            ATTACH ':memory:' AS catalog;
            CREATE TABLE catalog.article AS SELECT i.public_id,a.brand,a.code,a.name,
                a.category,a.category_code,a.lifecycle FROM main.article a
                JOIN main.article_identity i ON i.article_id=a.id;
            UPDATE catalog.article SET name='Баллон GS' WHERE code='SHA2';
        """)

    def test_visibility(self):
        for db in (None, self.src):
            with self.subTest(current=db is not None):
                links = related(self.src, 1, db, CATEGORIES)
                self.assertEqual(len(links), 1)
                key = self.src.execute('SELECT public_id FROM article_identity WHERE article_id=2').fetchone()[0]
                self.assertEqual(links[0], dict(public_id=key, code='SHA2', category='Баллоны',
                                               name='Баллон GS' if db else None, relation='Компонент'))
                for categories in ([], ['strut'], ['air_spring']):
                    self.assertEqual(related(self.src, 1, db, categories), [])
                    self.assertEqual(related(self.src, 2, db, categories), [])
        self.src.execute("UPDATE main.article SET lifecycle='archived' WHERE id=2")
        for db in (None, self.src):
            self.assertEqual(related(self.src, 1, db, CATEGORIES), [])
            self.assertEqual(related(self.src, 2, db, CATEGORIES), [])

    def test_stale_identity_or_inaccessible_in_current_catalogue(self):
        for code in ('SHS1', 'SHA2'):
            for field, value in [('brand', 'OTHER'), ('public_id', 'новый'), ('code', 'другой'),
                                 ('lifecycle', 'archived'), ('category_code', 'compressor')]:
                with self.subTest(code=code, field=field):
                    self.src.execute(f'UPDATE catalog.article SET {field}=? WHERE code=?', (value, code))
                    self.assertEqual(related(self.src, 1, self.src, CATEGORIES), [])
                    self.assertEqual(related(self.src, 2, self.src, CATEGORIES), [])
                    self.src.rollback()
