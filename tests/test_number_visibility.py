"""Проверка видимости номеров в поиске, карточке и при принятии решений."""
import json
import sqlite3
import unittest

import article_numbers as numbers


READ={'cross.read','procurement.suppliers'}
EDIT=READ | {'cross.oe','cross.propose'}


class Projection:
    """Исполняем запрос рабочей таблицы в памяти с заменой PostgreSQL ANY."""
    def __init__(self,db):
        self.db=db

    def execute(self,query,params):
        if '=ANY(?)' in query:
            query=query.replace('=ANY(?)',' IN (SELECT value FROM json_each(?))')
            params=[json.dumps(params[0]),*params[1:]]
        for row in self.db.execute(query,params):
            yield dict(row,evidence=json.loads(row['evidence']))


class NumberVisibility(unittest.TestCase):
    def setUp(self):
        db=self.db=sqlite3.connect(':memory:')
        self.addCleanup(db.close)
        db.row_factory=sqlite3.Row
        db.executescript("""
            PRAGMA foreign_keys=ON;
            CREATE TABLE article(id,brand);
            CREATE TABLE article_identity(article_id,public_id);
            CREATE TABLE current_claim(id INTEGER PRIMARY KEY,article_id,kind,label,value,relationship,status,search_key,audit_only);
            CREATE TABLE evidence(claim_id,source_id,locator,active);
            CREATE TABLE source(id,origin);
            INSERT INTO article VALUES(1,'GS');
            INSERT INTO article_identity VALUES(1,'card');
            INSERT INTO source VALUES(1,'Источник');
            ATTACH ':memory:' AS catalog;
            CREATE TABLE catalog.article_number AS SELECT 1 AS id,'card' AS public_id,
                '' AS kind,'' AS label,'' AS value,'' AS relationship,'' AS status,'' AS search_key,
                '[{"origin":"Источник"}]' AS evidence,'Автор' AS reviewer,'2026-01-01' AS reviewed_at,
                'Основание' AS note,1 AS rev WHERE 0;
        """)
        for kind in ('oe','aftermarket','identifier'):
            for status,number in [('confirmed','001'),('candidate','002'),('needs_review','003'),('rejected','004')]:
                db.execute("""INSERT INTO current_claim(article_id,kind,label,value,relationship,status,search_key,audit_only)
                           VALUES(1,?,'',?,'unspecified',?,?,0)""",(kind,number,status,number))
        db.executescript("""
            INSERT INTO evidence SELECT id,1,'Ячейка',1 FROM current_claim;
            INSERT INTO catalog.article_number
              SELECT id,'card',kind,label,value,relationship,status,search_key,
                     '[{"origin":"Источник"}]','Автор','2026-01-01','Основание',1
              FROM current_claim WHERE kind<>'identifier';
        """)
        self.pg=Projection(db)

    def test_rights_are_independent(self):
        self.assertEqual(numbers.review_kinds(READ),set())
        self.assertEqual(numbers.review_kinds({'cross.oe','cross.approve','cross.propose'}),set())
        self.assertEqual(numbers.review_kinds(READ | {'cross.oe'}),{'oe'})
        for permission in ('cross.propose','cross.approve','cross.reject'):
            self.assertEqual(numbers.review_kinds({'cross.read',permission}),{'aftermarket'})
        self.assertEqual(numbers.review_kinds({'procurement.suppliers','cross.propose'}),{'identifier'})

    def test_search_filters_before_matching(self):
        for rights,groups in [(READ,set()),(READ|{'cross.approve'},{'aftermarket'}),
                              (READ|{'cross.oe'},{'oe'}),(EDIT,{'oe','aftermarket','identifier'})]:
            for query,expected in [('001',set(numbers.kinds(READ))),('002',groups),('003',groups),('004',set())]:
                with self.subTest(rights=rights,query=query):
                    pilot=numbers.search(self.db,rights,query).get('card',[])
                    current=list(numbers.postgres_records(self.pg,rights,query))
                    self.assertEqual({r['kind'] for r in pilot},expected)
                    self.assertEqual({r['kind'] for r in current},expected-{'identifier'})
                    self.assertFalse(any(r['sources'] or r.get('note') for r in pilot+current))

    def test_default_and_unauthorized_review_are_read_only(self):
        for rights,review in [(EDIT,False),(READ,True)]:
            groups=numbers.for_article(self.db,rights,1,'002',review=review)
            current=list(numbers.postgres_records(self.pg,rights,'002','card',review=review))
            self.assertEqual(len(current),2)
            self.assertEqual([len(v) for v in groups.values()],[1,1,1])
            for row in current+[v[0] for v in groups.values()]:
                self.assertEqual(row['value'],'001')
                self.assertFalse(row['matched'])
                self.assertEqual(row['sources'],[])
                for field in ('reviewer','note','reviewed_at'):
                    self.assertIsNone(row.get(field))

    def test_review_only_opens_authorized_groups(self):
        rights=READ|{'cross.propose'}
        groups=numbers.for_article(self.db,rights,1,'003',review=True)
        self.assertEqual([r['value'] for r in groups['identifier']],['003','001','002'])
        self.assertTrue(groups['identifier'][0]['sources'])
        self.assertEqual([r['value'] for r in groups['oe']],['001'])
        current=list(numbers.postgres_records(self.pg,rights,'','card',review=True))
        self.assertEqual([r['value'] for r in current if r['kind']=='aftermarket'],['001','003','002','004'])
        self.assertEqual([r['value'] for r in current if r['kind']=='oe'],['001'])
        for row in current:
            self.assertEqual(bool(row['note'] and row['sources']),row['kind']=='aftermarket')
