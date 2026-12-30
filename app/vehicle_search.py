"""Подбор по исходным связям пилота. Ключ артикула общий с каталогом PostgreSQL."""
import re
from collections import defaultdict
from datetime import date

from flask import abort


# Объединяем только обозначения одной марки. Названия моделей и версии
# остаются в написании поставщика, а ключ модификации включает источник.
MAKE_SQL="CASE upper(v.make) WHEN 'VW' THEN 'VOLKSWAGEN' ELSE upper(v.make) END"
PICKER_FIELDS=('make','model','variant','vehicle')


def models(db):
    choices=defaultdict(list)
    for row in db.execute(f"""SELECT DISTINCT {MAKE_SQL} AS brand,trim(v.model) AS model FROM vehicle v
                               ORDER BY brand,model"""):
        choices[row['brand']].append(row['model'])
    return dict(choices)


def versions(db,make,model):
    """Справочник выбранной модели. Здесь нет связей с артикулами."""
    if not make or not model or max(len(make),len(model))>100:
        abort(400)
    rows=db.execute(f"""
        SELECT v.provider||':'||v.external_id AS vehicle,trim(v.variant) AS variant,v.engine_codes,v.hp,
               CASE WHEN d.vehicle_id IS NULL THEN v.start_month END AS start_month,
               CASE WHEN d.vehicle_id IS NULL THEN v.end_month END AS end_month
        FROM vehicle v LEFT JOIN vehicle_date_issue d ON d.vehicle_id=v.id
        WHERE {MAKE_SQL}=? AND trim(v.model)=?
        ORDER BY lower(v.variant),v.start_month,v.hp,v.provider,v.external_id
    """,(make,model))
    return [dict(row) for row in rows]


def key(text):
    return re.sub(r'[\W_]+','',text.casefold())


def find(db,car,year,engine,*,make='',model='',variant='',vehicle=''):
    if (model and not make) or (variant and not model) or (vehicle and not variant):
        abort(400)
    if make and (car or engine):
        abort(400)
    # Код кузова может отделяться от марки названием серии. У двигателя
    # сохраняем порядок цифр и букв, но допускаем варианты M 113.967 и M113967.
    words=list(filter(None,map(key,car.split())))
    motor=key(engine)
    if (car and not words) or (engine and not motor):
        abort(400)
    if year and (not re.fullmatch('[0-9]{4}',year) or not 1886<=int(year)<=date.today().year):
        abort(400)

    # Объём 2.1 нельзя сравнивать с цифрами 21 внутри номера кузова (211.070).
    variant_term=''.join(engine.casefold().split()).replace(',','.')
    variant_pattern=re.compile(r'(?<!\d)'+re.escape(variant_term)+r'(?!\d)')
    volume=re.match(r'^\d[.,]\d',engine)

    def matches(make,model,variant,codes):
        brand=key(make)
        if brand in ('vw','volkswagen'):
            brand='vw volkswagen'
        name=brand+' '+key(model)
        if not all(word in name for word in words):
            return False
        if not motor or variant_pattern.search(''.join((variant or '').casefold().split())):
            return True
        if volume:
            return False
        return any(motor in key(code) for code in (codes or '').split(','))

    conditions=["a.brand='GS'"]
    params=[]
    if car or engine:
        # Один алгоритм нормализации для обоих источников и диалектов SQL.
        ids=[r['id'] for r in db.execute('SELECT id,make,model,variant,engine_codes FROM vehicle')
             if matches(r['make'],r['model'],r['variant'],r['engine_codes'])]
        if not ids:
            return {}
        if getattr(db,'postgres',False):
            conditions.append('v.id=ANY(?)')
            params.append(ids)
        else:
            conditions.append('v.id IN ('+','.join('?' for _ in ids)+')')
            params.extend(ids)
    for field,value in ((MAKE_SQL,make),('trim(v.model)',model),('trim(v.variant)',variant)):
        if value:
            conditions.append(field+'=?')
            params.append(value)
    if vehicle:
        provider,_,external_id=vehicle.partition(':')
        if not provider or not external_id:
            abort(400)
        conditions.append('v.provider=? AND v.external_id=?')
        params.extend([provider,external_id])
    if year:
        conditions.append("""v.start_month<=? AND (v.end_month IS NULL OR v.end_month>=?)
                  AND NOT EXISTS(SELECT 1 FROM vehicle_date_issue d WHERE d.vehicle_id=v.id)""")
        params.extend([year+'-12',year+'-01'])
    # Все условия относятся к одной модификации, даже если у артикула их несколько.
    rows=db.execute("""
        SELECT DISTINCT i.public_id,v.make,v.model,v.variant,v.engine_codes,v.start_month,
               v.end_month,v.provider,v.external_id,f.restrictions
        FROM vehicle v JOIN fitment f ON f.vehicle_id=v.id
        JOIN article_identity i ON i.article_id=f.article_id
        JOIN article a ON a.id=f.article_id
        WHERE """+' AND '.join(conditions)+"""
        ORDER BY v.make,v.model,v.variant,v.provider,v.external_id""",params)
    matches_by_article=defaultdict(list)
    for row in rows:
        matches_by_article[row['public_id']].append(row)
    return matches_by_article
