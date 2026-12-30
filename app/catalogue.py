"""Каталог GS. Область видимости одинакова для списка, карточки и API."""
import re
import sqlite3
from contextlib import ExitStack, closing
from datetime import date

import article_card
import article_numbers
import article_specs
import cross_tasks
import crosses
import vehicle_search
from reference_reader import open_source

from flask import abort, current_app, flash, g, redirect, request, url_for

PAGE_SIZE=25
CAR_KEYS=('car','year','engine',*vehicle_search.PICKER_FIELDS)
FILTER_KEYS=('q','category','state',*CAR_KEYS)


def scope(categories):
    return {k:v for k,v in categories.items() if k in g.categories}


def page_window(count):
    pages=max(1,(count+PAGE_SIZE-1)//PAGE_SIZE)
    current=min(pages,max(1,request.args.get('page',1,type=int)))
    return current,pages,(current-1)*PAGE_SIZE


def article_selection(db,filters,choices,fitments,use_pg,number_matches):
    category,state=filters['category'],filters['state']
    params=[category] if category else list(choices)
    where=["brand='GS'",'category_code IN ('+','.join('?' for _ in params)+')']
    def matching_ids(matches):
        ids=list(matches)
        if not ids:
            return 'FALSE'
        if use_pg:
            params.append(ids)
            return 'public_id=ANY(?)'
        params.extend(ids)
        return 'public_id IN ('+','.join('?' for _ in ids)+')'
    if fitments is not None:
        where.append(matching_ids(fitments))
    q=filters['q']
    if q:
        alternatives=[]
        if use_pg:
            # В кластере с локалью C lower не приводит кириллицу к нижнему регистру.
            alternatives.append("strpos(translate(lower(code||' '||coalesce(name,'')),"
                         "'АБВГДЕЁЖЗИЙКЛМНОПРСТУФХЦЧШЩЪЫЬЭЮЯ','абвгдеёжзийклмнопрстуфхцчшщъыьэюя'),?)>0")
            params.append(q.lower())
        else:
            db.create_function('casefold',1,str.casefold)
            alternatives.append("instr(casefold(code||' '||coalesce(name,'')),?)>0")
            params.append(q.casefold())
        normalized=article_numbers.key(q)
        if normalized:
            if use_pg:
                code="regexp_replace(lower(code),'[^a-z0-9]','','g')"
            else:
                db.create_function('number_key',1,article_numbers.key)
                code='number_key(code)'
            alternatives.append(code+' IN (?,?)')
            params.extend([normalized,normalized.removeprefix('gs')])
        if number_matches:
            alternatives.append(matching_ids(number_matches))
        where.append('('+' OR '.join(alternatives)+')')
    if state=='unnamed':
        where.append("coalesce(name,'')=''")
    elif state:
        where.append('lifecycle=?')
        params.append(state)
    table='article' if use_pg else 'article LEFT JOIN article_identity ON article_id=article.id'
    selection=' FROM '+table+' WHERE '+' AND '.join(where)
    return selection,params


def vehicle_options(pilot_path,*,use_pg=False):
    try:
        with open_source(pilot_path,g.db if use_pg else None) as db:
            return current_app.json.response(vehicle_search.versions(
                db,request.args.get('make',''),request.args.get('model','')))
    except sqlite3.Error:
        return {'error':'Справочник автомобилей недоступен.'},503


def listing(page,as_json,categories,pilot_path,*,use_pg):
    choices=scope(categories)
    filters={k:request.args.get(k,'').strip() for k in FILTER_KEYS}
    category,state=filters['category'],filters['state']
    if category and category not in choices:
        abort(403)
    by_car=any(filters[k] for k in CAR_KEYS)
    can_pick='vehicle.read' in g.allowed
    if by_car and not can_pick:
        abort(403)
    if any(len(v)>100 for v in filters.values()) or state not in ('','draft','archived','unnamed'):
        abort(400)

    # Обе кнопки отправляют q, в том числе пустое. Вход по /catalog не запрашивает артикулы.
    submitted=as_json or 'q' in request.args or any(filters.values())
    view=dict(choices=choices,q=filters['q'],filters=filters,can_edit_cards=use_pg,matches={},
              numbers_unavailable=False,
              models=None,versions=[],max_year=date.today().year,fitments=None,rows=None)
    needs_models=can_pick and not as_json
    legacy=g.allowed-{'cross.read'} if use_pg else g.allowed
    by_number=bool(filters['q'] and article_numbers.kinds(legacy))
    if use_pg and filters['q']:
        for record in article_numbers.postgres_records(g.db,g.allowed,filters['q']):
            view['matches'].setdefault(record['public_id'],[]).append(record)
    with ExitStack() as stack:
        if needs_models or by_car or by_number or (submitted and not use_pg):
            try:
                pilot=stack.enter_context(open_source(pilot_path,g.db if use_pg else None))
                if by_number:
                    for uid,records in article_numbers.search(pilot,legacy,filters['q']).items():
                        view['matches'].setdefault(uid,[]).extend(records)
                    by_number=False
                if needs_models:
                    view['models']=vehicle_search.models(pilot)
                    if filters['model']:
                        view['versions']=vehicle_search.versions(pilot,filters['make'],filters['model'])
                if by_car:
                    view['fitments']=vehicle_search.find(pilot,**{k:filters[k] for k in CAR_KEYS})
            except sqlite3.Error:
                # При сбое подсказок обычный поиск PostgreSQL должен продолжать работать.
                if by_car or not use_pg:
                    return page('error',message='Справочник каталога недоступен.'),503
                view['numbers_unavailable']=by_number
        if use_pg:
            stack.close()
        if not submitted:
            return page('catalog',**view)
        db=g.db if use_pg else pilot
        selection,params=article_selection(db,filters,choices,view['fitments'],use_pg,view['matches'])
        if as_json:
            rows=db.execute('SELECT brand,code,category'+selection+' ORDER BY code',params)
            return current_app.json.response([dict(row) for row in rows])
        count=db.execute('SELECT count(*) AS n'+selection,params).fetchone()['n']
        current,pages,offset=page_window(count)
        view['rows']=db.execute('SELECT public_id,code,category,name,lifecycle'+selection+
                                ' ORDER BY code LIMIT ? OFFSET ?',params+[PAGE_SIZE,offset]).fetchall()
    query={k:v for k,v in filters.items() if v or k=='q'}
    return page('catalog',**view,count=count,current=current,page_count=pages,query=query,
                card_query=dict(query,page=current) if current>1 else query)


def catalog_query():
    params={k:request.args[k] for k in (*FILTER_KEYS,'page') if k in request.args}
    if any(len(v)>100 for v in params.values()):
        abort(400)
    return params


def register(app,page,require,check_rev,categories,pilot_path,*,use_pg):
    if use_pg:
        crosses.register(app,page,require,check_rev,catalog_query,categories,pilot_path)
        cross_tasks.register(app,page,require)
    methods=['GET','POST'] if use_pg else ['GET']
    @app.route('/catalog/new',methods=methods)
    @app.route('/catalog/<key>',methods=methods)
    def card(key=None):
        require('catalog.read')
        choices=scope(categories)
        if not choices:
            abort(403)
        item=None
        params=catalog_query()
        if use_pg and key:
            if request.args.get('from_book') and {'procurement.suppliers','cross.read'}<=g.allowed:
                from factory_catalog import SEARCH_FIELDS
                # Передаём только поля локальной формы. Произвольный URL из запроса не принимается.
                for field in ('from_book','from_term','from_field','from_category','from_photo','from_linked',
                              'from_org_id','from_page'):
                    value=request.args.get(field,'')
                    if field=='from_field' and value not in SEARCH_FIELDS:
                        abort(400)
                    if field=='from_linked' and value not in ('','yes','no'):
                        abort(400)
                    if len(value)>100 or field in ('from_org_id','from_page') and value and not re.fullmatch('[1-9][0-9]{0,8}',value):
                        abort(400)
                    if value:
                        params[field]=value
            elif request.args.get('from_panel') and {'cross.read','cross.propose'}<=g.allowed:
                for field in ('from_job','from_task','from_panel','from_find','from_wg','from_gap','from_checked'):
                    value=request.args.get(field,'')
                    if len(value)>100 or field in ('from_job','from_task') and value and not re.fullmatch('[1-9][0-9]{0,18}',value):
                        abort(400)
                    if value:
                        params[field]=value
        if key is None:
            if not use_pg:
                abort(404)
            require('article.create')
        elif not use_pg:
            with closing(sqlite3.connect(pilot_path.as_uri()+'?mode=ro',uri=True)) as db:
                db.row_factory=sqlite3.Row
                item=db.execute("""SELECT public_id,brand,code,name,category_code,category,lifecycle
                    FROM article JOIN article_identity ON article.id=article_id
                    WHERE public_id=? AND brand='GS'""",(key,)).fetchone()
                if not item or item['category_code'] not in choices:
                    abort(404)
        else:
            item=g.db.execute("""SELECT public_id,brand,code,name,category_code,category,lifecycle,rev,card_comment
                  FROM article WHERE public_id=? AND brand='GS' AND category_code=ANY(?)""",
                  (key,list(choices))).fetchone()
            if not item:
                abort(404)
        if request.method!='POST':
            if item:
                return article_card.render(page,pilot_path,item,choices,params,writable=use_pg)
            return page('card',item=item,choices=choices)
        action=request.form.get('action')
        if item:
            check_rev(item)
            if action=='request_cross':
                cross_tasks.create(item,require)
                return redirect(url_for('card',key=key,**params))
            if action=='save_specs':
                require('article.spec')
                crosses.check_draft(item)
                if article_specs.save(g.db,item,request.form):
                    crosses.touch(item)
                    flash('Характеристики сохранены.')
                else:
                    flash('Значения не менялись.')
                return redirect(url_for('card',key=key,**params))
            if action in ('add_oe','edit_oe','edit_cross','approve_cross','reject_cross'):
                tab,message=crosses.change(item,action,require)
                crosses.touch(item)
                flash(message)
                return redirect(url_for('card',key=key,tab=tab,review=1,**params))
        if item and action in ('archive','restore'):
            require('article.archive')
            previous,target=('draft','archived') if action=='archive' else ('archived','draft')
            if item['lifecycle']!=previous:
                abort(409)
            result=g.db.execute('UPDATE article SET lifecycle=?,rev=rev+1 WHERE public_id=? AND rev=?',
                                (target,key,item['rev']))
            if not result.rowcount:
                abort(409)
        elif action=='save':
            if item:
                require('article.description')
                if item['lifecycle']!='draft':
                    abort(409)
            category=request.form['category']
            if category not in choices:
                abort(403)
            name=request.form['name'].strip()
            if len(name)>240 or any(ord(c)<32 for c in name):
                abort(400)
            # Старая форма без поля комментария не должна стереть текст коллеги.
            comment=item['card_comment'] if item else None
            if 'card_comment' in request.form:
                comment=request.form['card_comment'].replace('\r\n','\n').strip()
                if (len(request.form.getlist('card_comment'))!=1 or len(comment)>1000
                        or any(ch!='\n' and not ch.isprintable() for ch in comment)):
                    abort(400)
                comment=comment or None
            if item:
                result=g.db.execute("""UPDATE article SET name=?,category=?,category_code=?,card_comment=?,rev=rev+1
                    WHERE public_id=? AND rev=?""",(name or None,choices[category],category,comment,key,item['rev']))
                if not result.rowcount:
                    abort(409)
            else:
                code=request.form['code'].strip().upper()
                if not re.fullmatch(r'[A-Z0-9][A-Z0-9./_-]{0,63}',code):
                    abort(400)
                row=g.db.execute("""INSERT INTO article(brand,code,name,category,category_code,card_comment)
                     VALUES('GS',?,?,?,?,?) ON CONFLICT(brand,code) DO NOTHING RETURNING public_id""",
                     (code,name or None,choices[category],category,comment)).fetchone()
                if not row:
                    abort(409)
                key=row['public_id']
        else:
            abort(400)
        flash('Карточка сохранена.')
        return redirect(url_for('card',key=key,**params))

