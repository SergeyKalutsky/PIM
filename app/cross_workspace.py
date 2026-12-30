"""Подбор аналогов в пределах текущего списка доступных карточек GS."""
from reference_reader import open_source
import sqlite3

from flask import abort, g, redirect, request, url_for

import article_card
import article_numbers
import article_specs
import vehicle_search


GAPS = {'aftermarket': 'Без аналогов', 'oe': 'Без OE', 'pending': 'Ждут проверки'}


def _matches(path, text):
    """Поиск по номерам и автомобилям с теми же правами, что в каталоге."""
    ids = {row['public_id'] for row in article_numbers.postgres_records(g.db, g.allowed, text)}
    if g.allowed.isdisjoint({'vehicle.read', 'procurement.suppliers'}):
        return ids, False
    try:
        with open_source(path,g.db) as src:
            if 'procurement.suppliers' in g.allowed:
                ids.update(article_numbers.search(src, g.allowed & {'procurement.suppliers', 'cross.propose'}, text))
            if 'vehicle.read' in g.allowed and article_numbers.key(text):
                ids.update(vehicle_search.find(src, text, '', ''))
    except sqlite3.Error:
        return ids, True
    return ids, False


def _order_labels(items):
    """Данные заказа помогают выбрать строку. В техкарту они не переносятся."""
    labels={}
    if 'procurement.suppliers' not in g.allowed:
        return labels
    fields=[]
    if 'vehicle.read' in g.allowed:
        fields.append('Factory application')
    if 'article.spec' in g.allowed:
        fields.append('Fitting position')
    if not fields:
        return labels
    for row in g.db.execute("""
        SELECT DISTINCT i.public_id,c.label,trim(c.value) AS value
        FROM reference.article_identity i
        JOIN reference.article a ON a.id=i.article_id
        JOIN catalog.article gs ON gs.public_id=i.public_id AND gs.code=a.code
          AND gs.category_code=a.category_code AND a.brand=gs.brand
        JOIN reference.current_claim c ON c.article_id=i.article_id
        JOIN reference.evidence e ON e.claim_id=c.id AND e.active=1
        JOIN reference.source s ON s.id=e.source_id AND s.origin='Factory order'
        WHERE i.public_id=ANY(?) AND c.label=ANY(?) AND trim(c.value)<>''
        ORDER BY i.public_id,c.label,value
    """,([a['public_id'] for a in items],fields)):
        text=row['value']
        place=row['label']=='Fitting position'
        if place:
            text=article_specs.TEXT['position'].get(text.casefold(),text)
        record=labels.setdefault(row['public_id'],dict(subject=[],place=[]))
        column=record['place' if place else 'subject']
        if text not in column:
            column.append(text)
    return {uid:dict(subject=' / '.join(r['subject']),place=' / '.join(r['place']))
            for uid,r in labels.items()}


def _list(items, filters, matches, labels):
    editors = article_numbers.review_kinds(g.allowed) & {'oe', 'aftermarket'}
    stats = {r['public_id']: r for r in g.db.execute("""
        SELECT public_id, count(*) FILTER (WHERE kind='oe') AS oe,
               count(*) FILTER (WHERE kind='aftermarket') AS aftermarket,
               count(*) FILTER (WHERE status IN ('candidate','needs_review')) AS pending
        FROM catalog.article_number WHERE public_id=ANY(?) AND status<>'rejected'
          AND (status='confirmed' OR kind=ANY(?))
        GROUP BY public_id
    """, ([row['public_id'] for row in items], sorted(editors)))}
    result = []
    text = filters.get('find', '').casefold()
    gap = filters.get('gap')
    for row in items:
        uid = row['public_id']
        progress = g.cross_progress.get(uid, {})
        checked = bool(progress.get('checked'))
        if filters.get('wg') and row['category_code'] != filters['wg']:
            continue
        if filters.get('checked') and checked != (filters['checked']=='1'):
            continue
        order=labels.get(uid,{})
        if text and uid not in matches and not any(text in (value or '').casefold()
                for value in (row['code'],row['name'],*order.values())):
            continue
        counts = stats.get(uid, dict(oe=0, aftermarket=0, pending=0))
        if gap and bool(counts[gap]) != (gap=='pending'):
            continue
        result.append(dict(row, checked=checked, counts=counts, order=order))
    return result


def _section(row):
    if row['state']=='rejected':
        return 'rejected'
    if row['kind']=='oe':
        if row.get('relationship')=='fits_assembly':
            return 'assembly'
        if row.get('relationship')!='direct_replacement':
            return 'unlinked'
    return 'direct'


def render(page, article, drafts, queue, params, pilot_path):
    filters = {k: request.args[k].strip() for k in ('find','wg','gap','checked') if request.args.get(k)}
    if g.get('job'):
        filters['job']=g.job['id']
    if filters.get('wg') and filters['wg'] not in g.categories:
        abort(403)
    if (len(filters.get('find',''))>100 or filters.get('gap','') not in ('',*GAPS)
            or filters.get('checked','') not in ('','0','1')):
        abort(400)
    panel = request.args.get('panel','aftermarket')
    panels = {'aftermarket':'Аналоги','oe':'OE','technical':'Технические'}
    if 'vehicle.read' in g.allowed:
        panels['vehicles']='Применяемость'
    panels.update(assemblies='Узлы',photos='Фото',sources='Источники')
    if panel not in panels:
        abort(403 if panel=='vehicles' else 400)
    items = queue if any(r['public_id']==article['public_id'] for r in queue) else list(drafts.values())
    groups = {r['category_code']:r['category'] for r in items}
    matches, partial = _matches(pilot_path, filters['find']) if filters.get('find') else (set(),False)
    labels = _order_labels(items)
    rows = _list(items, filters, matches, labels)
    position = next((i for i,r in enumerate(rows) if r['public_id']==article['public_id']),None)
    if request.args.get('locate')=='1' and rows and position!=0:
        return redirect(url_for('cross_workflow',code=rows[0]['code'],panel=panel,**filters,**params))
    data = article_card.details(pilot_path,article,filters.get('find',''),g.allowed,g.db,
                                categories=g.categories,review=True,tab='overview',supplier_photo=True)
    numbers, rejected = data['numbers'], data['rejected']
    records = []
    if panel in ('oe','aftermarket'):
        records = [dict(r, section=_section(r)) for r in numbers[panel]+rejected[panel]]
    sources = [(row,source) for values in numbers.values() for row in values for source in row['sources']]
    counts = dict(oe=len(numbers['oe']),aftermarket=len(numbers['aftermarket']),
                  technical=len(data['specs']),assemblies=len(data['assembly']),
                  vehicles=sum(map(len,data['vehicle_tables'].values())),photos=int(bool(data['photo'])),
                  sources=len(sources))

    def link(code=article['code'], tab=panel):
        return url_for('cross_workflow',code=code,panel=tab,**filters,**params)

    card_context=dict(params,from_panel=panel)
    card_context.update({'from_'+k:v for k,v in filters.items()})
    if g.get('article_tasks') and any(str(t['id'])==request.args.get('task') for t in g.article_tasks):
        card_context['from_task']=request.args['task']
    return page('crosses',selected=article,workspace=True,queue=queue,catalog_query=params,
                card_context=card_context,
                ws_link=link,ws_filters=filters,ws_groups=groups,gaps=GAPS,partial=partial,
                rows=rows,total=len(items),position=position,panel=panel,panels=panels,
                progress=g.cross_progress.get(article['public_id'],{}),records=records,
                order=labels.get(article['public_id'],{}),
                counts=counts,sources=sources,**data)
