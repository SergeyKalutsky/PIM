"""Exercise seal release rules on a private in-memory database only."""
import sqlite3
import unittest
from contextlib import closing
import range_model
import seals


class OilSeals(unittest.TestCase):
    def test_candidates(self):
        with closing(sqlite3.connect((seals.ROOT/'data/pim.sqlite3').as_uri()+'?mode=ro',uri=True)) as db:
            self.assertEqual(db.execute('select count(*) from seal_catalogue').fetchone()[0],10005)
            self.assertEqual(db.execute('select count(*) from seal_catalogue where review_reason is not null').fetchone()[0],18)
            hits=seals.search(db,sizes={'id':25,'od':35,'h':'6,9','h2':7},profile='1PM')
            self.assertEqual({row[1] for row in hits},{'SL-00009','F-00009','00110ST'})
            sizes={'id':25,'od':37.8,'od2':41.3,'h':3.2,'h2':7.4}
            for w,expected in [(0.029,False),(0.030,True)]:
                hits=seals.search(db,sizes=sizes,windows={'id':w},brand='GS')
                self.assertEqual('SL-00015' in {row[1] for row in hits},expected)
            self.assertEqual(seals.parse('A','A Сальник рулевой рейки 20 30 5/6')[3:8],
                             (20000,30000,None,5000,6000))
            with self.assertRaises(ValueError):
                seals.um('2.0001')

    def test_engineering(self):
        with closing(sqlite3.connect(':memory:')) as db:
            for name in ('schema.sql','categories.sql','suspension.sql','range.sql'):
                db.executescript((seals.ROOT/'database/sqlite'/name).read_text(encoding='utf-8-sig'))
            range_model.install(db)
            seals.install(db)
            db.executescript("""
            INSERT INTO product VALUES(1,'TEST','Fixture');
            INSERT INTO design(id,product_id,version,author,category_code) VALUES(1,1,'A','test','seal');
            INSERT INTO seal_compound(code,family,grade) VALUES('M1','test family','test grade');
            INSERT INTO seal_profile(code,description) VALUES('P1','test profile');
            INSERT INTO seal_spec(design_id,profile_code,lip_compound) VALUES(1,'P1','M1');
            INSERT INTO requirement(design_id,attribute_id,text_value)
              SELECT 1,attribute_id,CASE code WHEN 'profile' THEN 'P1' ELSE 'M1' END
              FROM characteristic WHERE code IN ('profile','material');
            INSERT INTO document(kind,document_number) VALUES('drawing','T1');
            INSERT INTO revision(document_id,version,uri,status,approved_by,approved_at)
              VALUES(1,'A','test.pdf','released','test',CURRENT_TIMESTAMP);
            INSERT INTO design_file VALUES(1,1);
            UPDATE template_review SET approved_by='test',approved_at=CURRENT_TIMESTAMP WHERE category_code='seal';
            """)
            for axis,n in [('bore',10),('outer_diameter',20),('height',4)]:
                db.execute("""INSERT INTO requirement(design_id,attribute_id,target,minimum,maximum,unit,method)
                         SELECT 1,attribute_id,?,?,?,'mm','test' FROM characteristic WHERE code=?""",
                         (n,n-.02,n+.04,axis))
            release="insert into design_release(design_id,approved_by) values(1,'test')"
            with self.assertRaisesRegex(sqlite3.IntegrityError,'seal_issues'):
                db.execute(release)
            db.execute("INSERT INTO seal_callout SELECT 1,attribute_id,1,'1',code FROM characteristic WHERE code IN ('bore','outer_diameter','height')")
            db.execute(release)
            for x,expected in [(9.98,1),(10.04,1),(10.041,0)]:
                self.assertEqual(len(seals.released(db,measurements={'bore':x},family='test family',profile='P1').fetchall()),expected)
            self.assertFalse(seals.released(db,compound='wrong').fetchall())
            self.assertFalse(seals.released(db,measurements={'height2':4}).fetchall())
            for sql in ["UPDATE seal_compound SET grade='other'","DELETE FROM seal_callout",
                        "UPDATE seal_profile SET lip_count=2","UPDATE revision SET uri='other.pdf'",
                        "UPDATE seal_spec SET fluid='changed'"]:
                with self.assertRaises(sqlite3.IntegrityError):
                    db.execute(sql)
