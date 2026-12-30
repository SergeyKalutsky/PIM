"""Данные карточки после проверки прав и категории в актуальном каталоге."""
import sqlite3
from reference_reader import open_source

from flask import abort, g, request, url_for

import article_assembly
import article_history
import article_media
import article_numbers
import article_specs
import article_vehicles
import cross_tasks


APPLICATION_FIELDS={
    'Factory application':'Тех. применяемость',
    'Chassis':'Кузов',
    'Model year':'Модельный год',
    'Supplier application':'По поставщику',
    'Supplier description':'Описание поставщика',
}


def _application(src,article_id):
    """Только подтверждённые описания этой детали с действующей правкой GS."""
    facts={key:[] for key in APPLICATION_FIELDS}
    for row in src.execute("""
        SELECT c.label,c.value FROM current_claim c
        WHERE c.article_id=? AND c.kind='application' AND c.audit_only=0 AND c.status='confirmed'
          AND EXISTS (SELECT 1 FROM evidence e JOIN source s ON s.id=e.source_id
                      WHERE e.claim_id=c.id AND e.active=1 AND s.origin='GS edit')
        ORDER BY c.id""",(article_id,)):
        values=facts.get(row['label'])
        value=row['value'].strip()
        if values is not None and value and value not in values:
            values.append(value)
    return [(APPLICATION_FIELDS[key],value) for key,values in facts.items() for value in values]


def _factories(src,article_id):
    """Код заказа принадлежит поставщику. Заводской код берём только из аттестованной связи."""
    return src.execute("""
        SELECT DISTINCT operator.name AS company,f.site,trim(s.manufacturer_code) AS code,f.operator_id
        FROM sourcing s JOIN factory f ON f.id=s.factory_id
        JOIN organization operator ON operator.id=f.operator_id
        JOIN supplier_item si ON si.id=s.item_id JOIN organization supplier ON supplier.id=si.supplier_id
        JOIN current_claim c ON c.id=s.identifier_claim AND c.article_id=s.article_id
        WHERE s.article_id=? AND s.status='qualified' AND c.kind='identifier'
          AND c.status='confirmed' AND c.audit_only=0 AND c.label=supplier.name AND c.value=si.order_code
          AND EXISTS (SELECT 1 FROM evidence e WHERE e.claim_id=c.id AND e.active=1)
        ORDER BY company,f.site,code""",(article_id,)).fetchall()


def details(pilot,item,q,allowed,db=None,*,categories=(),review=False,tab='overview',supplier_photo=False):
    data=dict(numbers={kind:[] for kind in article_numbers.kinds(allowed)},specs=[],
              vehicle_tables={},drawings=[],assembly=[],factories=[],application=[],
              main_photo=None,photo=None,source_state='missing',
              rejected={'oe':[],'aftermarket':[]})
    confirmed_only=not ('article.spec' in allowed and (review or tab=='specs'))
    legacy=allowed
    if db is not None:
        data['specs']=article_specs.load_postgres(db,item,confirmed_only=confirmed_only)
        for record in article_numbers.postgres_records(db,allowed,q,item['public_id'],review=review):
            target='rejected' if record['state']=='rejected' else 'numbers'
            data[target][record['kind']].append(record)
        for records in data['numbers'].values():
            records.sort(key=lambda r:not r['matched'])
        # Коды заказа, применяемость и состав узла берём из схемы reference.
        legacy=allowed & {'procurement.suppliers','vehicle.read','cross.propose'}
        data['source_state']='ready'
        if not legacy and 'cross.read' not in allowed and tab not in ('overview','photos','drawings'):
            return data
    try:
        with open_source(pilot,db) as src:
            source=src.execute("""SELECT a.id,a.category_code FROM article_identity i
                JOIN article a ON a.id=i.article_id
                WHERE i.public_id=? AND a.brand='GS' AND a.code=?""",
                (item['public_id'],item['code'])).fetchone()
            if source:
                article_id=source['id']
                data['numbers'].update(article_numbers.for_article(src,legacy,article_id,q,review=review))
                if tab in ('photos','drawings'):
                    data.update(article_media.load(src,article_id,item,tab))
                elif supplier_photo:
                    data.update(article_media.load(src,article_id,item,'photos'))
                if tab=='overview':
                    if source['category_code']==item['category_code']:
                        if 'vehicle.read' in allowed:
                            data['application']=_application(src,article_id)
                        if 'procurement.suppliers' in allowed:
                            data['factories']=_factories(src,article_id)
                if db is None:
                    data['source_state']='ready' if source['category_code']==item['category_code'] else 'changed'
                    data['specs']=article_specs.load_specs(src,article_id,item['category_code'],confirmed_only=confirmed_only)
                if 'vehicle.read' in allowed and tab in ('overview','vehicles'):
                    data['vehicle_tables']=article_vehicles.load(src,article_id)
                if 'cross.read' in allowed and tab=='overview':
                    data['assembly']=article_assembly.related(src,article_id,db,categories)
    except sqlite3.Error:
        data['source_state']='offline'
    return data


def render(page,pilot,item,choices,params,*,writable):
    q=params.get('q','')
    tab=request.args.get('tab','overview')
    can_history=writable and not g.allowed.isdisjoint({'article.history','history.read'})
    if tab=='history' and not can_history:
        abort(403)
    review_kinds=article_numbers.review_kinds(g.allowed)
    can_review=bool(review_kinds or 'article.spec' in g.allowed)
    review=request.args.get('review')=='1'
    if review and not can_review:
        abort(403)
    data=details(pilot,item,q,g.allowed,g.db if writable else None,categories=choices,
                 review=review,tab=tab)
    tabs={'overview':'Обзор'}
    counts={k:len(items) for k,items in data['numbers'].items()}
    if 'vehicle.read' in g.allowed:
        tabs['vehicles']='Применяемость'
    tabs.update(drawings='Чертежи',photos='Фото завода')
    tabs.update({k:article_numbers.TITLES[k] for k in data['numbers']})
    if 'aftermarket' in tabs:
        tabs['aftermarket']='Аналоги'
    if tab=='history':
        tabs['history']='История'
        data['timeline']=article_history.load(g.db,item,g.allowed,choices,data['numbers'])
    editable=writable and 'article.description' in g.allowed and item['lifecycle']=='draft'
    can_specs=writable and 'article.spec' in g.allowed and item['lifecycle']=='draft'
    if tab not in tabs and not (tab=='edit' and editable or tab=='specs' and can_specs):
        abort(403)
    urls={k:url_for('card',key=item['public_id'],tab=k,review=1 if review else None,**params)
          for k in [*tabs,'edit','specs','history']}
    switch_tab='overview' if tab in ('oe','aftermarket') and review else tab
    switch=url_for('card',key=item['public_id'],tab=switch_tab,review=None if review else 1,**params)
    # В обзоре объединяем только номера с одной маркой, статусом и типом связи.
    # Совпадение с запросом поднимается вверх до объединения.
    groups={}
    if tab=='overview':
        if writable and 'cross.read' in g.allowed and item['lifecycle']=='draft' and cross_tasks.available():
            data['my_tasks']=cross_tasks.mine(item['public_id'])
            data['task_targets']=[r for r in data['numbers']['aftermarket'] if r['confirmed']]
        data['car_source'],data['cars']=article_vehicles.overview(data['vehicle_tables'])
        data['position']=next((f for f in data['specs'] if f['code']=='position'),None)
        data['technical']=[f for f in data['specs'] if f['code']!='position'
                           and (f.get('value') or f['observations'])]
        for kind,records in data['numbers'].items():
            groups[kind]={}
            for record in records:
                group=(record['brand'],record['status'],record['confirmed'],record['relation'])
                groups[kind].setdefault(group,[]).append(record)
    return page('card',item=item,choices=choices,q=q,tab=tab,editable=editable,writable=writable,can_specs=can_specs,
                number_groups=groups,can_review=can_review,can_history=can_history,review=review,switch=switch,
                manage_numbers=writable and review and tab in review_kinds,
                number_editors=review_kinds if writable and review else set(),
                back=url_for('catalog',**params),catalog_query=params,tabs=tabs,counts=counts,urls=urls,**data)
