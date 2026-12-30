import sqlite3
import unittest
from contextlib import closing

from range_model import ROOT, classify, dimensions, install, populate


class RangeTest(unittest.TestCase):
    def test_title(self):
        for name,expected in [('GE1000 Генератор Hyundai','alternator'),
                              ('Рулевая рейка с ГУР','rack'),
                              ('Компрессор кондиционера','ac_compressor'),
                              ('Компрессор новый AUDI',None)]:
            self.assertEqual(classify('GE1000',name)[0],expected)
        self.assertEqual(list(dimensions('boot','пыльник fiat 500x 2014-')),[])
        self.assertEqual(list(dimensions('bush','втулка на вал диаметром 24,5мм'))[0][3:],
                         (24.5,'mm','shaft'))
        values=list(dimensions('seal','сальник 25*35*6.9/7 (1pm)'))
        self.assertEqual([(x[0],x[1],x[3]) for x in values],[(1,1,25),(2,1,35),(3,1,6.9),(3,2,7)])
        self.assertTrue(all(x[4] is None for x in values))

    def test_release(self):
        with closing(sqlite3.connect(':memory:')) as db:
            for name in ('schema.sql','categories.sql','suspension.sql','range.sql'):
                db.executescript((ROOT/'database/sqlite'/name).read_text(encoding='utf-8-sig'))
            install(db)
            db.execute("INSERT INTO product VALUES(1,'sample','Sample')")
            db.execute("INSERT INTO design(id,product_id,version,author,category_code) VALUES(1,1,'A','test','rack')")
            with self.assertRaisesRegex(sqlite3.IntegrityError,'approve the template'):
                db.execute("INSERT INTO design_release(design_id,approved_by) VALUES(1,'test')")

    def test_rebuild(self):
        with closing(sqlite3.connect('file::memory:',uri=True)) as db:
            db.execute('ATTACH ? AS src',((ROOT/'data/range.sqlite3').as_uri()+'?mode=ro',))
            db.execute('ATTACH ? AS saved',((ROOT/'data/pim.sqlite3').as_uri()+'?mode=ro',))
            for name in ('schema.sql','categories.sql','suspension.sql','range.sql'):
                db.executescript((ROOT/'database/sqlite'/name).read_text(encoding='utf-8-sig'))
            install(db)
            populate(db)
            self.assertFalse(db.execute('pragma main.foreign_key_check').fetchall())
            for table in ('range_item','range_title','dimension_candidate','range_coverage'):
                for left,right in [('main','saved'),('saved','main')]:
                    self.assertIsNone(db.execute(f'SELECT * FROM {left}.{table} EXCEPT SELECT * FROM {right}.{table} LIMIT 1').fetchone(),table)
            self.assertEqual(db.execute('SELECT count(*),sum(rows) FROM src.inventory').fetchone(),(58,3351707))
            self.assertEqual(db.execute('SELECT sum(rows-missing_key) FROM src.inventory').fetchone(),
                             db.execute('SELECT sum(hits) FROM src.occurrence').fetchone())

