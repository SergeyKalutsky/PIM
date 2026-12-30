"""Полный цикл правки в PostgreSQL под временным сотрудником. Транзакция откатывается."""
import json
import os
import secrets
import sqlite3
import unittest
from unittest.mock import patch

import admin
from tests.test_postgres import sandbox, post


@unittest.skipUnless(os.environ.get('PIM_PG_TEST')=='1','Нужен тестовый запуск PostgreSQL')
class ArticleWorkflow(unittest.TestCase):
    def setUp(self):
        context=sandbox(create_owner=False)
        app,pwd,self.db=context.__enter__()
        self.addCleanup(context.__exit__,None,None,None)
        self.login='edit_'+secrets.token_hex(7)
        self.db.execute("INSERT INTO accounts.users(login,name,password) VALUES(%s,%s,%s)",
                        (self.login,'Тест карточки',admin.PASSWORD.hash(pwd)))
        self.rights={'catalog.read','category.air_spring','cross.read','catalog.export'}
        self.grant()
        self.c=app.test_client()
        self.c.get('/login')
        self.assertEqual(post(self.c,'/login',login=self.login,password=pwd).status_code,302)
        self.key=self.db.execute("SELECT public_id FROM catalog.article WHERE code='SHA2072' AND brand='GS'").fetchone()['public_id']
        self.path='/catalog/'+self.key
        self.assertEqual(self.c.get(self.path).status_code,200)

    def grant(self,*codes):
        self.rights.update(codes)
        self.db.execute('UPDATE accounts.users SET reset=0,overrides=%s WHERE login=%s',
                        (json.dumps(dict.fromkeys(self.rights,'allow')),self.login))

    def rev(self):
        return self.db.execute('SELECT rev FROM catalog.article WHERE public_id=%s',(self.key,)).fetchone()['rev']

    def write(self,action,expected=302,**fields):
        fields.setdefault('rev',self.rev())
        response=post(self.c,self.path,action=action,**fields)
        self.assertEqual(response.status_code,expected,action)

    def row(self,value):
        row=self.db.execute('SELECT * FROM catalog.article_number WHERE public_id=%s AND value=%s',
                            (self.key,value)).fetchone()
        return dict(number_id=row['id'],number_rev=row['rev'])

    def test_article_history_scope_and_links(self):
        import re
        from html import unescape
        url=self.path+'?tab=history'
        self.assertEqual(self.c.get(url).status_code,403)
        self.assertNotIn('История карточки',self.c.get(self.path).get_data(as_text=True))
        self.grant('history.read','article.description','article.spec')
        self.assertEqual(self.c.get(url).status_code,403)
        self.grant('admin.access')
        other=self.db.execute("SELECT public_id FROM catalog.article WHERE code='ASC0007' AND brand='GS'").fetchone()['public_id']
        self.assertEqual(self.c.get('/catalog/'+other+'?tab=history').status_code,404)
        self.grant('category.compressor')
        other_url='/catalog/'+other+'?tab=history'
        self.write('save',name='Узел <1>',category='air_spring',card_comment='Первый комментарий')
        self.write('save',name='Узел <2>',category='air_spring',card_comment='')
        self.write('save_specs',spec_mass='4,25',spec_position='rear_right')
        self.write('request_cross',kind='add',brand='Пример',number='TEST-99',comment='Скрытый текст запроса')
        page=self.c.get(self.path+'?q=SHA2072&page=2').get_data(as_text=True)
        link=unescape(re.search('aria-label="История карточки" href="([^"]+)"',page)[1])
        self.assertTrue(link.startswith(self.path+'?'))
        self.assertIn('tab=history',link)
        response=self.c.get(link+'&area=access&key='+other+'&batch=1')
        self.assertEqual(response.status_code,200)
        html=response.get_data(as_text=True)
        for expected in ('История карточки · SHA2072','Узел &lt;1&gt;','Узел &lt;2&gt;',
                         'Первый комментарий','4,25 кг','Сзади справа','Создана задача',
                         self.login,'Пример TEST-99','q=SHA2072','page=2','К обзору артикула'):
            self.assertIn(expected,html)
        for hidden in ('Ключ записи','Сбросить фильтры','Скрытый текст запроса','ASC0007','<1>'):
            self.assertNotIn(hidden,html)
        second=self.c.get(other_url).get_data(as_text=True)
        self.assertIn('История карточки · ASC0007',second)
        self.assertNotIn('Первый комментарий',second)
        self.assertNotIn('TEST-99',second)
        self.assertIn('OE · 7',second)
        self.assertIn('Аналоги · 3',second)
        self.assertNotIn('Удалено',second)
        self.assertIn('Ключ записи',self.c.get('/history').get_data(as_text=True))

    def test_history_without_admin_in_permitted_categories_only(self):
        other=self.db.execute("SELECT public_id FROM catalog.article WHERE code='ASC0007' AND brand='GS'").fetchone()['public_id']
        url='/catalog/'+other+'?tab=history'
        self.rights={'catalog.read','category.air_spring','article.history'}
        self.grant()
        self.assertIn('История карточки',self.c.get(self.path).get_data(as_text=True))
        self.assertEqual(self.c.get(url).status_code,404)
        self.assertEqual(self.c.get('/history').status_code,403)
        self.grant('category.compressor')
        headers={'HX-Request':'true'}
        response=self.c.get(url,headers=headers)
        self.assertEqual(response.status_code,200)
        text=response.get_data(as_text=True)
        self.assertIn('История карточки · ASC0007',text)
        for hidden in ('Добавлен номер','Добавлены номера','Строка заказа','Задача №','<body'):
            self.assertNotIn(hidden,text)
        self.grant('cross.read')
        with_cross=self.c.get(url,headers=headers)
        self.assertNotEqual(response.headers['X-PIM-Scope'],with_cross.headers['X-PIM-Scope'])
        self.assertIn('Добавлены номера',with_cross.get_data(as_text=True))
        self.rights.remove('article.history')
        self.grant()
        self.assertEqual(self.c.get(url,headers=headers).status_code,403)
        self.assertNotIn('История карточки',self.c.get(self.path).get_data(as_text=True))

    def test_supplier_photo_only_on_media_tab_and_in_workspace(self):
        self.grant('cross.propose','procurement.suppliers','category.compressor')
        key=self.db.execute("SELECT public_id FROM catalog.article WHERE code='ASC0006' AND brand='GS'").fetchone()['public_id']
        path='/catalog/'+key
        self.assertNotIn(b'data:image/webp',self.c.get(path).data)
        for url in (path+'?tab=photos','/crosses?code=ASC0006'):
            response=self.c.get(url)
            self.assertEqual(response.status_code,200)
            self.assertIn(b'data:image/webp',response.data)
            self.assertIn('Фото поставщика',response.get_data(as_text=True))

    def test_archive_without_description(self):
        self.rights={'catalog.read','category.air_spring'}
        self.grant()

        def overview():
            response=self.c.get(self.path)
            self.assertEqual(response.status_code,200)
            html=response.get_data(as_text=True)
            self.assertNotIn('Служебные сведения',html)
            self.assertNotIn('Постоянный идентификатор',html)
            return html

        self.assertNotIn('<details class="archive-action">',overview())
        self.write('archive',403)
        self.grant('article.archive')
        self.assertEqual(self.c.get(self.path+'?tab=edit').status_code,403)
        for action,label in (('archive','В архив'),('restore','Вернуть в черновики')):
            html=overview()
            self.assertIn('<details class="archive-action">',html)
            confirmation=html.split('<details class="archive-action">',1)[1].split('</details>',1)[0]
            self.assertIn(f'aria-label="{label}"',confirmation)
            self.assertIn(f'name="action" value="{action}"',confirmation)
            self.assertIn('name="csrf"',confirmation)
            rev=self.rev()
            self.assertIn(f'name="rev" value="{rev}"',confirmation)
            self.write(action)
            self.assertEqual(self.rev(),rev+1)
            self.write(action,409,rev=rev)
        self.assertIn('name="action" value="archive"',overview())

    def test_cross_workflow(self):
        new=dict(article=self.key,brand='Example',number='TEST-005',source='Проверка 005')
        self.assertEqual(self.c.get('/crosses').status_code,403)
        self.assertEqual(post(self.c,'/crosses',rev=self.rev(),**new).status_code,403)
        self.grant('cross.propose')
        self.write('add_cross',400,**new)
        self.assertEqual(self.c.get('/crosses?code=SHA2072').status_code,200)
        rev=self.rev()
        self.assertEqual(post(self.c,'/crosses',rev=rev,**new).status_code,302)
        self.assertEqual(self.rev(),rev+1)
        self.assertEqual(post(self.c,'/crosses',rev=self.rev(),**dict(new,number='TEST 005')).status_code,409)
        identity=self.row(new['number'])
        self.write('approve_cross',403,**identity)
        self.write('reject_cross',403,**identity)
        self.grant('cross.approve')
        self.write('approve_cross',409,rev=rev,**identity)
        self.write('approve_cross',**identity)
        self.write('reject_cross',403,**self.row(new['number']))
        self.grant('cross.reject')
        self.write('reject_cross',409,note='Проверка',**identity)
        self.write('reject_cross',400,**self.row(new['number']))
        self.write('reject_cross',note='Неверная сторона',**self.row(new['number']))
        self.assertEqual(self.c.get('/catalog.json?q=TEST005').json,[])
        self.assertNotIn('Неверная сторона',self.c.get(self.path+'?tab=aftermarket').get_data(as_text=True))
        tab=self.c.get(self.path+'?tab=aftermarket&review=1').get_data(as_text=True)
        self.assertIn('Неверная сторона',tab)
        self.assertIn('Отклонено',tab)
        self.assertNotIn('TEST-005',self.c.get(self.path).get_data(as_text=True))
        self.write('edit_cross',brand='Example',number='TEST-006',source='Проверка 006',**self.row(new['number']))
        self.assertEqual(self.c.get('/catalog.json?q=TEST006').json[0]['code'],'SHA2072')
        updated=self.db.execute("SELECT status,reviewer FROM catalog.article_number WHERE id=%s",
                                (identity['number_id'],)).fetchone()
        self.assertEqual(updated,dict(status='candidate',reviewer=None))
        events=self.db.execute("""SELECT actor,record_key,changes FROM audit.entries
            WHERE entity='article_number' AND actor=%s ORDER BY id""",(self.login,)).fetchall()
        self.assertEqual(len(events),4)
        self.assertTrue(all(e['record_key']['key']==self.key for e in events))
        self.assertNotIn('Неверная сторона',str(events))
        self.assertNotIn('rejected',str(events))
        self.grant('admin.access','history.read')
        timeline=self.c.get(self.path+'?tab=history').get_data(as_text=True)
        self.assertIn('Аналог · Example TEST-005',timeline)
        self.assertIn('Аналог · Example TEST-006',timeline)
        self.assertNotIn('Неверная сторона',timeline)
        self.assertNotIn('Проверка 006',timeline)

    def test_workspace_decisions(self):
        self.grant('cross.propose','cross.oe')

        def act(action, status=302, **values):
            response=post(self.c,'/crosses',article=self.key,rev=self.rev(),action=action,**values)
            self.assertEqual(response.status_code,status,action)

        def ref(value):
            return '{number_id}:{number_rev}'.format(**self.row(value))

        def record(value):
            return self.db.execute("""SELECT status,relationship,note FROM catalog.article_number
                WHERE public_id=%s AND value=%s""",(self.key,value)).fetchone()

        first,second='TEST-OE-31','TEST-OE-32'
        for value in (first,second):
            act('add_oe',brand='DEMO',number=value,source='Проверка рабочего списка')
        act('approve_oe',403,**self.row(first))
        self.grant('cross.approve','cross.reject')
        act('approve_oe',409,**self.row(first))
        stale=ref(second)
        act('assembly_oe',**self.row(second))
        act('direct_oe',409,targets=[ref(first),stale])
        self.assertEqual(record(first)['status'],'candidate')
        act('approve_oe',409,targets=[ref(second),ref(first)])
        self.assertEqual(record(second)['status'],'needs_review')
        act('direct_oe',**self.row(first))
        act('approve_oe',targets=[ref(second),ref(first)],note='Проверка')
        self.assertEqual(record(second)['relationship'],'fits_assembly')
        self.assertEqual(record(first)['status'],'confirmed')
        act('unlink_oe',**self.row(first))
        self.assertEqual(record(first),dict(status='needs_review',relationship='unspecified',note=None))
        act('approve_oe',409,**self.row(first))
        act('reject_oe',400,targets=[ref(second),ref(first)])
        act('reject_oe',targets=[ref(second),ref(first)],note='Замена не подходит')
        self.assertEqual(record(second)['status'],'rejected')
        act('checked',400,checked='2')
        act('checked',checked='1')
        act('notes',notes='Повторная сверка')
        self.assertEqual(self.db.execute("""SELECT checked,notes FROM catalog.cross_progress
            WHERE public_id=%s""",(self.key,)).fetchone(),dict(checked=True,notes='Повторная сверка'))

    def test_reference_statuses(self):
        self.grant('category.compressor','vehicle.read','procurement.suppliers')
        uid=self.db.execute("SELECT public_id FROM catalog.article WHERE code='ASC0006' AND brand='GS'").fetchone()['public_id']
        path='/catalog/'+uid
        self.assertEqual(self.c.get(path+'?review=1').status_code,403)
        for tab in ('overview','oe','aftermarket','identifier','vehicles'):
            html=self.c.get(path+'?tab='+tab).get_data(as_text=True)
            for value in ('4430201871','Кандидат','Требует проверки','На проверке',
                          'Отклонено','Режим проверки','Sheet1!'):
                self.assertNotIn(value,html)
            if tab=='overview':
                self.assertIn('3Y0616006',html)
                self.assertIn('WCW1016SI',html)
                self.assertIn('AUDI A8',html)
        self.assertNotIn('ASC0006',[row['code'] for row in self.c.get('/catalog.json?q=4430201871').json])
        self.assertIn('ASC0006',[row['code'] for row in self.c.get('/catalog.json?q=WCW1016SI').json])
        self.grant('cross.approve')
        self.assertNotIn('4430201871',self.c.get(path).get_data(as_text=True))
        review=self.c.get(path+'?review=1').get_data(as_text=True)
        self.assertIn('4430201871',review)
        self.assertNotIn('Требует проверки',review)
        self.assertNotIn('Кандидат',review)

    def test_card_comment_and_position(self):
        fields=dict(name='',category='air_spring')
        note='Пример <узла>\nПроверить сторону'
        self.write('save',403,**fields,card_comment=note)
        self.grant('article.description','article.spec','article.archive')
        rev=self.rev()
        for value in ('а'*1001,'до\x00после',['первый','второй']):
            self.write('save',400,**fields,card_comment=value)
        self.assertEqual(self.rev(),rev)
        self.write('save',**fields,card_comment=note.replace('\n','\r\n'))
        self.write('save',409,rev=rev,**fields,card_comment='Устарело')
        self.write('save',**fields)
        self.write('save_specs',spec_position='rear_right')
        self.rights.remove('article.description')
        self.grant()
        html=self.c.get(self.path).get_data(as_text=True)
        self.assertNotIn('<узла>',html)
        self.assertNotIn('aria-label="Редактировать"',html)
        self.assertLess(html.index('Сзади справа'),html.index('Пример &lt;узла&gt;'))
        self.assertLess(html.index('Комментарий GS'),html.index('<h2>Технические характеристики'))
        self.assertEqual(html.count('Сзади справа'),1)
        self.assertNotIn('Проверить сторону',self.c.get('/catalog.json?q=SHA2072').get_data(as_text=True))
        self.grant('article.description')
        self.assertIn('aria-label="Редактировать"',self.c.get(self.path).get_data(as_text=True))
        row=self.db.execute("""SELECT changes->'card_comment' AS delta FROM audit.entries
            WHERE actor=%s AND entity='article' AND record_key->>'key'=%s
              AND jsonb_exists(changes,'card_comment')""",(self.login,self.key)).fetchone()
        self.assertEqual(row['delta'][1],note)
        self.write('save',**fields,card_comment='а'*1000)
        self.write('save',**fields,card_comment='  ')
        self.assertIsNone(self.db.execute("SELECT card_comment FROM catalog.article WHERE public_id=%s",
                                        (self.key,)).fetchone()['card_comment'])
        self.write('archive')
        self.write('save',409,**fields,card_comment=note)

    def test_new_card_with_comment(self):
        self.grant('article.create')
        response=post(self.c,'/catalog/new',action='save',code='TEST-'+secrets.token_hex(4),
                      name='',category='air_spring',card_comment='Общее примечание')
        self.assertEqual(response.status_code,302)
        self.assertIn('Общее примечание',self.c.get(response.location).get_data(as_text=True))

    def test_oe_and_specs(self):
        fields=dict(number='DEMO-009',brand='GS',source='Источник для проверки')
        self.write('add_oe',403,**fields)
        self.write('save_specs',403,spec_mass='4,25')
        self.grant('cross.oe','article.spec','article.archive')
        self.write('add_oe',**fields)
        own=self.row(fields['number'])
        self.write('approve_cross',403,**own)
        self.grant('cross.approve')
        self.write('approve_cross',404,**own)
        self.write('edit_oe',**dict(fields,number='DEMO-010'),**own)
        self.assertEqual(self.c.get('/catalog.json?q=DEMO009').json,[])
        self.assertEqual(self.c.get('/catalog.json?q=DEMO010').json[0]['code'],'SHA2072')
        self.write('save_specs',400,spec_mass='-1')
        self.write('save_specs',400,spec_mass='4,25',spec_voltage='12')
        self.write('save_specs',spec_mass='4,25')
        with patch('sqlite3.connect',side_effect=sqlite3.OperationalError()):
            page=self.c.get(self.path).get_data(as_text=True)
            self.assertIn('4,25 кг',page)
            self.assertNotIn('4,8 кг',page)
            self.assertIn('4,8 кг',self.c.get(self.path+'?review=1').get_data(as_text=True))
            self.assertEqual(self.c.get('/catalog.json?q=A2133202300').json[0]['code'],'SHA2072')
        self.write('save_specs',spec_mass='')
        self.assertNotIn('4,25 кг',self.c.get(self.path).get_data(as_text=True))
        self.write('archive')
        self.write('add_oe',409,**fields)
        self.write('save_specs',409,spec_mass='1')

    def test_cross_cannot_move_between_articles(self):
        self.grant('cross.propose','cross.approve','cross.reject')
        other=self.db.execute("""SELECT n.id,n.rev,n.public_id FROM catalog.article_number n
            JOIN catalog.article a USING(public_id) WHERE n.kind='aftermarket'
            AND a.category_code='strut' LIMIT 1""").fetchone()
        self.write('approve_cross',404,number_id=other['id'],number_rev=other['rev'])
        self.assertEqual(post(self.c,'/crosses',article=other['public_id'],rev=1,
                              brand='Test',number='001',source='Тест').status_code,404)
        self.assertEqual(self.c.get('/catalog/'+other['public_id']+'?tab=aftermarket').status_code,404)


@unittest.skipUnless(os.environ.get('PIM_MIGRATION_TEST')=='1','Нужен установщик PostgreSQL')
class ArticleMigration(unittest.TestCase):
    def test_repeat_after_correction(self):
        import pg_article_details
        from pg_store import connection
        with connection('postgres') as db,db.transaction(force_rollback=True):
            db.execute('SELECT pg_advisory_xact_lock(706701)')
            db.execute('SELECT pg_advisory_xact_lock(706702)')
            db.execute("SELECT set_config('pim.actor','Проверка обновления карточки',true)")
            pick=db.execute("""SELECT id,public_id FROM catalog.article_number
                WHERE kind='aftermarket' AND rev=1 ORDER BY id LIMIT 1""").fetchone()
            db.execute("""UPDATE catalog.article_number SET value='TEST-008',search_key='test008',
                          rev=rev+1,note='Проверка отката',status='candidate' WHERE id=%s""",(pick['id'],))
            counts=pg_article_details.migrate(db,admin.ROOT/'data/pim.sqlite3')
            self.assertEqual(counts['article_number'],8989)
            self.assertEqual(counts['spec_observation'],1456)
            row=db.execute('SELECT value,rev FROM catalog.article_number WHERE id=%s',(pick['id'],)).fetchone()
            self.assertEqual(row,dict(value='TEST-008',rev=2))
            event=db.execute("""SELECT a.record_key,a.new_values,h.new_note,h.new_decision
                FROM audit.change_log a JOIN staging.article_number_history h ON h.event_id=a.id
                WHERE h.number_id=%s ORDER BY a.id DESC LIMIT 1""",(pick['id'],)).fetchone()
            self.assertEqual(event['record_key'],pick['public_id'])
            self.assertEqual(event['new_note'],'Проверка отката')
            self.assertEqual(event['new_decision']['status'],'candidate')
            self.assertNotIn('status',event['new_values'])
            self.assertNotIn('Проверка отката',str(event['new_values']))
            for table in ('article_number_history','article_details'):
                self.assertFalse(db.execute("""SELECT has_table_privilege('gs_pim_app',%s,'SELECT') AS permitted""",
                                            ('staging.'+table,)).fetchone()['permitted'])
