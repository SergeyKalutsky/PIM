"""История одной карточки из открытой части журнала PostgreSQL."""
from collections import Counter

import article_numbers
import article_specs


_STATES = {'draft': 'Черновик', 'archived': 'В архиве'}
_NUMBER_TYPES = {'oe': 'Номер OE', 'aftermarket': 'Аналог'}
_RELATIONS = dict(article_numbers.RELATIONS, as_reported='По данным источника', unspecified='Без привязки')


def _diff(changes, fields, labels=None):
    rows = []
    for key, title in fields.items():
        if key in changes:
            names = (labels or {}).get(key, {})
            before, after = changes[key]
            if before in (None,'') and after in (None,''):
                continue
            rows.append((title, names.get(before, before), names.get(after, after)))
    return rows


def _spec(value, row):
    if not value:
        return None
    if row['characteristic'] == 'position':
        return article_specs.POSITIONS.get(value, value)
    if row['value_type'] == 'number':
        unit = article_specs.UNITS.get(row['unit'], row['unit'] or '')
        return (value.replace('.', ',')+' '+unit).rstrip()
    return value


def _timeline(rows):
    events = []
    numbers = {}
    for row in rows:
        entity, changes = row['entity'], row['changes']
        created = row['action']=='INSERT'
        event = dict(stamp=row['stamp'], actor=row['actor'], batch=row['batch'],
                     title='', fields=[], numbers=[], counts=Counter())
        if entity == 'article':
            # При правках дочерних записей меняется только редакция карточки.
            if not changes:
                continue
            fields = {'name':'Название', 'category':'Группа', 'card_comment':'Комментарий GS',
                      'lifecycle':'Состояние', 'order_row':'Строка заказа'}
            if not created:
                fields.update(brand='Бренд', code='Артикул')
            event['fields'] = _diff(changes, fields, {'lifecycle': _STATES})
            if not created and not event['fields']:
                continue
            event['title'] = 'Создана карточка' if created else 'Изменена карточка'
        elif entity == 'article_number':
            # Для решения нужен номер на тот момент. После правок его текущее
            # значение в каталоге может уже отличаться от исторического.
            number = numbers.setdefault(row['number_id'], {})
            for key in row.get('hidden_fields', ()):
                number.pop(key, None)
            for key in ('kind', 'label', 'value'):
                if key in changes:
                    number[key] = changes[key][1]
            kind = number.get('kind')
            label = ' '.join(filter(None, (number.get('label'), number.get('value'))))
            if created:
                # Сначала отбор строго по карточке, затем свёртка одной загрузки.
                if (events and events[-1]['numbers'] and events[-1]['batch']==row['batch']
                        and events[-1]['actor']==row['actor']):
                    event = events.pop()
                event['numbers'].append((_NUMBER_TYPES.get(kind,'Номер'), label))
                event['counts'][kind] += 1
                event['title'] = 'Добавлены номера' if len(event['numbers'])>1 else 'Добавлен номер'
            else:
                event['title'] = ' · '.join(filter(None, (_NUMBER_TYPES.get(kind,'Номер'), label)))
                event['fields'] = _diff(changes, {
                    'label':'Марка', 'value':'Номер', 'relationship':'Вид связи',
                    'decision':'Решение', 'note':'Примечание', 'evidence':'Основание',
                }, {'relationship': _RELATIONS})
        elif entity == 'article_spec':
            if 'value' not in changes or not any(changes['value']):
                continue
            event['title'] = 'Технические характеристики'
            event['fields'] = [(row['spec_name'] or row['characteristic'],
                                *(_spec(value,row) for value in changes['value']))]
        elif entity == 'article_details':
            event['title'] = 'Проверка кроссов'
            event['fields'] = _diff(changes, {'checked':'Проверено', 'notes_changed':'Примечание'},
                                    {'checked':{True:'Да',False:'Нет'}, 'notes_changed':{True:'Изменено'}})
        elif entity == 'cross_task':
            event['title'] = ('Создана задача' if created else 'Закрыта задача')+' № '+row['task_id']
            if created:
                action = 'Добавить аналог' if changes['kind'][1]=='add' else 'Убрать аналог'
                event['fields'] = [(action, None, changes['label'][1]+' '+changes['value'][1])]
        elif entity == 'data_job_item':
            event['title'] = ('Артикул добавлен в задание' if created else 'Проверка в задании')+' № '+row['job_id']
            if not created:
                event['fields'] = _diff(changes, {'done':'Выполнено'}, {'done':{True:'Да',False:'Нет'}})
        events.append(event)
    # При совпадении времени до миллисекунд более поздняя запись идёт первой.
    return sorted(reversed(events), key=lambda event:event['stamp'], reverse=True)


def _scoped_rows(rows, allowed, categories, numbers, jobs):
    """История карточки не даёт прав на закрытые разделы общего журнала."""
    reviewers = article_numbers.review_kinds(allowed)
    confirmed = {str(n['id']):n for kind in _NUMBER_TYPES for n in numbers.get(kind,())
                 if n['confirmed']}
    work = {'cross.read','cross.propose'} <= allowed
    category = None
    kinds = {}
    hidden = {}
    for row in rows:
        entity, changes = row['entity'], row['changes']
        if entity == 'article' and 'category_code' in changes:
            previous, category = changes['category_code']
            if previous and previous not in categories:
                # В старой категории значения до переноса могли быть закрыты.
                continue
        if category not in categories:
            if entity == 'article_number':
                # После возврата карточки нельзя подписывать решение старым
                # номером или показывать значение, правленное в закрытой группе.
                hidden.setdefault(row['number_id'],set()).update({'label','value'} & changes.keys())
                if 'kind' in changes:
                    kinds.pop(row['number_id'],None)
            continue
        if entity == 'article':
            if 'identifier' not in reviewers:
                changes = {k:v for k,v in changes.items() if k!='order_row'}
        elif entity == 'article_spec':
            if row['spec_category'] not in categories:
                continue
        elif entity == 'article_number':
            key = row['number_id']
            if 'kind' in changes:
                kinds[key] = changes['kind'][1]
            if kinds.get(key) not in reviewers:
                # Подтверждение текущего номера не подтверждает прежние значения.
                # Журнал не содержит статуса на момент каждой прошлой правки.
                number = confirmed.get(key)
                if not number or row['action']!='INSERT':
                    continue
                if (changes['label'][1],changes['value'][1]) != (number['brand'],number['value']):
                    continue
            if key in hidden:
                row = dict(row,hidden_fields=hidden.pop(key))
        elif entity == 'data_job_item':
            if row['job_id'] not in jobs:
                continue
        elif not work:
            continue
        yield dict(row,changes=changes)


def load(db, item, allowed, categories, numbers):
    # В общем поиске по журналу проверяются все ключи JSON. Здесь идентификатор
    # должен быть именно ключом артикула, даже при импорте множества позиций.
    rows = db.execute("""
        SELECT e.stamp,e.actor,e.batch,e.entity,e.action,e.changes,
               e.record_key->>'number_id' AS number_id, e.record_key->>'task_id' AS task_id,
               e.record_key->>'job_id' AS job_id, e.record_key->>'characteristic' AS characteristic,
               e.record_key->>'category_code' AS spec_category,
               t.name AS spec_name,t.value_type,t.unit
        FROM audit.entries e
        LEFT JOIN catalog.spec_template t ON e.entity='article_spec'
            AND t.category_code=e.record_key->>'category_code'
            AND t.characteristic=e.record_key->>'characteristic'
        WHERE e.area='pim' AND e.record_key->>'key'=?
          AND e.entity IN ('article','article_number','article_spec','article_details','cross_task','data_job_item')
        ORDER BY e.id
    """, (item['public_id'],))
    if 'history.read' not in allowed:
        jobs = set()
        if {'cross.read','cross.propose'} <= allowed:
            import data_jobs
            jobs = {str(job['id']) for job in data_jobs.pending()}
        rows = _scoped_rows(rows, allowed, categories, numbers, jobs)
    return _timeline(rows)
