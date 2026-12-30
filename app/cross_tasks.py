"""Задачи сотрудников по аналогам. Запрос и решение по номеру независимы."""
import re

from flask import abort, flash, g, redirect, request, url_for

from article_numbers import key


def available():
    return bool(g.db.execute("SELECT to_regclass('catalog.cross_task') AS ready").fetchone()['ready'])


def field(name,limit=1000,*,required=False,multiline=True):
    values=request.form.getlist(name)
    if len(values)>1:
        abort(400)
    value=(values[0] if values else '').replace('\r\n','\n').strip()
    if (required and not value) or len(value)>limit or any(
            not c.isprintable() and not (multiline and c=='\n') for c in value):
        abort(400)
    return value


def reference(raw):
    if not re.fullmatch(r'[1-9][0-9]{0,18}:[1-9][0-9]{0,9}',raw):
        abort(400)
    number,rev=map(int,raw.split(':'))
    if number>=2**63 or rev>=2**31:
        abort(400)
    return number,rev


def create(item,require):
    require('cross.read')
    if not available():
        abort(404)
    if item['lifecycle']!='draft':
        abort(409)
    kind=field('kind',10,required=True)
    comment=field('comment') or None
    uid=item['public_id']
    number_id=number_rev=None
    if kind=='add':
        brand=field('brand',100,required=True,multiline=False)
        value=field('number',100,required=True,multiline=False)
        if not key(brand) or not key(value):
            abort(400)
    elif kind=='remove':
        number_id,number_rev=reference(field('target',32,required=True))
        row=g.db.execute("""SELECT label,value,rev FROM catalog.article_number
            WHERE public_id=? AND id=? AND kind='aftermarket' AND status='confirmed'
            FOR UPDATE""",(uid,number_id)).fetchone()
        if not row:
            abort(404)
        if row['rev']!=number_rev:
            abort(409)
        brand,value=row['label'],row['value']
    else:
        abort(400)
    author=g.user['login']
    # Защита от двойной отправки. Проверка не раскрывает чужие обращения.
    previous=g.db.execute("""SELECT id FROM catalog.cross_task
        WHERE public_id=? AND created_by=? AND closed_at IS NULL AND kind=? AND label=? AND value=?
          AND number_id IS NOT DISTINCT FROM ? AND number_rev IS NOT DISTINCT FROM ?
          AND comment IS NOT DISTINCT FROM ?""",
        (uid,author,kind,brand,value,number_id,number_rev,comment)).fetchone()
    if previous:
        flash(f"Ваша задача № {previous['id']} уже открыта.")
        return
    task=g.db.execute("""INSERT INTO catalog.cross_task
        (public_id,kind,label,value,number_id,number_rev,comment,created_by)
        VALUES(?,?,?,?,?,?,?,?) RETURNING id""",
        (uid,kind,brand,value,number_id,number_rev,comment,author)).fetchone()
    flash(f"Задача № {task['id']} передана в подбор кроссов.")


def mine(uid):
    return g.db.execute("""SELECT id,kind,label,value,closed_at FROM catalog.cross_task
        WHERE public_id=? AND created_by=? ORDER BY closed_at IS NULL DESC,id DESC LIMIT 10""",
        (uid,g.user['login'])).fetchall()


# Категорию проверяем заново при каждом просмотре и закрытии. После архивирования
# задачу можно закрыть с пояснением, без внесения правок в архивную карточку.
SCOPE=""" FROM catalog.cross_task t JOIN catalog.article a ON a.public_id=t.public_id
    LEFT JOIN catalog.article_number n ON t.number_id=n.id AND t.public_id=n.public_id
    WHERE a.brand='GS' AND a.category_code=ANY(?) """
FIELDS="""SELECT t.id,t.public_id,t.label,t.value,t.kind,t.comment,t.number_id,
    t.created_by,t.created_at,t.closed_by,t.closed_at,t.result,a.code,a.lifecycle,
    (t.number_id IS NOT NULL AND t.number_rev IS DISTINCT FROM n.rev) AS changed"""


def setup_workspace():
    g.task_count=None
    g.article_tasks=[]
    g.suggested_task=None
    if available():
        g.task_count=g.db.execute("SELECT count(*) AS total"+SCOPE+"AND t.closed_at IS NULL",
                                  (g.categories,)).fetchone()['total']


def open_tasks():
    return g.db.execute(FIELDS+SCOPE+" AND t.closed_at IS NULL ORDER BY t.id LIMIT 5",
                        (g.categories,)).fetchall()


def for_article(article):
    if g.task_count:
        g.article_tasks=g.db.execute(FIELDS+SCOPE+"""
            AND t.public_id=? AND t.closed_at IS NULL ORDER BY t.id""",
            (g.categories,article['public_id'])).fetchall()
        g.suggested_task=next((t for t in g.article_tasks if t['kind']=='add'
                               and str(t['id'])==request.args.get('task')),None)
        g.remove_task=next((t for t in g.article_tasks if t['kind']=='remove' and not t['changed']
                            and str(t['id'])==request.args.get('task')),None)


def register(app,page,require):
    def authorize():
        require('catalog.read')
        require('cross.read')
        require('cross.propose')
        if not g.categories:
            abort(403)
        if not available():
            abort(404)

    @app.get('/crosses/tasks')
    def cross_tasks():
        authorize()
        state=request.args.get('state','open')
        term=request.args.get('term','').strip()
        if state not in ('open','closed') or len(term)>100:
            abort(400)
        condition=SCOPE+(' AND t.closed_at IS NULL' if state=='open' else ' AND t.closed_at IS NOT NULL')
        values=[g.categories]
        if term:
            condition+=" AND strpos(lower(concat_ws(' ',a.code,t.label,t.value,t.created_by)),lower(?))>0"
            values.append(term)
        total=g.db.execute("SELECT count(*) AS total"+condition,values).fetchone()['total']
        pages=max(1,(total+24)//25)
        current=min(pages,max(1,request.args.get('page',1,type=int)))
        order='t.id' if state=='open' else 't.closed_at DESC,t.id DESC'
        tasks=g.db.execute(FIELDS+condition+' ORDER BY '+order+' LIMIT 25 OFFSET ?',
                           [*values,(current-1)*25]).fetchall()
        return page('crosses',task_list=True,tasks=tasks,total=total,state=state,term=term,
                    current=current,pages_count=pages)

    @app.post('/crosses/tasks/<int:task_id>/close')
    def close_task(task_id):
        authorize()
        if not 0<task_id<2**63:
            abort(404)
        result=field('result') or None
        row=g.db.execute('SELECT t.closed_at'+SCOPE+' AND t.id=? FOR UPDATE OF t',
                         (g.categories,task_id)).fetchone()
        if not row:
            abort(404)
        if row['closed_at'] or not g.db.execute("""UPDATE catalog.cross_task
                SET closed_by=?,closed_at=clock_timestamp(),result=?
                WHERE id=? AND closed_at IS NULL""",(g.user['login'],result,task_id)).rowcount:
            abort(409)
        flash(f'Задача № {task_id} закрыта.')
        return redirect(url_for('cross_tasks'))
