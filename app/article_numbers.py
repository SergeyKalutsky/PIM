"""Прямые связи артикулов GS с номерами, общие для поиска и карточки."""
import re
from collections import defaultdict

TITLES = {'oe':'Номера OE', 'aftermarket':'Кроссы', 'identifier':'Коды поставщиков'}
LABELS = {'oe':'OE', 'aftermarket':'Кросс', 'identifier':'Код заказа'}
STATES = {'confirmed':'Подтверждено', 'candidate':'Кандидат', 'needs_review':'На проверке',
          'rejected':'Отклонено'}
RELATIONS = {'search_alias':'Только для поиска', 'fits_assembly':'Применяется в узле',
             'direct_replacement':'Прямая замена'}
ORIGINS = {'Factory order':'Заказ', 'GS edit':'Правка GS', 'Matched aftermarket':'Подбор по кроссу',
           'Reviewed catalogue':'Проверка каталога', 'Voltage catalog':'Каталог Вольтаж',
           'GM bulletin':'Бюллетень GM'}


def key(text):
    return ''.join(ch for ch in text.casefold() if ch.isalnum())


def kinds(allowed):
    groups=[]
    if 'cross.read' in allowed:
        groups.extend(('oe','aftermarket'))
    if 'procurement.suppliers' in allowed:
        groups.append('identifier')
    return groups


def review_kinds(allowed):
    """Группы с правом проверки, независимо от режима показа карточки."""
    groups=set()
    if 'cross.read' in allowed:
        if 'cross.oe' in allowed:
            groups.add('oe')
        if not {'cross.propose','cross.approve','cross.reject'}.isdisjoint(allowed):
            groups.add('aftermarket')
    if 'procurement.suppliers' in allowed and 'cross.propose' in allowed:
        groups.add('identifier')
    return groups


def _visibility(groups,params):
    # Фильтруем в БД до сопоставления номеров, подсчётов и пагинации.
    if not groups:
        return "status='confirmed'"
    params.extend(sorted(groups))
    return "(status='confirmed' OR kind IN ("+','.join('?' for _ in groups)+'))'


def matches(q,record):
    value=key(record['value'])
    if not value:
        return False
    terms={value}
    if record['brand']:
        terms.add(key(record['brand'])+value)
    if record['kind']=='oe':
        terms.add('oe'+value)
    return key(q) in terms


def _origin(origin,locator):
    source=ORIGINS.get(origin,re.sub(r' (?:catalog|catalogue)$','',origin,flags=re.I))
    return source+' · '+locator if locator else source


def postgres_records(db,allowed,q,public_id=None,*,review=False):
    """Отклонённые записи доступны только при проверке соответствующей группы."""
    if 'cross.read' not in allowed:
        return
    checking=review_kinds(allowed) & {'oe','aftermarket'} if review or public_id is None else set()
    if public_id is not None:
        condition='public_id=?'
        params=[public_id]
    else:
        normalized=key(q)
        if not normalized:
            return
        condition="search_key=ANY(?) AND status<>'rejected'"
        params=[[normalized[pos:] for pos in range(len(normalized))]]
    condition+=' AND '+_visibility(checking,params)
    rows=db.execute("""SELECT id,public_id,kind,label,value,status,relationship,evidence,
                         reviewer,reviewed_at,note,rev
                     FROM catalog.article_number WHERE """+condition+"""
                     ORDER BY CASE status WHEN 'confirmed' THEN 0 WHEN 'needs_review' THEN 1
                         WHEN 'candidate' THEN 2 ELSE 3 END,label,value,id""",params)
    for row in rows:
        private=public_id is not None and row['kind'] in checking
        record=dict(id=row['id'],rev=row['rev'],public_id=row['public_id'],
                    kind=row['kind'],type=LABELS[row['kind']],brand=row['label'],
                    value=row['value'],state=row['status'],confirmed=row['status']=='confirmed',
                    status=STATES[row['status']],relation=RELATIONS.get(row['relationship']),relationship=row['relationship'],
                    sources=[],reviewer=None,reviewed_at=None,note=None)
        if private:
            record.update(sources=list(dict.fromkeys(_origin(e['origin'],e.get('locator')) for e in row['evidence'])),
                          reviewer=row['reviewer'],reviewed_at=row['reviewed_at'],note=row['note'])
        record['matched']=bool(q and matches(q,record))
        if public_id is not None or record['matched']:
            yield record


def _records(db,allowed,*,article_id=None,q='',review=False):
    groups=kinds(allowed)
    if not groups:
        return
    params=list(groups)
    criteria=['c.kind IN ('+','.join('?' for _ in groups)+')']
    checking=review_kinds(allowed) if review or article_id is None else set()
    criteria.append(_visibility(checking,params))
    if article_id is not None:
        criteria.append('c.article_id=?')
        params.append(article_id)
    else:
        # Используем индекс claim_number. Кроме самого номера допускается марка перед ним.
        normalized=key(q)
        tails=[normalized[pos:] for pos in range(len(normalized))]
        if not tails:
            return
        criteria.append('(c.search_key IN ('+','.join('?' for _ in tails)+""")
                        OR (c.kind='identifier' AND c.value LIKE ?))""")
        params.extend([*tails,'%\n%'])
    # Только собственные номера с действующим основанием. Не переносим совпадения
    # от соседних артикулов, узлов, ремкомплектов или из таблицы match_basis.
    rows=db.execute("""
        SELECT i.public_id,c.id,c.kind,c.label,c.value,c.relationship,c.status,
               s.origin,e.locator
        FROM current_claim c JOIN article_identity i ON i.article_id=c.article_id
        JOIN article a ON a.id=c.article_id
        JOIN evidence e ON e.claim_id=c.id AND e.active=1
        JOIN source s ON s.id=e.source_id
        WHERE a.brand='GS' AND c.audit_only=0 AND c.status IN ('confirmed','candidate','needs_review')
          AND """+' AND '.join(criteria)+"""
        ORDER BY CASE c.status WHEN 'confirmed' THEN 0 WHEN 'needs_review' THEN 1 ELSE 2 END,
                 c.label,c.value,c.id,e.source_id""",params)
    records={}
    for row in rows:
        # В пяти ячейках заказа есть по два отдельных кода на разных строках.
        values=row['value'].splitlines() if row['kind']=='identifier' else [row['value']]
        for value in values:
            if row['kind']=='identifier':
                value=value.strip().strip('()（）').strip()
            if not value:
                continue
            brand='Вольтаж' if row['label']=='Вольтаж (order field)' else row['label']
            record=records.setdefault((row['id'],value),dict(
                public_id=row['public_id'],kind=row['kind'],type=LABELS[row['kind']],
                value=value,brand=brand,status=STATES[row['status']],
                confirmed=row['status']=='confirmed',relation=RELATIONS.get(row['relationship']),
                sources=[]))
            # Не передаём сырой документ, адрес файла и служебные поля поставщика.
            if article_id is not None and row['kind'] in checking:
                source=_origin(row['origin'],row['locator'])
                if source not in record['sources']:
                    record['sources'].append(source)
    yield from records.values()


def search(db,allowed,q):
    found=defaultdict(list)
    for record in _records(db,allowed,q=q):
        if matches(q,record):
            found[record['public_id']].append(record)
    return dict(found)


def for_article(db,allowed,article_id,q,*,review=False):
    groups={k:[] for k in kinds(allowed)}
    for record in _records(db,allowed,article_id=article_id,review=review):
        record['matched']=bool(q and matches(q,record))
        groups[record['kind']].append(record)
    for items in groups.values():
        items.sort(key=lambda item:not item['matched'])
    return groups
