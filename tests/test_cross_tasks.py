"""Заявки по кроссам в изолированной транзакции PostgreSQL с откатом."""
import json
import os
import secrets
import unittest

import admin
from tests.test_postgres import sandbox, post


@unittest.skipUnless(os.environ.get('PIM_PG_TEST')=='1','Нужен тестовый запуск PostgreSQL')
class CrossTasks(unittest.TestCase):
    def setUp(self):
        context=sandbox(create_owner=False)
        app,pwd,self.db=context.__enter__()
        self.addCleanup(context.__exit__,None,None,None)
        if not self.db.execute("SELECT to_regclass('catalog.cross_task') AS ready").fetchone()['ready']:
            self.skipTest('Требуется миграция 007 для задач по кроссам')
        self.login='tasks_'+secrets.token_hex(7)
        self.db.execute("SELECT set_config('pim.actor',%s,true)",(self.login,))
        self.db.execute('INSERT INTO accounts.users(login,name,password) VALUES(%s,%s,%s)',
                        (self.login,'Проверка задач',admin.PASSWORD.hash(pwd)))
        self.permissions('category.compressor')
        self.key=self.article('compressor')
        self.path='/catalog/'+self.key
        self.c=app.test_client()
        self.c.get('/login')
        self.assertEqual(post(self.c,'/login',login=self.login,password=pwd).status_code,302)
        self.assertEqual(self.c.get(self.path).status_code,200)

    def permissions(self,*extra):
        rights=dict.fromkeys(('catalog.read','cross.read',*extra),'allow')
        self.db.execute('UPDATE accounts.users SET reset=0,overrides=%s WHERE login=%s',
                        (json.dumps(rights),self.login))

    def article(self,category):
        return self.db.execute("""INSERT INTO catalog.article(brand,code,category,category_code)
            VALUES('GS',%s,%s,%s) RETURNING public_id""",
            ('TEST'+secrets.token_hex(6).upper(),admin.CATEGORIES[category],category)).fetchone()['public_id']

    def number(self,key,status='confirmed',kind='aftermarket'):
        code=secrets.token_hex(6)
        return self.db.execute("""INSERT INTO catalog.article_number(public_id,kind,label,value,search_key,status)
            VALUES(%s,%s,'Марка',%s,%s,%s) RETURNING id,rev,label,value""",
            (key,kind,code,code,status)).fetchone()

    def snapshot(self):
        return [self.db.execute('SELECT * FROM catalog.article WHERE public_id=%s',(self.key,)).fetchone(),
                self.db.execute('SELECT * FROM catalog.article_number WHERE public_id=%s ORDER BY id',
                                (self.key,)).fetchall()]

    def submit(self,expected=302,**fields):
        data=dict(action='request_cross',kind='add',rev=1)
        data.update(fields)
        self.assertEqual(post(self.c,self.path,**data).status_code,expected)

    def task(self):
        rows=self.db.execute('SELECT * FROM catalog.cross_task WHERE public_id=%s',(self.key,)).fetchall()
        self.assertEqual(len(rows),1)
        return rows[0]

    def queue(self,closed=False):
        response=self.c.get('/crosses/tasks'+('?state=closed' if closed else ''))
        self.assertEqual(response.status_code,200)
        return response.get_data(as_text=True)

    def test_application_job_access_resume_and_close(self):
        create=dict(kind='application',title='Проверить автомобили',pick_id=[self.key])
        self.permissions('category.compressor','cross.propose')
        self.assertEqual(post(self.c,'/data/jobs',**create).status_code,403)
        rights=('category.compressor','cross.propose','vehicle.read')
        self.permissions(*rights)
        second=self.article('strut')
        create['pick_id'].append(second)
        self.assertEqual(post(self.c,'/data/jobs',**create).status_code,409)
        self.permissions(*rights,'category.strut')
        before=self.snapshot()
        response=post(self.c,'/data/jobs',**create)
        self.assertEqual(response.status_code,302)
        job=self.db.execute('SELECT id FROM catalog.data_job WHERE created_by=%s',(self.login,)).fetchone()['id']
        path=f'/crosses?job={job}'
        close=f'/data/jobs/{job}/close'
        self.assertIn('panel=vehicles',self.c.get(path).location)
        self.assertIn(create['title'],self.c.get('/crosses').get_data(as_text=True))
        self.permissions(*rights)
        self.assertNotIn(create['title'],self.c.get('/crosses').get_data(as_text=True))
        self.assertEqual(self.c.get(path).status_code,404)
        self.assertEqual(post(self.c,close,result='Закрыто').status_code,404)
        self.permissions(*rights,'category.strut')
        self.assertEqual(post(self.c,close).status_code,400)
        first=self.c.get(path).location
        self.assertEqual(post(self.c,path,article=self.key,rev=1,action='checked',checked='1').status_code,302)
        self.assertNotEqual(first,self.c.get(path).location)
        self.assertEqual(self.snapshot(),before)
        self.assertEqual(post(self.c,close,result='Проверили частично').status_code,302)
        self.assertEqual(self.c.get(path).status_code,404)
        self.assertNotIn(create['title'],self.c.get('/crosses').get_data(as_text=True))

    def test_factory_search_details_and_filters(self):
        self.permissions('category.strut','procurement.suppliers')
        def find(term,**filters):
            page=self.c.get('/factories/1',query_string=dict(book='struts',term=term,**filters))
            self.assertEqual(page.status_code,200)
            return page.get_data(as_text=True)
        for query in ('A238','a-238','Mercedes Cabriolet 2016','YOUKEY Стойки A238'):
            with self.subTest(query=query):
                result=find(query,category='strut',photo='1')
                self.assertIn('Где искать',result)
                self.assertIn('Все поля',result)
                self.assertIn('Позиций · 2<',result)
                self.assertIn('JZQ4011',result)
                self.assertIn('JZQ4012',result)
        for query,code in [('Строка 10','JZQ4011'),('a238 СЛЕВА','JZQ4011'),('Front Right A238','JZQ4012')]:
            result=find(query)
            self.assertIn('Позиций · 1<',result)
            self.assertIn(code,result)
        for query in ('%_','A238 сзади','Без фото'):
            self.assertIn('Позиций не найдено',find(query,photo='1'))
        self.assertIn('Страница 2 из',find('Стойки',page=2))
        self.assertEqual(self.c.get('/factories/1?book=struts&term=A238&category=air_spring').status_code,403)
        self.assertEqual(self.c.get('/factories/1?book=struts&term='+'a'*101).status_code,400)

    def test_factory_column_scope_and_navigation(self):
        import re
        from html import unescape
        from urllib.parse import parse_qs,urlsplit
        scope=('category.strut','procurement.suppliers')
        self.permissions(*scope)

        def find(field,term,book='struts',status=200,**extra):
            page=self.c.get('/factories/2' if book=='parts' else '/factories/1',
                            query_string=dict(book=book,field=field,term=term,**extra))
            self.assertEqual(page.status_code,status)
            return page.get_data(as_text=True)
        page=find('application','211')
        self.assertIn('<mark>211</mark>',page)
        self.assertNotIn('class="code hit"',page)
        self.assertNotIn('value="gs"',page)
        self.assertNotIn('name="linked"',page)
        self.assertIn('class="code hit"',find('oe','211'))
        self.assertIn('Позиций · 2<',find('application','A238'))
        self.assertIn('JZQ4011',find('technical','спереди слева'))
        self.assertIn('Скопировать артикул завода JZQ4012',find('supplier','JZQ4012'))
        for field,term in [('oe','A238'),('application','JZQ4012'),('supplier','A238'),('technical','A238')]:
            self.assertIn('Позиций не найдено',find(field,term))
        find('gs','SHS2090',status=403)
        for value in ('yes','no'):
            find('','',linked=value,status=403)
        find('other','211',status=400)
        find('application','211',linked='bad',status=400)
        self.permissions(*scope,'cross.propose')
        self.assertIn('TYSL4001',find('gs','SHS2090','parts'))
        self.assertIn('Позиций не найдено',find('supplier','TYSL4001','parts',linked='no'))
        page=find('supplier','TYSL4001','parts',category='strut',photo='1',linked='yes')
        link=unescape(re.search('class="factory-gs" href="([^"]+)"',page)[1])
        html=self.c.get(link).get_data(as_text=True)
        back=unescape(re.search('href="([^"]+)">Каталог завода</a>',html)[1])
        self.assertEqual(parse_qs(urlsplit(back).query),
                         dict(book=['parts'],field=['supplier'],category=['strut'],term=['TYSL4001'],
                              page=['1'],photo=['1'],linked=['yes']))
        self.assertIn('TYSL4001',self.c.get(back).get_data(as_text=True))

    def test_folded_numbers_are_searchable(self):
        self.permissions('category.strut','procurement.suppliers','cross.propose')
        prefix='/factories/2?book=parts&term='
        page=self.c.get(prefix+'TYSL4001').get_data(as_text=True)
        header=page.split('<thead>',1)[1].split('</thead>',1)[0]
        columns=['Применяемость','Кроссы OE','Технические данные','Артикул завода','Артикул GS','Фото']
        self.assertEqual(sorted(columns,key=header.index),columns)
        row=page.split('<tbody>',1)[1].split('</tr>',1)[0]
        before,extra=row.split('<details class="more-codes">',1)
        self.assertEqual(before.count('class="code"'),5)
        self.assertIn('Смотреть ещё · 21',extra)
        self.assertIn('A164320581370',extra)
        for term in ('A164320581370','TYSL4001 A164320581370'):
            found=self.c.get(prefix+term).get_data(as_text=True)
            self.assertIn('TYSL4001',found)
            self.assertIn('class="code hit">A164320581370',found.split('<details class="more-codes">',1)[0])

    def test_factories_search_and_protected_photo(self):
        scope=('category.air_spring','procurement.suppliers')
        self.permissions(*scope)
        prefix='/factories/2?book=parts&term='
        self.assertNotIn('SHA2002',self.c.get(prefix+'TY5017').get_data(as_text=True))
        self.assertIn('Позиций не найдено',self.c.get(prefix+'SHA2002').get_data(as_text=True))
        self.permissions(*scope,'cross.propose')
        for value in ('TY-5017','4F0 616 001 J','sha2002'):
            html=self.c.get(prefix+value).get_data(as_text=True)
            self.assertIn('Позиций · 1<',html)
            for expected in ('TY5017','4F0616001J','SHA2002','Строка 494'):
                self.assertTrue(expected in html,expected)
        import re
        url=re.search('src="(/factories/photo/[^"]+)"',html)[1]
        self.assertEqual(self.c.get(url).content_type,'image/webp')
        self.assertEqual(self.c.get(url.replace('/1.webp','/2.webp')).status_code,404)
        self.permissions('category.strut','procurement.suppliers','cross.propose')
        self.assertEqual(self.c.get(url).status_code,404)
        self.assertIn('Позиций не найдено',self.c.get(prefix+'SHA2002').get_data(as_text=True))
        self.permissions('category.air_spring')
        self.assertEqual(self.c.get(url).status_code,403)

    def test_create_close_and_private_audit(self):
        before=self.snapshot()
        comment='<b>Комментарий задачи</b>'
        result='<i>Итог проверки</i>'
        self.submit(brand='Марка',number='NUM-0001',comment=comment)
        task=self.task()
        self.assertEqual((task['kind'],task['label'],task['value'],task['comment']),
                         ('add','Марка','NUM-0001',comment))
        self.assertEqual(task['created_by'],self.login)
        self.assertIsNotNone(task['created_at'])
        self.assertIsNone(task['number_id'])
        self.assertIsNone(task['closed_at'])
        self.assertEqual(self.snapshot(),before)
        close=f"/crosses/tasks/{task['id']}/close"
        self.assertEqual(self.c.get('/crosses/tasks').status_code,403)
        self.assertEqual(post(self.c,close,result=result).status_code,403)
        self.permissions('category.compressor','cross.propose')
        home=self.c.get('/crosses').get_data(as_text=True)
        self.assertIn('NUM-0001',home)
        self.assertIn('class="open-task"',home)
        self.assertNotIn('class="xw"',home)
        html=self.queue()
        self.assertIn('NUM-0001',html)
        self.assertIn('&lt;b&gt;Комментарий задачи&lt;/b&gt;',html)
        self.assertNotIn(comment,html)
        self.assertEqual(self.c.post(close,data={'result':result}).status_code,403)
        self.assertEqual(post(self.c,close,result=result).status_code,302)
        self.assertEqual(post(self.c,close,result='Повтор').status_code,409)
        self.assertNotIn('NUM-0001',self.queue())
        self.assertNotIn('NUM-0001',self.c.get('/crosses').get_data(as_text=True))
        closed=self.queue(closed=True)
        self.assertIn('NUM-0001',closed)
        self.assertIn('&lt;i&gt;Итог проверки&lt;/i&gt;',closed)
        self.assertNotIn(result,closed)
        task=self.task()
        self.assertEqual((task['closed_by'],task['result']),(self.login,result))
        self.assertIsNotNone(task['closed_at'])
        self.assertEqual(self.snapshot(),before)
        events=self.db.execute("""SELECT actor,record_key,area,action,changes FROM audit.entries
            WHERE entity='cross_task' AND record_key->>'key'=%s ORDER BY id""",(self.key,)).fetchall()
        self.assertEqual([e['action'] for e in events],['INSERT','UPDATE'])
        for event in events:
            self.assertEqual((event['actor'],event['area']),(self.login,'pim'))
            for field in ('comment','result'):
                self.assertNotIn(field,event['changes'])
        self.assertNotIn(comment,str(events))
        self.assertNotIn(result,str(events))

    def test_request_removal_checks_exact_link(self):
        row=self.number(self.key)
        for invalid in [self.number(self.article('compressor')),self.number(self.key,'candidate'),
                        self.number(self.key,kind='oe')]:
            self.submit(404,kind='remove',target=f"{invalid['id']}:{invalid['rev']}")
        self.submit(400,kind='remove',target='неверный формат')
        self.submit(409,kind='remove',target=f"{row['id']}:{row['rev']+1}")
        before=self.snapshot()
        self.submit(kind='remove',target=f"{row['id']}:{row['rev']}")
        task=self.task()
        self.assertEqual((task['kind'],task['number_id'],task['number_rev']),('remove',row['id'],row['rev']))
        self.assertEqual((task['label'],task['value']),(row['label'],row['value']))
        self.permissions('category.compressor','cross.propose')
        self.assertEqual(post(self.c,f"/crosses/tasks/{task['id']}/close",result='Проверено').status_code,302)
        self.assertEqual(self.snapshot(),before)

    def test_scope_and_validation(self):
        fields=dict(brand='Марка',number='HIDDEN-88')
        self.submit(409,rev=2,**fields)
        self.submit(400,kind='other',**fields)
        self.submit(400,comment='а'*1001,**fields)
        self.submit(400,brand='',number='123')
        self.submit(400,brand='Марка',number='---')
        self.submit(**fields)
        close=f"/crosses/tasks/{self.task()['id']}/close"
        self.permissions('category.strut','cross.propose')
        self.submit(404,**fields)
        self.assertNotIn('HIDDEN-88',self.queue())
        self.assertEqual(post(self.c,close,result='Нет доступа').status_code,404)
        self.assertIsNone(self.task()['closed_at'])
        self.permissions('category.compressor','cross.propose')
        self.assertIn('HIDDEN-88',self.queue())
        self.db.execute("UPDATE accounts.users SET overrides=%s WHERE login=%s",
                        (json.dumps({'category.compressor':'allow','catalog.read':'allow'}),self.login))
        self.submit(403,**fields)
        self.assertEqual(self.c.get('/crosses/tasks').status_code,403)
