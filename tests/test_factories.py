"""Проверки справочника организаций на синтетическом снимке SQLite в памяти."""
import sqlite3
import unittest
from pathlib import Path
from unittest.mock import patch

from flask import Flask, abort, g, render_template

import factories
import factory_catalog
import factory_images


class Search(unittest.TestCase):
    def test_highlight_escapes_data_and_limits_columns(self):
        from markupsafe import escape
        show=factory_catalog._highlight(factory_catalog._keywords('W-211 <test>'),'application')
        self.assertEqual(str(show('<i>w211 <test></i>','application')),
                         '&lt;i&gt;<mark>w211</mark> &lt;<mark>test</mark>&gt;&lt;/i&gt;')
        self.assertEqual(str(show('W 211','application')),'<mark>W 211</mark>')
        self.assertEqual(escape(show('<b>W211</b>','technical')),'&lt;b&gt;W211&lt;/b&gt;')
        self.assertEqual(factory_catalog._keywords('A 164 320 58 1370','oe'),['a164320581370'])

    def test_keywords(self):
        for term,expected in [('A-238 Слева',['a238','слева']), ('4F0 616 001 J',['4f0616001j']),
                              ('Q7 3.0',['q7','30']),('BMW X5 3,0',['bmw','x5','30']),
                              ('A238 2016',['a238','2016']),('%_ --',[])]:
            with self.subTest(term=term):
                self.assertEqual(factory_catalog._keywords(term),expected)


class ImageReferences(unittest.TestCase):
    def test_missing_and_duplicate_targets(self):
        from xml.etree.ElementTree import fromstring
        for rels in ('<Relationship Id="r1"/>',
                     '<Relationship Id="r1" Target="a"/><Relationship Id="r1" Target="b"/>'):
            with patch.object(factory_images,'_xml',return_value=fromstring('<r>'+rels+'</r>')):
                with self.assertRaises(ValueError):
                    factory_images._links(None,'xl/drawings/drawing1.xml')
        with self.assertRaises(ValueError):
            factory_images._resolve({'r1':'image.png'},fromstring('<blip/>'),'embed')


class Directory(unittest.TestCase):
    def setUp(self):
        connect = sqlite3.connect
        uri = 'file:directory_test?mode=memory&cache=shared'
        db = self.db = connect(uri,uri=True)
        db.row_factory = sqlite3.Row
        self.addCleanup(db.close)
        db.executescript("""
            PRAGMA foreign_keys=ON;
            CREATE TABLE organization(id,name,country,legal_name);
            CREATE TABLE factory(id,operator_id,site,country,quality_notes);
            CREATE TABLE supplier_item(id,supplier_id,order_code);
            CREATE TABLE sourcing(id,item_id,article_id,identifier_claim,status,factory_id,manufacturer_code);
            CREATE TABLE article(id,brand,code,category_code,lifecycle);
            CREATE TABLE article_identity(article_id,public_id);
            CREATE TABLE current_claim(id,article_id,label,value,kind,status,audit_only);
            CREATE TABLE evidence(claim_id,active,source_id);
            CREATE TABLE source(id,origin,location);
            INSERT INTO organization VALUES(1,'YOUKEY',NULL,NULL),(2,'Оператор',NULL,NULL);
            INSERT INTO factory VALUES(1,2,'Место 1','Россия','Закрытая заметка');
            INSERT INTO source VALUES(1,'YOUKEY','data/source/YOUKEY product catalogue-Air Compressor1.xls'),
                (2,'YOUKEY','private/Quotation.xlsx'),(3,'YOUKEY','private/Заказ.xlsx'),
                (4,'YOUKEY','data/source/YOUKEY product catalogue-Air Spring1.xls'),
                (5,'YOUKEY','data/source/new/Air Comprerssor Catalogue-Youkey.xlsx'),
                (6,'Другой','data/source/YOUKEY product catalogue-Air Compressor1.xls'),
                (7,'YOUKEY','private/YOUKEY product catalogue-Air Compressor1.xls');
            INSERT INTO article VALUES(1,'GS','ASC0006','compressor','draft'),
                (2,'GS','SHA001','air_spring','draft');
            INSERT INTO article_identity VALUES(1,'first'),(2,'other');
            INSERT INTO supplier_item VALUES(1,1,'KH014B'),(2,1,'K2');
            INSERT INTO current_claim VALUES(1,1,'YOUKEY','KH014B','identifier','candidate',0),
                (2,2,'YOUKEY','K2','identifier','confirmed',0);
            INSERT INTO evidence VALUES(1,1,3),(2,1,3);
            INSERT INTO sourcing VALUES(1,1,1,1,'unverified',NULL,NULL),(2,2,2,2,'qualified',NULL,NULL);
        """)
        self.allowed = {'catalog.read','procurement.suppliers'}
        self.scope = ['compressor']
        app = Flask('directory_test',template_folder=str(Path(factories.__file__).parent/'templates'))
        app.testing = True

        @app.before_request
        def context():
            g.allowed = self.allowed
            g.categories = self.scope

        @app.get('/catalog/<key>')
        def card(key):
            return key

        def require(permission):
            if permission not in self.allowed:
                abort(403)

        self.presentation = {}
        def page(view,**values):
            return render_template('factories.html',**(values | self.presentation)) if view=='factories' else values['message']

        factories.register(app,page,require,{'compressor':'Компрессоры','air_spring':'Баллоны'},Path('unused'))
        self.client = app.test_client()

        def source(path,**kwargs):
            self.assertTrue(path.endswith('?mode=ro'))
            return connect(uri,uri=True)
        self.startPatch = patch.object(factories.sqlite3,'connect',side_effect=source)
        self.startPatch.start()
        self.addCleanup(self.startPatch.stop)

    def html(self,path):
        response = self.client.get('/factories'+path)
        self.assertEqual(response.status_code,200)
        return response.get_data(as_text=True)

    def test_directory_books_and_catalog_navigation(self):
        for path in ('','/1'):
            html=self.html(path)
            self.assertIn('/factories/1?book=compressors-old#factory-results',html)
            for value in ('name="role"', 'Площадки', '0 GS', 'book=all', 'Заводы и поставщики'):
                self.assertNotIn(value,html)
        self.presentation.update(use_pg=True,book_sizes={'compressors-old':91,'compressors-new':0},
                                 allowed=self.allowed)
        self.assertNotIn('book=all',self.html(''))
        self.assertNotIn('book=compressors-old',self.html('/1'))
        self.allowed.add('cross.read')
        for path,label in (('','Поиск по всем каталогам'),('/1','Все каталоги завода')):
            html=self.html(path)
            self.assertIn(label,html)
            self.assertIn(f'href="/factories{path}?book=all"',html)
            self.assertIn('href="/factories/1?book=compressors-old"',html)
            self.assertNotIn('#factory-results',html)
            self.assertIn('91 поз.',html)
            self.assertNotIn('0 поз.',html)
        self.assertIn('href="/factories/1"',self.html(''))

    def test_rights_and_filters(self):
        self.assertEqual(self.client.get('/factories/1?review=1').status_code,403)
        self.assertEqual(self.client.get('/factories?category=air_spring').status_code,403)
        self.assertEqual(self.client.get('/factories/8').status_code,404)
        self.assertEqual(self.client.get('/factories?role=bad').status_code,400)
        self.assertIn('YOUKEY',self.html('?role=supplier'))
        self.assertNotIn('YOUKEY',self.html('?role=operator'))
        self.assertNotIn('YOUKEY',self.html('?term=KH014B'))
        for permission in ('catalog.read','procurement.suppliers'):
            self.allowed.remove(permission)
            self.assertEqual(self.client.get('/factories/1').status_code,403)
            self.allowed.add(permission)
        self.scope.clear()
        self.assertEqual(self.client.get('/factories').status_code,403)

    def test_known_books_and_explicit_review(self):
        self.allowed.add('cross.propose')
        html = self.html('/1')
        self.assertIn('Компрессоры · ранняя книга',html)
        for forbidden in ('KH014B','ASC0006','private','Quotation','Заказ.xlsx','Баллоны','SHA001'):
            self.assertNotIn(forbidden,html)
        self.assertIn('YOUKEY',self.html('?term=kh014b&review=1'))
        checked = self.html('/1?review=1&term=asc0006')
        self.assertIn('KH014B',checked)
        self.assertIn('/catalog/first',checked)
        self.assertNotIn('SHA001',self.html('/1?review=1'))
        self.assertNotIn('Оператор производства',checked)

    def test_verified_site_and_supplier_are_different(self):
        self.db.execute("UPDATE sourcing SET status='qualified',factory_id=1,manufacturer_code='F909' WHERE id=1")
        self.db.commit()
        self.assertNotIn('F909',self.html('/1'))
        self.db.execute("UPDATE current_claim SET status='confirmed' WHERE id=1")
        self.db.commit()
        supplier = self.html('/1')
        operator = self.html('/2')
        self.assertIn('KH014B',supplier)
        self.assertIn('Место 1',operator)
        self.assertIn('F909',operator)
        self.assertIn('ASC0006',operator)
        self.assertNotIn('KH014B',operator)
        self.assertNotIn('Закрытая заметка',operator)

    def test_book_requires_visible_link_and_active_evidence(self):
        self.allowed.add('cross.propose')
        self.db.executescript("""
            INSERT INTO current_claim VALUES(3,1,'Сведения','Скрытая строка','technical','candidate',0);
            INSERT INTO evidence VALUES(3,1,1);
        """)
        path='/1?book=compressors-old'
        self.assertIn('class="factory-book"',self.html('/1'))
        self.assertNotIn('ASC0006',self.html(path))
        html=self.html(path+'&review=1')
        self.assertIn('ASC0006',html)
        for value in ('Скрытая строка','data/source','Compressor1.xls','private'):
            self.assertNotIn(value,html)
        self.assertNotIn('ASC0006',self.html('/1?book=compressors-new&review=1'))
        self.db.executescript("""
            UPDATE sourcing SET status='qualified';
            UPDATE current_claim SET status='confirmed' WHERE id=1;
        """)
        self.assertIn('ASC0006',self.html('/1'))
        self.assertNotIn('ASC0006',self.html(path))
        self.db.execute("UPDATE current_claim SET status='confirmed' WHERE id=3")
        self.db.commit()
        self.assertIn('ASC0006',self.html(path))
        for change in ["UPDATE current_claim SET audit_only=1 WHERE id=3",
                       "UPDATE current_claim SET status='rejected' WHERE id=3",
                       "UPDATE evidence SET active=0 WHERE claim_id=3",
                       "UPDATE evidence SET source_id=6 WHERE claim_id=3",
                       "UPDATE evidence SET source_id=7 WHERE claim_id=3",
                       "UPDATE current_claim SET article_id=2 WHERE id=3"]:
            with self.subTest(change=change):
                self.db.execute('SAVEPOINT book')
                self.db.execute(change)
                company=factories._directory(self.db,{'compressor'})[1]
                company['links']=[dict(public_id='first',category='compressor')]
                factories._book_filter(self.db,company,'compressors-old',True)
                self.assertFalse(company['links'])
                self.db.execute('ROLLBACK TO book')
                self.db.execute('RELEASE book')

    def test_book_outside_allowlist(self):
        for path in ('/1?book=../private','/1?book=springs','/2?book=compressors-old','?book=parts'):
            self.assertEqual(self.client.get('/factories'+path).status_code,404)

    def test_inactive_and_conflicting_sources(self):
        self.allowed.add('cross.propose')
        for sql in ["UPDATE evidence SET active=0", "UPDATE sourcing SET status='blocked'",
                    "UPDATE current_claim SET audit_only=1", "UPDATE current_claim SET status='rejected'",
                    "UPDATE current_claim SET value='Нет соответствия'", "UPDATE article SET lifecycle='archived'"]:
            with self.subTest(sql=sql):
                self.db.execute('SAVEPOINT example')
                self.db.execute(sql)
                entries = factories._directory(self.db,{'compressor'})
                factories._links(self.db,entries,{'compressor'},True,None)
                self.assertFalse(entries[1]['links'])
                self.db.execute('ROLLBACK TO example')
                self.db.execute('RELEASE example')

    def test_live_identity_and_category(self):
        for live in [{},{'first':('ASC0007','compressor')},{'first':('ASC0006','air_spring')},
                     {'other':('ASC0006','compressor')}]:
            entries = factories._directory(self.db,{'compressor'})
            factories._links(self.db,entries,{'compressor'},True,live)
            self.assertFalse(entries[1]['links'])
