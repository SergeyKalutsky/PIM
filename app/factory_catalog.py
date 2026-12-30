"""Чтение строк конкретного выпуска завода. Коды из заказа не подтверждают аналог."""
from hashlib import sha256
import json
import re
from flask import abort, g, request, Response
from markupsafe import Markup, escape

import article_numbers
import article_specs

EXTRA = {'shock_absorber':'Амортизаторы','height_sensor':'Датчики высоты'}
ORDER=' ORDER BY r.book,r.sheet,r.row_no,r.id'
SEARCH_FIELDS={
    '':('Все поля','Марка, модель, кузов или номер'),
    'application':('Применяемость','Марка, модель, кузов или год'),
    'oe':('Кроссы OE','Оригинальный номер или его часть'),
    'technical':('Технические данные','Группа, место установки или исполнение'),
    'supplier':('Артикул завода','Заводской номер или его часть'),
    'gs':('Артикул GS','Артикул GS или его часть'),
}


def groups(categories):
    result={k:v for k,v in categories.items() if k in g.categories}
    # У заказных групп пока нет отдельных прав. Доступ к ним только при
    # полном охвате категорий, включая при прямом запросе изображения.
    if len(result)==len(categories):
        result.update(EXTRA)
    return result


def sizes(categories):
    if not g.db.execute("SELECT to_regclass('catalog.factory_row') AS ready").fetchone()['ready']:
        return {}
    return {row['book']:row['n'] for row in g.db.execute("""
        SELECT book,count(*) n FROM catalog.factory_row WHERE category_code=ANY(?) GROUP BY book""",
        (list(groups(categories)),))}


def register(app,require,categories):
    @app.get('/factories/photo/<int:row_id>/<int:ordinal>.webp')
    def factory_photo(row_id,ordinal):
        require('catalog.read')
        require('procurement.suppliers')
        require('cross.read')
        if not 0<row_id<2**63 or not 0<ordinal<2**31:
            abort(404)
        scope=list(groups(categories))
        if not scope:
            abort(403)
        if ordinal==1:
            record=g.db.execute("""SELECT photo,photo_sha256 FROM catalog.factory_row
                WHERE id=? AND category_code=ANY(?)""",(row_id,scope)).fetchone()
        else:
            record=g.db.execute("""SELECT i.photo,i.photo_sha256 FROM catalog.factory_image i
                JOIN catalog.factory_row r ON r.id=i.row_id
                WHERE r.id=? AND r.category_code=ANY(?) AND i.ordinal=?""",(row_id,scope,ordinal)).fetchone()
        if not record or not record['photo']:
            abort(404)
        data=bytes(record['photo'])
        if sha256(data).hexdigest()!=record['photo_sha256']:
            abort(503)
        return Response(data,mimetype='image/webp')


def _keywords(term,field=''):
    if field in ('oe','supplier','gs'):
        key=article_numbers.key(term)
        return [key] if key else []
    words=[key for word in term.split() if (key:=article_numbers.key(word))]
    # Разбитые на короткие группы номера OE (4F0 616 001 J) ищем целиком,
    # иначе части разных номеров одной позиции дают ложное совпадение.
    if (not field and len(words)>1 and '.' not in term and ',' not in term
            and all(len(w)<=3 and w.isascii() for w in words)
            and sum(ch.isdigit() for ch in term)>=5):
        return [''.join(words)]
    return words


def _highlight(words,field):
    if not words:
        return lambda text,column:text
    # Как и при поиске в БД, учитываем A-238 и A238 как один код.
    expressions=[r'[\W_]*'.join(map(re.escape,word)) for word in sorted(set(words),key=len,reverse=True)]
    pattern=re.compile('('+'|'.join(expressions)+')',re.I)

    def highlight(text,column):
        if field and field!=column:
            return text
        return Markup('').join(Markup('<mark>{}</mark>').format(part) if i%2 else escape(part)
                               for i,part in enumerate(pattern.split(text)))
    return highlight


def _search(words,field,names,choices,kinds,links,scope,params):
    if not words:
        return []
    prefix=''
    source=" FROM catalog.factory_row r"
    if not field and len(words)==2 and words[0]=='строка' and words[1].isdecimal():
        scope+=' AND r.row_no::text=?'
        params=params+[words[1]]
    elif not field and words in (['с','фото'],['без','фото']):
        scope+=' AND (r.photo IS NOT NULL)=?'
        params=params+[words[0]=='с']
    else:
        fields,labels,groups,keys=[],[],[],[]
        if not field:
            fields.extend(['r.row_no','?::jsonb ->> r.book'])
            labels.append(json.dumps({book:'|'.join(pair) for book,pair in names.items()}))
        if field in ('','application'):
            fields.extend(['r.brand','r.description'])
        if field in ('','technical'):
            fields.extend(['r.position','?::jsonb ->> r.category_code','?::jsonb ->> lower(r.position)'])
            labels.extend([json.dumps(choices),json.dumps(article_specs.TEXT['position'])])
        # После восстановления без статистики планировщик может повторять
        # группировку всех номеров для каждой позиции. Собираем их один раз.
        if not field or field in kinds:
            groups.append("""nums AS MATERIALIZED (SELECT row_id,string_agg(search_key,'|') AS codes
                FROM catalog.factory_number WHERE kind=ANY(?) GROUP BY row_id)""")
            source+=" LEFT JOIN nums ON nums.row_id=r.id"
            keys.append([field] if field else kinds)
            fields.append('nums.codes')
        if links and field in ('','gs'):
            groups.append("gs AS MATERIALIZED (SELECT x.row_id,string_agg('GS'||a.code,'|') AS codes"+
                          links+" GROUP BY x.row_id)")
            source+=" LEFT JOIN gs ON gs.row_id=r.id"
            keys.append(g.categories)
            fields.append('gs.codes')
        if groups:
            prefix='WITH '+','.join(groups)
        # Разделитель не даёт склеить соседние поля или номера. В отличие от
        # локали C, pg_c_utf8 учитывает регистр кириллицы в подписях.
        scope+=""" AND regexp_replace(lower(concat_ws('|',"""+','.join(fields)+""") COLLATE "pg_c_utf8"),
            '[^[:alnum:]|]','','g') LIKE ALL (?::text[])"""
        params=keys+params+labels+[['%'+word+'%' for word in words]]
    return [row['id'] for row in g.db.execute(prefix+' SELECT r.id'+source+scope+ORDER,params)]


def listing(page,companies,org_id,book,categories,category,term):
    names={k:(org['name'],title) for org in companies.values()
           if org_id is None or org_id==org['id'] for k,title in org['books'].items()}
    if not names or book!='all' and (org_id is None or book not in names):
        abort(404)
    books=list(names) if book=='all' else [book]
    available=groups(categories)
    choices={r['category_code']:available[r['category_code']] for r in g.db.execute("""
        SELECT DISTINCT category_code FROM catalog.factory_row
        WHERE category_code=ANY(?) AND book=ANY(?) ORDER BY category_code""",(list(available),books))}
    if category and category not in choices:
        abort(403 if category not in available else 400)
    can_oe='cross.read' in g.allowed
    can_match='cross.propose' in g.allowed and can_oe
    kinds=['supplier','oe'] if can_oe else ['supplier']
    field=request.args.get('field','')
    search_fields=dict(SEARCH_FIELDS)
    if not can_oe:
        del search_fields['oe']
    if not can_match:
        del search_fields['gs']
    if field not in search_fields:
        abort(403 if field in SEARCH_FIELDS else 400)
    words=_keywords(term,field)
    params=[books,[category] if category else list(choices)]
    source=" FROM catalog.factory_row r"
    where=" WHERE r.book=ANY(?) AND r.category_code=ANY(?)"
    # Сопоставление найдено в заказе и книге. Права и категория самой
    # карточки GS могли измениться после загрузки.
    links=""" FROM catalog.factory_gs x JOIN catalog.article a ON a.public_id=x.public_id
        AND a.brand='GS' AND a.code=x.code AND a.category_code=x.category_code
        AND a.lifecycle<>'archived' WHERE a.category_code=ANY(?) """
    photos=request.args.get('photo','')
    if photos not in ('','1'):
        abort(400)
    if photos:
        where+=' AND r.photo IS NOT NULL'
    linked=request.args.get('linked','')
    if linked not in ('','yes','no'):
        abort(400)
    if linked:
        if not can_match:
            abort(403)
        where+=' AND '+('NOT ' if linked=='no' else '')+'EXISTS (SELECT 1'+links+' AND x.row_id=r.id)'
        params.append(g.categories)
    if term:
        ids=_search(words,field,names,choices,kinds,links if can_match else None,where,params)
        total=len(ids)
    else:
        total=g.db.execute('SELECT count(*) n'+source+where,params).fetchone()['n']
    pages=max(1,(total+24)//25)
    current=min(pages,max(1,request.args.get('page',1,type=int)))
    offset=(current-1)*25
    if term:
        where+=' AND r.id=ANY(?)'
        params.append(ids[offset:offset+25])
        offset=0
    rows={}
    for row in g.db.execute("""SELECT r.id,r.book,r.category_code,r.brand,r.description,r.position,r.sheet,
        (SELECT b.org_id FROM catalog.factory_book b WHERE b.book=r.book) AS org_id,
        r.row_no,r.photo IS NOT NULL AS illustrated,
        (SELECT count(*) FROM catalog.factory_image i WHERE i.row_id=r.id) AS extra"""
        +source+where+ORDER+' LIMIT 25 OFFSET ?',params+[offset]):
        position=row['position'] or ''
        rows[row['id']]=dict(row,oe=[],supplier=[],gs=[],place=article_specs.TEXT['position'].get(
            position.casefold(),position))
    if rows:
        for n in g.db.execute("""SELECT row_id,kind,value,search_key FROM catalog.factory_number
                WHERE row_id=ANY(?) AND kind=ANY(?) ORDER BY row_id,kind,ordinal""",(list(rows),kinds)):
            hit=(not field or field==n['kind']) and any(word in n['search_key'] for word in words)
            rows[n['row_id']][n['kind']].append((n['value'],hit))
        if can_match:
            for n in g.db.execute('SELECT DISTINCT x.row_id,a.public_id,a.code'+links+
                    ' AND x.row_id=ANY(?) ORDER BY a.code',(g.categories,list(rows))):
                rows[n['row_id']]['gs'].append(n)
    selection={k:v for k,v in dict(org_id=org_id,book=book,term=term,category=category,photo=photos,
                                     field=field,linked=linked).items() if v}
    return page('factories',book_catalog=True,company=companies.get(org_id),names=names,
                search_fields=search_fields,field=field,linked=linked,highlight=_highlight(words,field),
                return_to={'from_'+k:v for k,v in dict(selection,page=current).items()},
                book=book,term=term,category=category,choices=choices,can_oe=can_oe,can_match=can_match,
                rows=rows.values(),total=total,current=current,pages_count=pages,photos=photos,selection=selection)
