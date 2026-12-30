"""Run against the pilot read-only. All simulated purchasing data stays in memory."""
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class Pilot(unittest.TestCase):
    def test_suspension_template(self):
        with closing(sqlite3.connect(':memory:')) as db:
            for name in ('schema.sql','categories.sql','suspension.sql'):
                db.executescript((ROOT/'database/sqlite'/name).read_text(encoding='utf-8-sig'))
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute("UPDATE category SET parent='compressor' WHERE code='suspension'")
            db.executescript("""
                INSERT INTO product VALUES(1,'sample','Sample');
                INSERT INTO design(id,product_id,version,author,category_code)
                VALUES(1,1,'A','test','air_spring');
                INSERT INTO requirement(design_id,attribute_id,text_value)
                SELECT 1,attribute_id,'invalid' FROM characteristic WHERE code='position';
                INSERT INTO requirement(design_id,attribute_id,target,unit)
                SELECT 1,attribute_id,100,'cm' FROM characteristic WHERE code='outer_diameter';
            """)
            release = "INSERT INTO design_release(design_id,approved_by) VALUES(1,'test')"
            self.assertEqual(db.execute('SELECT count(*) FROM design_issues').fetchone()[0],2)
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute(release)
            db.execute("UPDATE requirement SET unit='mm' WHERE target IS NOT NULL")
            db.execute("UPDATE requirement SET text_value='rear_either' WHERE text_value IS NOT NULL")
            db.execute("INSERT INTO category_rule VALUES('air_spring','mass',1)")
            self.assertEqual(db.execute('SELECT characteristic FROM design_issues').fetchall(),[('mass',)])
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute(release)
            db.execute("DELETE FROM category_rule WHERE category_code='air_spring' AND characteristic='mass'")
            db.execute(release)

    def test_identity_and_design(self):
        with closing(sqlite3.connect(':memory:')) as db:
            db.executescript((ROOT/'database/sqlite/schema.sql').read_text(encoding='utf-8-sig'))
            db.executescript("""
                INSERT INTO article(brand,code,category) VALUES('GS','001','pump'),('Other','002','pump');
                INSERT INTO source_article(system_name,external_id,reported_brand,reported_code)
                VALUES('PIM','101','GS','001'),('1C','101','GS','001');
            """)
            self.assertEqual(db.execute('select candidate_id from identity_queue').fetchall(),[(1,),(1,)])
            old = db.execute('select public_id from article_identity where article_id=1').fetchone()
            db.executescript("""
                INSERT INTO identity_review(record_id,candidate_id,decision,reviewer,reason)
                VALUES(1,1,'link','editor','Created here'),(2,1,'link','editor','Same item verified');
                UPDATE article SET code='003' WHERE id=1;
                INSERT INTO product VALUES(1,'P1','Pump'),(2,'P2','Other pump');
                INSERT INTO product_link VALUES(1,1,'confirmed','eng','Measured'),(2,1,'confirmed','eng','Measured');
                INSERT INTO design VALUES(1,1,'A','eng',NULL);
                INSERT INTO attribute VALUES(1,'Bore','mm','number');
                INSERT INTO requirement VALUES(1,1,NULL,10,9.9,10.1,'mm','Gauge');
                INSERT INTO design_release(design_id,approved_by) VALUES(1,'lead');
            """)
            self.assertEqual(db.execute('select public_id from source_article join article_identity using(article_id)').fetchall(),[old,old])
            self.assertFalse(db.execute('select * from identity_queue').fetchall())
            for sql in ["INSERT INTO product_link VALUES(1,2,'confirmed','eng','Conflict')",
                        "UPDATE requirement SET target=10.05", "DELETE FROM requirement",
                        "UPDATE article_identity SET public_id='new'"]:
                with self.assertRaises(sqlite3.IntegrityError):
                    db.execute(sql)

    def test_snapshot(self):
        with closing(sqlite3.connect((ROOT/'data/pim.sqlite3').as_uri()+'?mode=ro', uri=True)) as db:
            self.assertEqual(db.execute('pragma integrity_check').fetchall(), [('ok',)])
            self.assertFalse(db.execute('pragma foreign_key_check').fetchall())
            self.assertEqual(db.execute('select count(*) from article').fetchone()[0], 344)
            self.assertEqual(db.execute('select count(*) from article where category_code is null').fetchone()[0],0)
            self.assertEqual(db.execute("select articles,observed from characteristic_coverage where characteristic='voltage'").fetchone(),(45,42))
            self.assertFalse(db.execute('select 1 from cross_reference where audit_only').fetchone())
            queries = (ROOT/'database/sqlite/examples.sql').read_text(encoding='utf-8-sig').strip().split(';')
            cars, crosses, suppliers, drawings = [db.execute(q).fetchall() for q in queries if q.strip()]
            self.assertTrue(any(row[7]=='ASC0009' for row in cars))
            self.assertTrue(any(row[1]=='ASC0009' for row in crosses))
            self.assertTrue(any(row[2]=='KH008' for row in suppliers))
            self.assertEqual(db.execute('select provider,count(distinct code) from car_search group by provider order by 1').fetchall(),
                             [('ABCP',219),('AutoDoc',212)])

    def test_drawing_and_quote(self):
        with closing(sqlite3.connect(':memory:')) as db:
            db.executescript((ROOT/'database/sqlite/schema.sql').read_text(encoding='utf-8-sig'))
            db.executescript("""
              INSERT INTO article(brand,code,category) VALUES('Test','001','pump');
              INSERT INTO organization(name) VALUES('Test Co');
              INSERT INTO factory(operator_id,site) VALUES(1,'Plant A');
              INSERT INTO supplier_item(supplier_id,order_code) VALUES(1,'001-A');
              INSERT INTO sourcing(article_id,item_id,factory_id) VALUES(1,1,1);
              INSERT INTO document(kind,document_number) VALUES('drawing','D1');
              INSERT INTO revision(document_id,version,uri,status,approved_by,approved_at)
                VALUES(1,'A','a.pdf','released','test',CURRENT_TIMESTAMP);
              INSERT INTO attachment(revision_id,sourcing_id) VALUES(1,1);
              INSERT INTO quotation(sourcing_id,reference,quoted_on,currency,order_unit,min_qty,pack_multiple,drawing_revision_id)
                VALUES(1,'Q1','2026-01-01','USD','piece',50,10,1);
              INSERT INTO price_break VALUES(1,50,1234567),(1,100,1000000);
              INSERT INTO revision(document_id,version,uri) VALUES(1,'B','b.pdf');
            """)
            self.assertEqual(db.execute('select version from quotation join revision on revision.id=drawing_revision_id').fetchone(),('A',))
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute("update revision set status='released' where version='B'")
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute('insert into price_break values(1,200,-1)')


if __name__ == '__main__':
    unittest.main()
