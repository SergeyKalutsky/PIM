"""Построчная история записей. Событие фиксируется в транзакции самой записи."""
import getpass
import json
import re
import secrets
import sqlite3
from datetime import date

# Для неизвестных полей сохраняем только факт изменения. Закрытые данные не сериализуем.
VISIBLE = {
    'users': 'id login name owner active role overrides reset rev',
    'roles': 'id title grants rev',
    'article': 'id brand code category name lifecycle order_row category_code',
    'product': 'id engineering_code name',
    'category': 'code parent name name_ru',
    'characteristic': 'code attribute_id description integral positive',
    'attribute': 'id name unit value_type',
    'category_rule': 'category_code characteristic required',
    'requirement': 'design_id attribute_id target minimum maximum unit',
    'claim': 'id article_id kind relationship label audit_only',
    'review': 'id claim_id reviewed_at',
    'fitment': 'article_id vehicle_id source_id restrictions',
    'source_article': 'id system_name external_id reported_brand reported_code source_version article_id',
    'product_link': 'article_id product_id',
    'range_item': 'id brand code',
    'seal_candidate': 'title_id application profile_label suffix id_um od_um od2_um h_um h2_um unit_basis review_reason',
    'profile_reference': 'label edition rev feature description example_gs',
    'material_grade': 'id maker family grade scope temp_min temp_max transient_min transient_max temp_note',
    'grade_hardness': 'grade_id scale nominal tolerance method',
    'seal_fluid': 'id name',
    'grade_fluid': 'grade_id fluid_id rating max_c exposure_c hours volume_change_pct hardness_delta_a note',
    'formula_review': 'id reviewed_at',
    'dimension_candidate': 'title_id axis component magnitude unit characteristic',
    'allowed_value': 'characteristic value',
    'observation_mapping': 'label characteristic',
    'specification': 'id article_id attribute_id numeric_value lower_limit upper_limit revision_id',
    'factory_formula': 'id factory_id',
    'formula_test': 'id formula_id',
    'profile_model': 'label edition rev base backing dust springs external_steel',
    'article_identity': 'article_id public_id',
    'template_review': 'category_code',
    'occurrence': 'file brand code hits',
    'inventory': 'file sheet rows missing_key',
    'description': 'file sheet row_no brand code related_brand related_code',
}
VISIBLE = {table:set(fields.split()) for table,fields in VISIBLE.items()}
HIDDEN = '• скрыто •'
ACTIONS = {'INSERT':'Создание','UPDATE':'Изменение','DELETE':'Удаление'}
SYSTEM = {'change_log','audit'}


def delta(table, fields, action, *values):
    names=fields.split(',')
    visible=VISIBLE.get(table,())
    changes={}
    for i,name in enumerate(names):
        old=None if action=='INSERT' else values[i]
        new=None if action=='DELETE' else values[i+len(names) if action=='UPDATE' else i]
        if action=='UPDATE' and old==new:
            continue
        changes[name]=[old,new] if name in visible else [HIDDEN,HIDDEN]
    return json.dumps(changes,ensure_ascii=False,separators=(',',':'))


def context(db, actor, source):
    if not actor or not source:
        raise ValueError('Укажите автора и источник записи')
    batch=secrets.token_hex(12)
    db.execute('PRAGMA recursive_triggers=ON')
    db.create_function('write_actor',0,lambda:actor)
    db.create_function('write_source',0,lambda:source)
    db.create_function('write_batch',0,lambda:batch)
    db.create_function('write_delta',-1,delta)


def immutable(db, table):
    for action in ('UPDATE','DELETE'):
        db.execute(f"""CREATE TRIGGER IF NOT EXISTS protect_{table}_{action}
          BEFORE {action} ON {table} BEGIN SELECT RAISE(ABORT,'История неизменяема'); END""")
    db.execute(f"""CREATE TRIGGER IF NOT EXISTS protect_{table}_replace BEFORE INSERT ON {table}
      WHEN EXISTS(SELECT 1 FROM {table} WHERE id=NEW.id)
      BEGIN SELECT RAISE(ABORT,'Нельзя заменить событие'); END""")


def track(db,table):
    if not re.fullmatch('[a-zA-Z_][a-zA-Z_0-9]*',table):
        raise ValueError('Недопустимое имя таблицы')
    columns=db.execute(f'PRAGMA main.table_info("{table}")').fetchall()
    fields=[r[1] for r in columns]
    if not fields or not all(re.fullmatch('[a-zA-Z_][a-zA-Z_0-9]*',n) for n in fields):
        raise ValueError('Проверьте поля таблицы '+table)
    keys=[r[1] for r in columns if r[5]]
    if not keys or not set(keys).issubset(VISIBLE.get(table,())):
        if db.execute('SELECT wr FROM pragma_table_list WHERE schema=? AND name=?',('main',table)).fetchone()[0]:
            raise ValueError('Укажите безопасный ключ истории для '+table)
        keys=['rowid']
    if table=='users':
        keys.append('login')
    if table=='article':
        keys.extend(['brand','code'])
    for action in ACTIONS:
        trigger=f'journal_{table}_{action}'
        ref='OLD' if action=='DELETE' else 'NEW'
        key=','.join(f"""'{k}',{ref}."{k}" """ for k in keys)
        refs=['OLD','NEW'] if action=='UPDATE' else [ref]
        args=','.join(f'{r}."{k}"' for r in refs for k in fields)
        definition=f"""CREATE TRIGGER "{trigger}" AFTER {action} ON "{table}"
          BEGIN INSERT INTO change_log(actor,source,batch,entity,action,record_key,changes)
          VALUES(write_actor(),write_source(),write_batch(),'{table}','{action}',json_object({key}),
            write_delta('{table}','{','.join(fields)}','{action}',{args})); END"""
        prior=db.execute("SELECT sql FROM main.sqlite_schema WHERE type='trigger' AND name=?",(trigger,)).fetchone()
        if prior and prior[0]==definition:
            continue
        if prior:
            db.execute(f'DROP TRIGGER "{trigger}"')
        db.execute(definition)


def install(db):
    if not db.in_transaction:
        raise ValueError('Журнал устанавливается внутри транзакции')
    db.execute("""CREATE TABLE IF NOT EXISTS change_log(
      id INTEGER PRIMARY KEY, stamp TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
      actor TEXT NOT NULL, source TEXT NOT NULL, batch TEXT NOT NULL, entity TEXT NOT NULL,
      action TEXT NOT NULL, record_key TEXT NOT NULL, changes TEXT NOT NULL) STRICT""")
    for field in ('entity','actor','batch','stamp'):
        db.execute(f'CREATE INDEX IF NOT EXISTS change_{field} ON change_log({field},id)')
    immutable(db,'change_log')
    db.execute("""CREATE TRIGGER IF NOT EXISTS protect_change_actor BEFORE INSERT ON change_log
        WHEN NEW.actor IS NOT write_actor() OR NEW.source IS NOT write_source() OR NEW.batch IS NOT write_batch()
        BEGIN SELECT RAISE(ABORT,'Неверный автор события'); END""")
    tables=db.execute("SELECT name FROM main.sqlite_schema WHERE type='table' AND name NOT GLOB 'sqlite_*'").fetchall()
    for (name,) in tables:
        if name=='audit':
            immutable(db,name)
        if name not in SYSTEM:
            track(db,name)


def prepare(db, source, sql=''):
    """Подключить журнал до первой записи, в том числе в новые таблицы миграции."""
    context(db,'ОС / '+getpass.getuser(),source)
    db.execute('PRAGMA foreign_keys=ON')
    if not db.in_transaction:
        db.execute('BEGIN IMMEDIATE')
    install(db)
    statement=''
    for line in sql.splitlines(keepends=True):
        statement+=line
        if not sqlite3.complete_statement(statement):
            continue
        db.execute(statement)
        ddl=re.match(r'(CREATE|ALTER)\s+TABLE\s+(\w+)',re.sub(r'(?m)^\s*--.*$', '',statement).strip(),re.I)
        if ddl:
            track(db,ddl[2])
        statement=''
    if statement.strip():
        raise ValueError('Незавершённая команда миграции')

TABLE_NAMES = dict(permissions='Справочник прав', users='Сотрудники',roles='Роли',failures='Ошибки входа',article='Артикулы',
    article_number='Номера OE и кроссы',article_spec='Характеристики артикулов',article_details='Данные карточек',
    cross_task='Задачи по кроссам',
    data_job='Задания по каталогу',data_job_item='Позиции задания',
    product='Изделия',category='Категории',characteristic='Характеристики',attribute='Атрибуты',
    claim='Наблюдения',review='Проверки',fitment='Применяемость',organization='Организации',
    factory='Заводы',factory_formula='Рецептуры',formula_test='Испытания',formula_review='Допуски смесей',
    quotation='Предложения',price_break='Цены',profile_reference='Профили',material_grade='Марки материалов',
    grade_fluid='Совместимость',seal_candidate='Сальники',range_item='Позиции ассортимента',
    range_title='Наименования',inventory='Состав выгрузки',occurrence='Вхождения',description='Описания',
    source='Источники',evidence='Основания',kit_archive='Архив комплектов',match_basis='Основания подбора',
    assembly_pair='Пары узлов',assembly_review='Проверки узлов',vehicle='Автомобили',supplier_item='Позиции поставщика',
    sourcing='Варианты поставки',document='Документы',revision='Редакции',attachment='Вложения',
    specification='Спецификации',vehicle_date_issue='Проверка дат',managed_brand='Бренды',article_identity='Ключи артикулов',
    source_article='Внешние артикулы',identity_review='Сверка артикулов',product_link='Связи изделий',
    design='Конструкции',requirement='Требования',design_file='Файлы конструкции',design_release='Выпуски конструкции',
    allowed_value='Допустимые значения',category_rule='Правила категорий',observation_mapping='Связи наблюдений',
    dimension_candidate='Предполагаемые размеры',template_review='Проверки шаблонов',seal_profile='Профили сальников',
    seal_compound='Смеси',seal_spec='Параметры сальников',seal_callout='Выноски',profile_model='Модели профилей',
    seal_model_review='Проверки моделей',grade_hardness='Твёрдость',seal_fluid='Среды',quote_formula='Смеси в предложениях')
FIELDS = dict(id='Номер',login='Логин',name='Название / имя',owner='Владелец',active='Активен',
    public_id='Ключ карточки',characteristic='Характеристика',decision='Решение',evidence='Основание',note='Комментарий',
    card_comment='Комментарий GS',
    checked='Проверено',notes_changed='Изменено примечание',number_id='Номер связи',number_rev='Редакция связи',
    created_by='Автор',created_at='Дата создания',closed_by='Закрыл',closed_at='Дата закрытия',
    relationship='Вид связи',label='Марка',search_key='Ключ поиска',value='Значение',kind='Тип записи',
    role='Номер роли',overrides='Личные права',reset='Требуется смена пароля',rev='Редакция',nonce='Сеанс',
    password='Пароль',grants='Права роли',title='Название',brand='Бренд',code='Код',category='Категория',
    category_code='Код категории',description='Описание',lifecycle='Состояние',unit='Единица',rowid='Строка',
    version='Версия',stamp='Время',status='Статус',local_code='Код завода',family='Семейство',grade='Марка',
    file='Файл',sheet='Лист',row_no='Номер строки',article_id='Артикул',design_id='Конструкция',
    attribute_id='Атрибут',minimum='Минимум',maximum='Максимум',target='Номинал',text_value='Текст',
    numeric_value='Число',profile_label='Профиль',temp_min='Мин. температура',temp_max='Макс. температура')
SOURCES = {'legacy':'Каталог SQLite','access':'Сотрудники и роли','pim':'Каталог PIM','range':'Импорт'}


def search(db, filters, area):
    clauses,params=[],[]
    def add(clause,value):
        clauses.append(clause)
        params.append(value)
    for field in ('entity','action','batch'):
        if filters.get(field):
            add(field+'=?',filters[field])
    for field in ('actor','source'):
        if filters.get(field):
            add('instr('+field+',?)>0',filters[field])
    if filters.get('key'):
        add('EXISTS(SELECT 1 FROM json_each(record_key) WHERE CAST(value AS TEXT)=?)',filters['key'])
    if filters.get('field'):
        add('EXISTS(SELECT 1 FROM json_each(changes) WHERE key=?)',filters['field'])
    if filters.get('start'):
        add('stamp>=?',date.fromisoformat(filters['start']).isoformat())
    if filters.get('end'):
        add('stamp<=?',date.fromisoformat(filters['end']).isoformat()+'T23:59:59.999Z')
    if filters.get('before'):
        stamp,origin,seq=filters['before'].split('|')
        clauses.append('(stamp,?,id)<(?,?,?)')
        params.extend([area,stamp,origin,int(seq)])
    where=' AND '.join(clauses) or '1'
    rows=db.execute('SELECT * FROM change_log WHERE '+where+' ORDER BY stamp DESC,id DESC LIMIT 51',params)
    results=[]
    for row in rows:
        event=dict(row,area=area)
        event['changes']=json.loads(event['changes'])
        event['record_key']=json.loads(event['record_key'])
        results.append(event)
    return results


def combine(events):
    events.sort(key=lambda e:(e['stamp'],e['area'],e['id']),reverse=True)
    if len(events)<=50:
        return events,None
    last=events[49]
    return events[:50],f"{last['stamp']}|{last['area']}|{last['id']}"


if __name__=='__main__':
    from contextlib import closing
    from pathlib import Path

    for file,version,table in [('pim.sqlite3',8,'article'),('range.sqlite3',0,'inventory')]:
        path=Path(__file__).resolve().parents[1]/'data'/file
        with closing(sqlite3.connect(path.as_uri()+'?mode=rw',uri=True)) as db, db:
            if db.execute('PRAGMA user_version').fetchone()[0]!=version or not db.execute(
                    "SELECT 1 FROM sqlite_schema WHERE type='table' AND name=?",(table,)).fetchone():
                raise ValueError('Неожиданная схема базы '+file)
            prepare(db,'history.py')
            if db.execute('PRAGMA quick_check').fetchall()!=[('ok',)] or db.execute('PRAGMA foreign_key_check').fetchone():
                raise ValueError('Ошибка проверки целостности '+file)
            count=db.execute("SELECT count(*) FROM sqlite_schema WHERE type='trigger' AND name GLOB 'journal_*'").fetchone()[0]
            print(file,'· триггеров истории',count)
