"""Поиск по номерам и просмотр карточек без записи в исходный каталог."""
import re
import secrets
import shutil
import sqlite3
import subprocess
import unittest
from contextlib import closing
from html import unescape
from unittest.mock import patch

import admin
import article_card
import article_numbers


class ArticleCard(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        path=admin.ROOT/('test-access-'+secrets.token_hex(12)+'.sqlite3')
        password=secrets.token_urlsafe()
        admin.initialize(path,'tester',password)
        cls.addClassCleanup(path.unlink)
        cls.app=admin.create_app(path)
        cls.app.testing=True
        cls.client=cls.app.test_client()
        cls.client.get('/login')
        with cls.client.session_transaction() as state:
            csrf=state['csrf']
        cls.client.post('/login',data=dict(login='tester',password=password,csrf=csrf))

    def html(self,path):
        response=self.client.get(path)
        self.assertEqual(response.status_code,200)
        return response.get_data(as_text=True)

    def article(self,code,query=None):
        html=self.html('/catalog?q='+(query or code))
        return unescape(re.search(r'<a href="([^"]+)">'+code+'</a>',html)[1])

    def test_numbers(self):
        for needle,code in [('A2133202300+','SHA2072'),('A+213+320-23-00','SHA2072'),
                            ('OE-A2133202300','SHA2072'),('KRAUF-WAA1324AA','SHS2040'),
                            ('11025-01-2100','SHA2072'),('gs+sha-2072','SHA2072'),
                            ('xlb3024','SHA2072'),('WAA2103','SHS2003'),
                            ('XLB3214','SHA2083'),('YOUKEY+XLB3181','SHA2083')]:
            with self.subTest(q=needle):
                self.assertIn(code,self.html('/catalog?q='+needle))
        for q in ('A2133202300A','37126784378','xlb3181xlb3214'):
            self.assertIn('Артикулы не найдены',self.html('/catalog?q='+q))
        data=self.client.get('/catalog.json?q=A2113200158').json
        self.assertEqual(data,[dict(brand='GS',category='Блоки клапанов',code='AVB0014')])
        multi=self.client.get('/catalog.json?q=A1673200102').json
        self.assertEqual([r['code'] for r in multi],['SHA2062','SHS2109'])
        self.assertIn('Артикулы не найдены',self.html('/catalog?q=A2133202300&category=strut'))
        self.assertIn('Артикулы не найдены',self.html('/catalog?q=A2133202300&car=BMW'))

    def test_article(self):
        path=self.article('SHA2072','A2133202300&category=air_spring')
        overview=self.html(path)
        self.assertIn('Технические характеристики',overview)
        self.assertIn('4,8 кг',overview)
        self.assertIn('href="/catalog?q=A2133202300&amp;category=air_spring"',overview)
        self.assertIn('A2133202300',overview)
        for tab,values in [('oe',['Linyi Tianyi','Catelogue!J129','Кандидат']),
                           ('aftermarket',['11025-01-2100','Miessler Automotive']),
                           ('identifier',['YOUKEY','XLB3024','Z2067','Общий!E244']),
                           ('vehicles',['пока нет связей'])]:
            page=self.html(path+'&tab='+tab)
            for value in values:
                self.assertIn(value,page)
            self.assertNotIn('data/source/',page)
            self.assertNotIn('catalog.json',page)
        self.assertIn('ESCALADE',self.html(self.article('ASC0001')+'&tab=vehicles'))

    def test_overview_never_uses_supplier_photo(self):
        path=self.article('ASC0004')
        with patch('article_photos.preview',return_value='data:image/webp;base64,AAAA') as preview:
            html=self.html(path)
            preview.assert_not_called()
            self.assertNotIn('Фото поставщика',html)
            self.assertNotIn('data:image/webp',html)
            self.assertNotIn('Служебные сведения',html)
            self.assertIn('aria-label="Режим проверки"',html)
            self.assertIn('aria-label="Только подтверждённые"',self.html(path+'&review=1'))
            self.assertIn('data:image/webp;base64,AAAA',self.html(path+'&tab=photos'))
            preview.assert_called_once()

    def test_breadcrumbs_and_filtered_return(self):
        page=self.html(self.article('ASC0002','ASC0002&category=compressor')+'&tab=vehicles')
        trail=page.split('<nav class="breadcrumbs"',1)[1].split('</nav>',1)[0]
        self.assertIn('href="/catalog?q=ASC0002&amp;category=compressor"',trail)
        self.assertIn('Результаты поиска',trail)
        self.assertIn('>ASC0002</a>',trail)
        self.assertIn('aria-current="page">Применяемость',trail)
        with patch('admin.effective',return_value={'catalog.read','category.compressor'}):
            overview=self.html(self.article('ASC0002'))
            self.assertNotIn('Администрирование',overview)
            self.assertNotIn('Управление данными',overview)

    def test_single_summary_and_provider_tables(self):
        from article_vehicles import overview
        path=self.article('ASC0002')
        summary=self.html(path)
        grid=summary.split('<div class="reference-grid">',1)[1]
        self.assertTrue(grid.lstrip().startswith('<div class="refs fit"'))
        self.assertLess(grid.index('class="refs fit"'),grid.index('class="refs oe"'))
        self.assertLess(grid.index('class="refs oe"'),grid.index('class="refs aftermarket"'))
        self.assertIn('.reference-grid>.fit{grid-column:1/-1}',summary)
        self.assertEqual(summary.count('<tr class="car-version"'),80)
        self.assertNotIn('Подобрать',summary)
        tabs=summary.split('class="part-tabs"',1)[1].split('</nav>',1)[0]
        for tab in ('oe','aftermarket'):
            self.assertNotIn('tab='+tab,tabs)
        for tab in ('drawings','photos'):
            self.assertIn('tab='+tab,tabs)
            self.html(path+'&tab='+tab)
        view=self.html(path+'&tab=vehicles')
        self.assertNotIn('Подобрать',view)
        tables=view.split('<table class="versions"')[1:]
        self.assertEqual(len(tables),2)
        for table,provider,count in zip(tables,('ABCP','AutoDoc'),(80,83)):
            self.assertIn(provider,table.split('>',1)[0])
            self.assertEqual(table.count('<tr class="car-version"'),count)
        self.assertEqual(overview({'ABCP':[],'AutoDoc':[dict(brand='GS',model='A')]})[0],'AutoDoc')

    def test_independent_permissions(self):
        path=self.article('SHA2072')
        allowed={'catalog.read','category.air_spring'}
        with patch('admin.effective',return_value=allowed):
            page=self.html(path)
            for hidden in ('XLB3024','11025-01-2100','A2133202300','Применяемость','Коды поставщиков'):
                self.assertNotIn(hidden,page)
            for tab in ('oe','aftermarket','identifier','vehicles','edit'):
                self.assertEqual(self.client.get(path+'&tab='+tab).status_code,403)
            for q in ('A2133202300','11025012100','XLB3024'):
                self.assertIn('Артикулы не найдены',self.html('/catalog?q='+q))
            allowed.update(['cross.read','catalog.export'])
            self.assertNotIn('SHA2072',self.html('/catalog?q=A2133202300'))
            self.assertEqual(self.client.get('/catalog.json?q=A2133202300').json,[])
            self.assertEqual(self.client.get(path+'&review=1').status_code,403)
            allowed.add('cross.oe')
            self.assertIn('SHA2072',self.html('/catalog?q=A2133202300'))
            self.assertIn('A2133202300',self.html(path+'&review=1'))
            self.assertNotIn('11025-01-2100',self.html(path+'&review=1'))
            self.assertEqual(self.client.get('/catalog.json?q=XLB3024').json,[])
            self.assertNotIn('XLB3024',self.html(path))
            allowed.remove('cross.read')
            allowed.add('procurement.suppliers')
            self.assertNotIn('XLB3024',self.html(path))
            allowed.add('cross.propose')
            self.assertIn('XLB3024',self.html(path+'&review=1'))
            self.assertEqual(self.client.get('/catalog.json?q=A2133202300').json,[])
            allowed.remove('category.air_spring')
            allowed.add('category.strut')
            self.assertEqual(self.client.get(path).status_code,404)
            self.assertEqual(self.client.get('/catalog.json?q=XLB3024').json,[])

    def test_summary_before_models_and_oe(self):
        path=self.article('ASC0002')
        rights={'catalog.read','category.compressor','cross.read','category.valve_block'}
        with patch('admin.effective', return_value=rights):
            page=self.html(path)
            for value in ('PR 1BY','Завод и артикул','Коды из заказа','Кузов'):
                self.assertNotIn(value,page)
            rights.add('vehicle.read')
            page=self.html(path)
            parts=['class="summary-grid"', 'class="summary"', '<dt>Бренд', 'GS AVB0002', 'PR 1BY',
                   'C5 (4B) Allroad','class="refs fit"', 'class="refs oe"', 'class="refs aftermarket"']
            offsets=[page.index(text) for text in parts]
            self.assertEqual(offsets,sorted(offsets))
            rights.add('procurement.suppliers')
            path=self.article('ASC0006')
            page=self.html(path)
            self.assertIn('Завод и артикул',page)
            for value in ('TY6024L','KH014B','Linyi Tianyi','YOUKEY'):
                self.assertNotIn(value,page)
            rights.add('cross.propose')
            page=self.html(path+'&review=1')
            self.assertLess(page.index('Завод и артикул'),page.index('Коды из заказа'))
            for value in ('TY6024L','KH014B'):
                self.assertLess(page.index('Коды из заказа'),page.index(value))
                self.assertLess(page.index(value),page.index('class="refs fit"'))
                self.assertNotIn(value,page.split('Коды из заказа')[0])

    def test_site_is_not_the_order_supplier(self):
        with closing(sqlite3.connect(':memory:')) as db:
            db.row_factory=sqlite3.Row
            db.executescript((admin.ROOT/'database/sqlite/schema.sql').read_text(encoding='utf-8-sig'))
            db.executescript("""
                INSERT INTO article(id,brand,code,category) VALUES(1,'GS','A','Стойки'),(2,'GS','B','Стойки');
                INSERT INTO organization(id,name) VALUES(1,'Поставщик'),(2,'Изготовитель');
                INSERT INTO factory(id,operator_id,site) VALUES(1,2,'Цех 1'),(2,2,'Цех 2'),(3,2,'Цех 3');
                INSERT INTO supplier_item(id,supplier_id,order_code) VALUES(1,1,'ORD');
                INSERT INTO source(id,origin) VALUES(1,'Factory order'),(2,'GS edit');
                INSERT INTO claim(id,article_id,kind,label,value) VALUES
                    (1,1,'identifier','Поставщик','ORD'),(2,1,'application','Factory application','Только ADS'),
                    (3,1,'application','Chassis','Другой кузов'),(4,1,'application','Примечание','Текст');
                INSERT INTO sourcing(article_id,item_id,factory_id,identifier_claim,manufacturer_code,status) VALUES
                    (1,1,1,1,'F-01','qualified'),(1,1,2,1,NULL,'qualified'),(1,1,3,1,'F-03','blocked'),
                    (2,1,1,1,'F-04','qualified');
                INSERT INTO evidence(claim_id,source_id) VALUES(1,1),(2,2),(3,1),(4,2);
                INSERT INTO review(claim_id,status,reviewer) VALUES
                    (2,'confirmed','тест'),(3,'confirmed','тест'),(4,'confirmed','тест');
            """)
            self.assertFalse(article_card._factories(db,1))
            self.assertEqual(article_card._application(db,1),[('Тех. применяемость','Только ADS')])
            db.execute("INSERT INTO review(claim_id,status,reviewer) VALUES(1,'confirmed','тест')")
            self.assertFalse(article_card._factories(db,2))
            self.assertEqual([tuple(r) for r in article_card._factories(db,1)],
                             [('Изготовитель','Цех 1','F-01',2),('Изготовитель','Цех 2',None,2)])
            for sql in ("UPDATE evidence SET active=0", "UPDATE claim SET audit_only=1",
                        "INSERT INTO review(claim_id,status,reviewer) VALUES(1,'rejected','тест'),(2,'rejected','тест')"):
                db.execute('SAVEPOINT test')
                db.execute(sql)
                self.assertFalse(article_card._factories(db,1))
                self.assertFalse(article_card._application(db,1))
                db.execute('ROLLBACK TO test')
                db.execute('RELEASE test')

    def test_reference_overview(self):
        path=self.article('ASC0009')
        html=self.html(path)
        for value in ('4L0698007','7L8616007F','P-3298','AUDI Q7',
                      'GS AVB0006','Прямая замена','Технические характеристики'):
            self.assertIn(value,html)
        for value in ('Предложить кросс','Подтвердить кросс','Причина отклонения'):
            self.assertNotIn(value,html)
        for kind in ('oe','aftermarket','vehicles'):
            self.assertIn('class="local-search"',self.html(path+'&tab='+kind))
        self.assertIn('class="local-search"',self.html(path+'&review=1&tab=identifier'))
        permitted={'catalog.read','category.compressor','cross.read'}
        with patch('admin.effective', return_value=permitted):
            self.assertNotIn('GS AVB0006',self.html(path))
            permitted.add('category.valve_block')
            self.assertIn('GS AVB0006',self.html(path))
            permitted.remove('cross.read')
            self.assertNotIn('GS AVB0006',self.html(path))

    @unittest.skipUnless(shutil.which('node'),'Для проверки фильтра браузера нужен Node.js')
    def test_car_filter(self):
        script=(admin.ROOT/'app/templates/card_matches.js').read_text(encoding='utf-8')
        check=subprocess.run(['node','-'],input=script+"""
        const assert=require('node:assert/strict');
        const car={lookup:'JAGUAR',model:'XJ (X350)',variant:'3.0',engines:'AJ-V6',power:'238',
                   start:'2003-05',end:'2009-03'};
        assert(!matchesCar(car,['2.0']));
        assert(!matchesCar(car,['2010']));
        assert(matchesCar(car,['x350','3,0','ajv6','2005']));
        assert(matchesCar(car,['2009']));
        assert(!matchesCar({...car,start:''},['2005']));
        assert(!matchesCar({...car,variant:'13.0'},['3.0']));
        const versions=[{...car,provider:'A',variant:'6.0',start:'2010-02',end:'2015-01'},
                        {...car,provider:'B',variant:'3.0',start:'2006-01',end:''}];
        assert.equal(carPeriod(versions),'2006–…');
        assert.equal(carPeriod(versions.filter(v=>matchesCar(v,['6.0']))),'2010–2015');
        assert.equal(carPeriod([{...car,start:''}]),'');
        assert(matchesCar({...car,features:'полный седан бензин'},['седан','полный']));
        """,text=True,capture_output=True,encoding='utf-8')
        self.assertEqual(check.returncode,0,check.stderr)

    def test_numbers_require_evidence(self):
        with closing(sqlite3.connect(':memory:')) as db:
            db.row_factory=sqlite3.Row
            db.executescript("""
                PRAGMA foreign_keys=ON;
                CREATE TABLE article(id,brand);
                CREATE TABLE article_identity(article_id,public_id);
                CREATE TABLE current_claim(id,article_id,kind,label,value,relationship,status,search_key,audit_only);
                CREATE TABLE evidence(claim_id,source_id,locator,active);
                CREATE TABLE source(id,origin);
                INSERT INTO article VALUES(1,'GS');
                INSERT INTO article_identity VALUES(1,'id');
                INSERT INTO current_claim VALUES(1,1,'oe','','00123','','confirmed','00123',0);
                INSERT INTO evidence VALUES(1,1,'A1',0);
                INSERT INTO source VALUES(1,'Каталог');
            """)
            def search(q):
                return article_numbers.search(db,{'cross.read'},q)
            self.assertFalse(search('00123'))
            db.execute('UPDATE evidence SET active=1')
            self.assertFalse(search('123'))
            self.assertTrue(search('00123'))
            db.execute('UPDATE current_claim SET audit_only=1')
            self.assertFalse(search('00123'))
