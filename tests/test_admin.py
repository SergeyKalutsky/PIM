"""Проверки панели на отдельной временной базе доступа."""
import secrets
import unittest
from contextlib import closing

import admin


class Panel(unittest.TestCase):
    def setUp(self):
        self.path=admin.ROOT/('test-access-'+secrets.token_hex(12)+'.sqlite3')
        self.password=secrets.token_urlsafe()
        admin.initialize(self.path,'chief',self.password)
        self.addCleanup(self.path.unlink)
        self.app=admin.create_app(self.path)
        self.app.testing=True
        self.client=self.app.test_client()
        self.login(self.client,'chief',self.password)
        self.temp=secrets.token_urlsafe()
        self.assertEqual(self.post(self.client,'/new',login='user',name='Сотрудник',temporary=self.temp).status_code,302)
        self.other=self.app.test_client()

    def post(self,client,url,**data):
        with client.session_transaction() as state:
            csrf=state.get('csrf')
        if not csrf:
            client.get('/')
            client.get('/login')
            with client.session_transaction() as state:
                csrf=state['csrf']
        return client.post(url,data=dict(data,csrf=csrf))

    def login(self,client,login,password):
        client.get('/login')
        self.assertEqual(self.post(client,'/login',login=login,password=password).status_code,302)
        client.get('/',follow_redirects=True)

    def enroll(self):
        self.login(self.other,'user',self.temp)
        self.assertEqual(self.other.get('/catalog').location,'/password')
        self.personal=secrets.token_urlsafe()
        self.post(self.other,'/password',password=self.temp,new=self.personal,repeat=self.personal)
        self.login(self.other,'user',self.personal)

    def change(self,**changes):
        with closing(admin.connect(self.path)) as db:
            rev=db.execute('SELECT rev FROM users WHERE id=2').fetchone()[0]
        data=dict.fromkeys(admin.RIGHTS,'inherit')
        data.update(action='access',role='',rev=rev)
        data.update(changes)
        return self.post(self.client,'/user/2',**data)

    def test_scoped_catalog_and_denial(self):
        self.assertEqual(self.change(role=1,**{'category.compressor':'deny','catalog.export':'allow'}).status_code,302)
        self.enroll()
        response=self.other.get('/catalog.json')
        self.assertNotIn('Content-Disposition',response.headers)
        records=response.json
        self.assertTrue(records)
        self.assertFalse(any(row['code']=='ASC0001' for row in records))
        self.assertTrue(all(set(r)=={'brand','code','category'} for r in records))
        for url in ('/roles','/users','/new','/audit','/materials.html','/user/1'):
            self.assertEqual(self.other.get(url).status_code,403)
        self.assertEqual(self.post(self.other,'/roles',title='Тест').status_code,403)
        self.assertEqual(self.change(role=1).status_code,302)
        self.assertEqual(self.other.get('/catalog').location,'/login')
        self.login(self.other,'user',self.personal)
        self.assertEqual(self.other.get('/catalog.json').status_code,403)
        self.assertIn(b'ASC0001',self.other.get('/catalog?q=').data)

    def test_delegation(self):
        self.change(**{'admin.access':'allow','users.create':'allow','users.read':'allow','users.edit':'allow'})
        self.enroll()
        self.assertEqual(self.post(self.other,'/user/1',action='reset',rev=1,temporary=self.temp).status_code,403)
        self.assertEqual(self.post(self.other,'/user/2',action='access',rev=3).status_code,403)
        self.post(self.other,'/new',login='another',name='Другой',temporary=self.temp,owner='1',role=1)
        with closing(admin.connect(self.path)) as db:
            row=db.execute(admin.USER+"WHERE login='another'").fetchone()
            self.assertFalse(admin.effective(row))
            self.assertFalse(row['owner'])

    def test_block_reset_csrf_and_stale(self):
        self.assertEqual(self.client.post('/user/2',data={'action':'toggle','rev':1}).status_code,403)
        self.enroll()
        self.assertEqual(self.change(action='toggle',rev=1).status_code,409)
        self.change(action='toggle')
        self.assertEqual(self.other.get('/').location,'/login')
        self.assertEqual(self.post(self.other,'/login',login='user',password=self.personal).status_code,401)
        self.change(action='toggle')
        self.change(action='reset',temporary=self.temp)
        self.login(self.other,'user',self.temp)
        self.assertEqual(self.other.get('/').location,'/password')
        self.assertNotIn(self.temp.encode(),self.client.get('/audit').data)

    def test_roles(self):
        self.assertEqual(self.client.get('/roles').status_code,200)
        self.assertEqual(self.post(self.client,'/roles',title='Инженер',grant=['page.materials']).status_code,302)
        self.change(role=3)
        self.enroll()
        with self.other.get('/materials.html') as response:
            self.assertEqual(response.status_code,200)
        self.assertEqual(self.other.get('/profiles.html').status_code,403)
        self.post(self.client,'/roles/3',rev=1,title='Инженер',grant=['page.profiles'])
        self.assertEqual(self.other.get('/materials.html').location,'/login')
        self.login(self.other,'user',self.personal)
        self.assertEqual(self.other.get('/materials.html').status_code,403)
        self.assertEqual(self.client.get('/user/2').status_code,200)

    def test_empty_scope_and_log(self):
        self.change(**{'catalog.read':'allow','cross.read':'deny','vehicle.read':'allow'})
        self.enroll()
        self.assertNotIn(b'href="/catalog"',self.other.get('/').data)
        self.assertEqual(self.other.get('/catalog').status_code,403)
        log=self.client.get('/audit').get_data(as_text=True)
        self.assertIn('Явно запрещено: Каталог GS / Искать и просматривать номера OE и кроссы',log)
        self.assertIn('Каталог GS / Искать по автомобилю',log)

    def test_write_history(self):
        self.post(self.client,'/user/2',action='name',name='Новое имя',rev=1)
        url='/history?area=access&entity=users&key=user&field=name&action=UPDATE'
        page=self.client.get(url).get_data(as_text=True)
        for value in ('Сотрудник','Новое имя','chief','/user/2'):
            self.assertIn(value,page)
        self.assertNotIn(self.temp,page)
        self.assertNotIn('$argon2',self.client.get('/history').get_data(as_text=True))
        self.change(**{'admin.access':'allow','audit.read':'allow'})
        self.enroll()
        self.assertEqual(self.other.get('/history').status_code,403)
        self.assertEqual(self.other.get('/audit').status_code,200)

    def test_owner_submenu(self):
        catalog=self.client.get('/catalog').get_data(as_text=True)
        self.assertIn('<details class="admin-menu">',catalog)
        section=catalog.split('<details class="admin-menu">',1)[1].split('</details>',1)[0]
        self.assertIn('Администрирование',section)
        for path in ('/users','/roles','/audit','/history'):
            self.assertIn(f'href="{path}"',section)
            self.assertEqual(catalog.count(f'href="{path}"'),1)
        for path in ('/users','/new','/user/2','/roles/1','/audit','/history'):
            with self.subTest(path=path):
                page=self.client.get(path).get_data(as_text=True)
                self.assertIn('<details class="admin-menu" open>',page)
                self.assertIn('aria-current="page"',page)
        self.assertNotIn('href="/new"',self.client.get('/references').get_data(as_text=True))
        self.assertIn('class="grant-option"',self.client.get('/roles/1').get_data(as_text=True))

    def test_admin_permissions_require_panel_access(self):
        # Отдельные права старой роли сами по себе не делают сотрудника администратором.
        self.change(role=1,**{k:'allow' for k in ('users.read','users.create','users.edit','audit.read','history.read')})
        self.enroll()
        for path in ('/','/catalog','/references','/password'):
            page=self.other.get(path).get_data(as_text=True)
            self.assertNotIn('Администрирование',page)
            self.assertNotIn('<details class="admin-menu"',page)
            for url in ('/users','/new','/roles','/audit','/history'):
                self.assertNotIn(f'href="{url}"',page)
        for url in ('/users','/user/2','/new','/roles','/roles/1','/audit','/history'):
            self.assertEqual(self.other.get(url).status_code,403)
        for url in ('/user/2','/new','/roles','/roles/1'):
            self.assertEqual(self.post(self.other,url).status_code,403)

    def test_delegated_submenu_and_deny(self):
        self.post(self.client,'/roles',title='Аудитор',grant=['admin.access','audit.read'])
        self.change(role=3)
        self.enroll()
        menu=self.other.get('/audit').get_data(as_text=True).split('</nav>',1)[0]
        self.assertIn('<details class="admin-menu" open>',menu)
        self.assertIn('href="/audit"',menu)
        for path in ('/new','/users','/roles','/history'):
            self.assertNotIn(f'href="{path}"',menu)
            self.assertEqual(self.other.get(path).status_code,403)
        self.change(role=3,**{'admin.access':'deny'})
        self.login(self.other,'user',self.personal)
        self.assertNotIn('Администрирование',self.other.get('/').get_data(as_text=True))
        self.assertEqual(self.other.get('/audit').status_code,403)

    def test_catalog_waits_for_search_or_filters(self):
        page=self.client.get('/catalog').get_data(as_text=True)
        self.assertIn('class="rail"',page)
        self.assertEqual(page.count('name="q"'),1)
        for control in ('name="category"','name="state"','Найти','Показать'):
            self.assertIn(control,page)
        for value in ('ASC0001','<table','Артикулы не найдены','rel="next"','catalog.json','Выгрузить','Скачать'):
            self.assertNotIn(value,page)
        page=self.client.get('/catalog?q=&category=&state=').get_data(as_text=True)
        self.assertIn('ASC0001',page)
        self.assertIn('ASC0002',page)
        self.assertNotIn('catalog.json',page)
        self.assertIn('Сбросить',page)
        self.assertIn('rel="next"',page)
        second=self.client.get('/catalog?q=&page=2').get_data(as_text=True)
        self.assertNotIn('ASC0001',second)
        self.assertIn('ASC0026',second)

    def test_catalog_search_and_filters(self):
        self.assertEqual(self.client.get('/users').get_data(as_text=True).count('name="q"'),1)
        page=self.client.get('/catalog?q=asc0001').get_data(as_text=True)
        self.assertIn('ASC0001',page)
        self.assertNotIn('ASC0002',page)
        self.assertIn('role="search"',page)
        self.assertNotIn('role="search"',self.other.get('/login').get_data(as_text=True))
        page=self.client.get('/catalog?q=sh&category=strut&state=unnamed').get_data(as_text=True)
        self.assertIn('SHS2001',page)
        self.assertNotIn('SHA2001',page)
        for arg in ('q=sh','category=strut','state=unnamed'):
            self.assertIn(arg,page)
        empty=self.client.get('/catalog?q=asc0001&state=archived').get_data(as_text=True)
        self.assertIn('Артикулы не найдены',empty)
        self.assertEqual(self.client.get('/catalog?state=bad').status_code,400)
        self.assertEqual(self.client.get('/catalog?category=bad').status_code,403)

    def test_vehicle_search(self):
        query='/catalog?car=mercedes+w211&year=2005&engine=M113967'
        page=self.client.get(query).get_data(as_text=True)
        for code in ('ASC0033','AVB0014','SHS2093','SHS2094'):
            self.assertEqual(page.count(code),1)
        self.assertIn('M 113.967',page)
        self.assertIn('ABCP',page)
        self.assertNotIn('catalog.json',page)
        filtered=self.client.get(query+'&category=strut&state=draft&q=shs2093').get_data(as_text=True)
        self.assertIn('SHS2093',filtered)
        self.assertNotIn('SHS2094',filtered)
        self.assertNotIn('ASC0033',filtered)
        # У ASC0001 есть и более поздние версии Escalade, но уже с другим двигателем.
        for year in (1998,2006,2007):
            page=self.client.get('/catalog?car=Escalade&engine=lo5&year='+str(year)).get_data(as_text=True)
            self.assertEqual('ASC0001' in page,year!=2007)
        self.assertIn('окончание неизвестно',self.client.get(
            '/catalog?car=Jaguar+X351&engine=306dt&year=2017').get_data(as_text=True))
        for arg in ('year=abc','year=9999','car=***','engine=...','car='+'x'*101):
            self.assertEqual(self.client.get('/catalog?'+arg).status_code,400)

    def test_vehicle_engine_boundaries(self):
        # 211.070 в коде кузова и соседние двигатели «35 D,56 D» не должны совпадать.
        for filters in ('car=mercedes+w211&engine=2.1','car=land+rover&engine=d56'):
            self.assertEqual(self.client.get('/catalog.json?'+filters).json,[])
        for motor in ('3.0+TDI','3,0','CJGD'):
            self.assertTrue(self.client.get('/catalog.json?car=audi+q7&engine='+motor).json)

    def test_vehicle_picker(self):
        response=self.client.get('/catalog')
        html=response.get_data(as_text=True)
        for field in ('make','model','variant','vehicle'):
            self.assertIn(f'name="{field}"',html)
        self.assertIn('VOLKSWAGEN',html)
        self.assertNotIn('<table',html)
        self.assertIn("script-src 'nonce-",response.headers['Content-Security-Policy'])
        self.assertNotIn("script-src 'unsafe-inline'",response.headers['Content-Security-Policy'])
        model=dict(make='BMW',model='X5 (E53)')
        options=self.client.get('/catalog/vehicle-options',query_string=model).json
        diesels=[v for v in options if v['variant']=='3.0 d']
        self.assertEqual({v['hp'] for v in diesels},{184,218})
        self.assertFalse(any('public_id' in v or 'code' in v for v in options))
        old=next(v for v in diesels if v['hp']==184)
        filters=dict(model,variant='3.0 d',year='2002',vehicle=old['vehicle'])
        page=self.client.get('/catalog',query_string=filters).get_data(as_text=True)
        self.assertIn('M57 D30 (306D1)',page.split('<tbody>')[1])
        self.assertNotIn('306D2',page.split('<tbody>')[1])
        self.assertEqual(self.client.get('/catalog.json',query_string=dict(filters,year='2005')).json,[])
        self.assertEqual(self.client.get('/catalog.json',query_string=dict(filters,variant='4.4 i')).json,[])
        self.assertEqual(self.client.get('/catalog.json',query_string=dict(filters,make='AUDI')).json,[])
        self.assertEqual(self.client.get('/catalog/vehicle-options?make=BMW').status_code,400)
        for arg in ('model=Q7','make=AUDI&variant=3.0','vehicle=ABCP:1','make=AUDI&car=BMW'):
            self.assertEqual(self.client.get('/catalog?'+arg).status_code,400)
        page=self.client.get('/catalog?make=BMW').get_data(as_text=True)
        self.assertIn('rel="next"',page)
        self.assertIn('make=BMW',page)

    def test_variant_with_trailing_spaces(self):
        model=dict(make='VOLVO',model='XC90 II (256)')
        options=self.client.get('/catalog/vehicle-options',query_string=model).json
        b5=next(v for v in options if v['vehicle']=='ABCP:41876')
        self.assertEqual(b5['variant'],'B5 Mild-Hybrid AWD')
        filters=dict(model,variant=b5['variant'],vehicle=b5['vehicle'])
        self.assertEqual(len(self.client.get('/catalog.json',query_string=filters).json),5)

    def test_vehicle_read_and_category_scope(self):
        grants={'catalog.read':'allow','category.strut':'allow','catalog.export':'allow'}
        self.change(**grants)
        self.enroll()
        self.assertNotIn(b'name="car"',self.other.get('/catalog').data)
        for path in ('/catalog?car=Escalade','/catalog?year=2001','/catalog?engine=lo5','/catalog.json?car=Escalade',
                     '/catalog?make=BMW','/catalog?vehicle=ABCP:123','/catalog/vehicle-options?make=BMW&model=X5'):
            self.assertEqual(self.other.get(path).status_code,403)
        self.change(**grants,**{'vehicle.read':'allow'})
        self.login(self.other,'user',self.personal)
        page=self.other.get('/catalog?car=Escalade&year=2001').get_data(as_text=True)
        self.assertIn('SHS2054',page)
        self.assertNotIn('ASC0001',page)
        self.assertEqual(self.other.get('/catalog?car=Escalade&category=compressor').status_code,403)
        response=self.other.get('/catalog.json?car=Escalade&year=2001')
        self.assertEqual(response.json,[dict(brand='GS',code='SHS2054',category='Стойки')])
        self.assertNotIn('Content-Disposition',response.headers)

    def test_invalid_input(self):
        with self.assertRaises(FileExistsError):
            admin.initialize(self.path,'chief',self.password)
        self.assertEqual(self.change(**{'catalog.read':'yes'}).status_code,400)
        self.assertEqual(self.post(self.client,'/roles',grant=['invalid'],title='Роль').status_code,400)
        self.assertEqual(self.post(self.client,'/new',name='Имя',login='USER',temporary=self.temp).status_code,409)
        self.assertEqual(self.other.get('/users').location,'/login')

