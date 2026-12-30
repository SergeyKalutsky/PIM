"""Проверка истории карточки без подключения к рабочему журналу."""
import os
import unittest

from article_history import _scoped_rows, _timeline


class ArticleHistory(unittest.TestCase):
    def test_scoped_categories_numbers_and_tasks(self):
        def row(entity,changes,**fields):
            return dict(entity=entity,changes=changes,action='INSERT',**fields)
        def number(key,value,kind='oe'):
            return row('article_number',{'kind':[None,kind],'label':[None,'Код'],'value':[None,value]},
                       number_id=key)
        rows=[
            row('article',{'category_code':[None,'other'],'name':[None,'Прежняя группа']}),
            row('article',{'category_code':['other','strut'],'name':['Прежнее','Новое']}),
            row('article',{'card_comment':[None,'Открытый текст'],'order_row':[None,98]}),
            row('article_spec',{'value':[None,'20']},spec_category='other'),
            number('1','Подтверждён'),number('2','Кандидат'),number('3','Старое значение'),
            number('4','Другой вид','aftermarket'),
            row('cross_task',{}),row('data_job_item',{},job_id='5')]
        visible={'oe':[dict(id=1,brand='Код',value='Подтверждён',confirmed=True),
                       dict(id=3,brand='Код',value='Новое значение',confirmed=True)]}
        allowed={'article.history','catalog.read','cross.read','category.strut'}
        limited=list(_scoped_rows(rows,allowed,['strut'],visible,set()))
        self.assertEqual([r['entity'] for r in limited],['article','article_number'])
        self.assertEqual(limited[1]['number_id'],'1')
        self.assertNotIn('order_row',limited[0]['changes'])
        reviewer=list(_scoped_rows(rows,allowed|{'cross.oe'},['strut'],visible,set()))
        self.assertEqual([r.get('number_id') for r in reviewer],[None,'1','2','3'])

    def test_number_changed_in_hidden_category(self):
        def category(old,new):
            return dict(entity='article',action='UPDATE',actor='Редактор',stamp=1,batch='1',
                        changes={'category_code':[old,new]})
        number=dict(entity='article_number',number_id='1',actor='Редактор',stamp=1,batch='2')
        rows=[category(None,'strut'),
              dict(number,action='INSERT',changes={'kind':[None,'oe'],'label':[None,'GS'],'value':[None,'A1']}),
              category('strut','other'),
              dict(number,action='UPDATE',changes={'value':['A1','B2']}),
              category('other','strut'),
              dict(number,action='UPDATE',changes={'decision':[None,'Изменено']})]
        events=_timeline(_scoped_rows(rows,{'cross.read','cross.oe'},['strut'],{},set()))
        self.assertEqual(events[0]['title'],'Номер OE · GS')
        self.assertEqual(events[1]['numbers'],[('Номер OE','GS A1')])
        self.assertNotIn('B2',str(events))
        self.assertEqual(_timeline(rows)[0]['title'],'Номер OE · GS B2')

    def test_group_only_one_operation_and_actor(self):
        def number(actor,batch,value):
            return dict(entity='article_number',action='INSERT',actor=actor,batch=batch,
                        stamp=1,number_id=value,changes={'kind':[None,'oe'],'value':[None,value]})
        rows=[number('А','1','A1'),number('А','1','A2'),number('Б','1','A3'),number('Б','2','A4')]
        events=_timeline(rows)
        self.assertEqual([e['counts']['oe'] for e in events],[1,1,2])
        self.assertEqual(events[0]['numbers'][0][1],'A4')
        self.assertEqual(events[2]['numbers'],[('Номер OE','A1'),('Номер OE','A2')])

    def test_relation_names(self):
        events=_timeline([dict(entity='article_number',number_id='1',action='UPDATE',actor='Редактор',
                               stamp=1,batch='1',changes={'relationship':['as_reported','unspecified']})])
        self.assertEqual(events[0]['fields'],[('Вид связи','По данным источника','Без привязки')])

    def test_skip_empty_updates_and_show_real_clear(self):
        row=dict(entity='article',action='UPDATE',actor='Редактор',batch='1',stamp=1)
        self.assertEqual(_timeline([dict(row,changes={})]),[])
        new=dict(row,action='INSERT',changes={'name':[None,None], 'category':[None,'Стойки']})
        clear=dict(row,changes={'card_comment':['Было',None]})
        events=_timeline([new,clear])
        self.assertEqual(events[0]['fields'],[('Комментарий GS','Было',None)])
        self.assertEqual(events[1]['fields'],[('Группа',None,'Стойки')])

    def test_job_progress_and_tasks(self):
        row=dict(action='UPDATE',actor='Редактор',batch='2',stamp=2)
        events=_timeline([dict(row,entity='data_job_item',job_id='11',changes={'done':[False,True]}),
                          dict(row,entity='cross_task',task_id='2',changes={'closed_by':[None,'Автор']}),
                          dict(row,entity='article_details',changes={'notes_changed':[None,True]})])
        self.assertIn('Изменено',events[0]['fields'][0])
        self.assertEqual(events[1]['title'],'Закрыта задача № 2')
        self.assertEqual(events[2]['fields'],[('Выполнено','Нет','Да')])


@unittest.skipUnless(os.environ.get('PIM_MIGRATION_TEST')=='1','Нужен изолированный PostgreSQL')
class ArticleHistoryPermission(unittest.TestCase):
    def test_upgrade(self):
        import admin
        import pg_setup
        from pg_store import connection
        with connection('postgres') as db,db.transaction(force_rollback=True):
            db.execute('SELECT pg_advisory_xact_lock(706702)')
            db.execute("SELECT set_config('pim.actor','Проверка',true)")
            db.execute("DELETE FROM accounts.permissions WHERE code='article.history'")
            with db.transaction(force_rollback=True):
                db.execute("""INSERT INTO accounts.roles(title,grants)
                              VALUES('Проверка отложенной роли','["article.history"]')""")
                with self.assertRaisesRegex(ValueError,'article.history'):
                    pg_setup.update_admin_rights(db)
            pg_setup.update_admin_rights(db)
            def right():
                return db.execute("""SELECT section,label,enabled FROM accounts.permissions
                                     WHERE code='article.history'""").fetchone()
            self.assertEqual(right(),dict(section='Карточки GS',label=admin.RIGHTS['article.history'],enabled=True))
            self.assertFalse(pg_setup.assigned(db,'article.history'))
            db.execute("UPDATE accounts.permissions SET enabled=false WHERE code='article.history'")
            last=db.execute("SELECT max(id) AS seq FROM audit.change_log").fetchone()
            pg_setup.update_admin_rights(db)
            self.assertFalse(right()['enabled'])
            self.assertEqual(db.execute("SELECT max(id) AS seq FROM audit.change_log").fetchone(),last)
