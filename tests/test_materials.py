"""Factory tests use isolated synthetic declarations and an in-memory v8 database."""
import sqlite3
import unittest
from contextlib import closing
from copy import deepcopy
from unittest.mock import Mock
import range_model, seals, materials
from factory_intake import intake,TEMPLATE


class Materials(unittest.TestCase):
    def setUp(self):
        db=self.db=sqlite3.connect(':memory:')
        self.addCleanup(db.close)
        for file in ('schema.sql','categories.sql','suspension.sql','range.sql'):
            db.executescript((materials.ROOT/'database/sqlite'/file).read_text(encoding='utf-8-sig'))
        range_model.install(db)
        seals.install(db)
        for file in ('profiles.sql','profile_model.sql'):
            db.executescript((materials.ROOT/'database/sqlite'/file).read_text(encoding='utf-8-sig'))
        materials.install(db)
        db.row_factory=sqlite3.Row

    def test_repeat_export_preserves_edits(self):
        db=self.db
        db.execute("UPDATE characteristic SET description='Уточнение инженера' WHERE code='mass'")
        db.execute('PRAGMA query_only=ON')
        output=Mock()
        for _ in range(2):
            materials.build(db,output)
        self.assertEqual(output.write_text.call_count,2)
        self.assertEqual(db.execute("SELECT description FROM characteristic WHERE code='mass'").fetchone()[0],
                         'Уточнение инженера')

    def test_reference(self):
        d=self.db
        with closing(sqlite3.connect((materials.ROOT/'data/pim.sqlite3').as_uri()+'?mode=ro',uri=True)) as saved:
            for t in ('material_grade','grade_hardness','seal_fluid','grade_fluid'):
                self.assertEqual(saved.execute('select * from '+t).fetchall(),
                                 list(map(tuple,d.execute('select * from '+t))))
            self.assertEqual(saved.execute('pragma integrity_check').fetchone()[0],'ok')
        self.assertEqual(d.execute("select count(*) from material_screen where rating='unknown'").fetchone()[0],118)
        self.assertEqual(d.execute("select screen_max from material_screen where grade_id='fst585' and fluid_id='atf'").fetchone()[0],150)
        self.assertIsNone(d.execute("select screen_max from material_screen where grade_id='skfh' and fluid_id='oil3'").fetchone()[0])
        self.assertEqual(d.execute("select count(*) from grade_hardness where grade_id='skfpu'").fetchone()[0],2)

    def test_qualification(self):
        d=self.db
        d.executescript("""
        INSERT INTO article(brand,code,category,category_code) VALUES('GS','TEST','seal','seal');
        INSERT INTO product VALUES(1,'T','Test');
        INSERT INTO product_link VALUES(1,1,'confirmed','test','test');
        INSERT INTO design(id,product_id,version,author,category_code) VALUES(1,1,'A','test','seal');
        INSERT INTO seal_compound(code,family,grade,hardness,scale) VALUES('M','NBR','test',80,'Shore A');
        INSERT INTO seal_profile(code,description) VALUES('P','test');
        INSERT INTO seal_spec(design_id,profile_code,lip_compound,fluid) VALUES(1,'P','M','test oil');
        INSERT INTO requirement(design_id,attribute_id,text_value)
          SELECT 1,attribute_id,CASE code WHEN 'profile' THEN 'P' ELSE 'M' END FROM characteristic WHERE code IN ('profile','material');
        INSERT INTO document(kind,document_number) VALUES('drawing','T'),('declaration','TD'),('report','TR');
        INSERT INTO revision(document_id,version,uri,status,approved_by,approved_at)
          SELECT id,'A',document_number,'released','test',CURRENT_TIMESTAMP FROM document;
        INSERT INTO design_file VALUES(1,1);
        UPDATE template_review SET approved_by='test',approved_at=CURRENT_TIMESTAMP WHERE category_code='seal';
        """)
        for axis,n in [('bore',10),('outer_diameter',20),('height',4)]:
            d.execute("""INSERT INTO requirement(design_id,attribute_id,target,minimum,maximum,unit,method)
              SELECT 1,attribute_id,?,?,?,'mm','test' FROM characteristic WHERE code=?""",(n,n-.1,n+.1,axis))
        d.execute("INSERT INTO seal_callout SELECT 1,attribute_id,1,'1',code FROM characteristic WHERE code IN ('bore','outer_diameter','height')")
        d.execute("INSERT INTO design_release(design_id,approved_by) VALUES(1,'test')")
        packet=deepcopy(TEMPLATE)
        packet.update(operator='test',site='test site')
        packet['formula'].update(local_code='PrivateCode',version='A',family='NBR',grade='Test',
            hardness=80,lower_limit=77,upper_limit=83,method='test',temp_min=-30,temp_max=100,declaration_id=2)
        packet['tests'][0].update(lot='L1',fluid_id='atf',exact_fluid='test oil',test_method='test',
            exposure_c=80,hours=72,initial_hardness=81,final_hardness=78,volume_change_pct=2,report_id=3)
        self.assertEqual(intake(d,packet),intake(d,packet))
        self.assertEqual(d.execute('select count(*) from formula_test').fetchone()[0],1)
        packet['formula']['hardness']=79
        with self.assertRaises(ValueError):
            intake(d,packet)
        d.executescript("""
        INSERT INTO factory(operator_id,site) VALUES(1,'second');
        INSERT INTO supplier_item(supplier_id,order_code) VALUES(1,'test');
        INSERT INTO sourcing(article_id,item_id,factory_id,status) VALUES(1,1,1,'qualified'),(1,1,2,'qualified');
        INSERT INTO quotation(sourcing_id,reference,quoted_on,currency,order_unit,min_qty,pack_multiple,design_id)
          SELECT id,'Q','2026-01-01','USD','unit',1,1,1 FROM sourcing;
        """)
        review="""INSERT INTO formula_review(test_id,design_id,sourcing_id,min_c,max_c,decision,reviewer,basis)
                  VALUES(1,1,?,-20,?,?,'test','test evidence')"""
        for args in [(2,90,'approve'),(1,110,'approve')]:
            with self.assertRaises(sqlite3.IntegrityError):
                d.execute(review,args)
        d.execute(review,(1,90,'approve'))
        d.execute('INSERT INTO quote_formula VALUES(1,1)')
        with self.assertRaises(sqlite3.IntegrityError):
            d.execute('INSERT INTO quote_formula VALUES(2,1)')
        d.execute(review,(1,90,'withdraw'))
        self.assertEqual(d.execute('SELECT current_approval FROM quote_formula_status').fetchone()[0],0)
        with self.assertRaises(sqlite3.IntegrityError):
            d.execute("update factory_formula set version='B'")
        out=Mock()
        materials.export(d,out)
        self.assertNotIn('PrivateCode',out.write_text.call_args.args[0])
