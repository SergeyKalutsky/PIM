"""Общие задания на проверку кроссов и применяемости по выборке GS."""
from flask import abort, flash, g, redirect, request, url_for

from cross_tasks import field
from cross_files import MAX_CODES


TITLES={'cross':'Кроссы','application':'Применяемость'}


def _kinds():
    return list(TITLES) if 'vehicle.read' in g.allowed else ['cross']


def _visible(job_id=None):
    # Название задания и его состав доступны только при доступе ко всем его группам.
    where=" AND j.id=?" if job_id is not None else ""
    params=[g.categories,_kinds()]+([job_id] if job_id is not None else [])
    return g.db.execute("""
        SELECT j.id,j.title,j.kind,j.created_at,j.created_by,count(*) AS total,
               count(*) FILTER(WHERE i.done) AS completed,
               count(*) FILTER(WHERE a.lifecycle='draft') AS active
        FROM catalog.data_job j JOIN catalog.data_job_item i ON i.job_id=j.id
        JOIN catalog.article a ON a.public_id=i.public_id
        WHERE j.closed_at IS NULL AND NOT EXISTS (
            SELECT 1 FROM catalog.data_job_item x JOIN catalog.article y ON y.public_id=x.public_id
            WHERE x.job_id=j.id AND (y.brand<>'GS' OR (y.category_code=ANY(?)) IS NOT TRUE))
          AND j.kind=ANY(?)"""+where+"""
        GROUP BY j.id ORDER BY j.id DESC""",params).fetchall()


def pending():
    return _visible()


def load(job_id):
    if not job_id or not 0<job_id<2**63:
        abort(400)
    jobs=_visible(job_id)
    if not jobs:
        abort(404)
    job=jobs[0]
    job['progress']={r['public_id']:r['done'] for r in g.db.execute("""
        SELECT public_id,done FROM catalog.data_job_item WHERE job_id=? ORDER BY ordinal""",(job_id,))}
    return job


def check_item(uid,done):
    updated=g.db.execute("""UPDATE catalog.data_job_item SET done=?
        WHERE public_id=? AND job_id=? AND done<>?""",(done,uid,g.job['id'],done))
    if updated.rowcount!=1:
        abort(409)


def register(app,require):
    def authorize():
        for right in ('catalog.read','cross.read','cross.propose'):
            require(right)
        if not g.categories:
            abort(403)

    @app.post('/data/jobs')
    def create_job():
        authorize()
        ids=list(dict.fromkeys(request.form.getlist('pick_id')))
        kind=field('kind',16,required=True,multiline=False)
        if not 0<len(ids)<=MAX_CODES or kind not in TITLES:
            abort(400)
        if kind not in _kinds():
            abort(403)
        items={r['public_id']:r['code'] for r in g.db.execute("""
            SELECT public_id,code FROM catalog.article WHERE brand='GS' AND lifecycle='draft'
                AND category_code=ANY(?) AND public_id=ANY(?)""",(g.categories,ids))}
        if len(items)!=len(ids):
            abort(409)
        title=field('title',150,multiline=False) or TITLES[kind]+' · '+items[ids[0]]
        job=g.db.execute("""INSERT INTO catalog.data_job(kind,title,created_by) VALUES(?,?,?) RETURNING id""",
                         (kind,title,g.user['login'])).fetchone()['id']
        g.db.execute("""INSERT INTO catalog.data_job_item(job_id,public_id,ordinal)
            SELECT ?,uid,n FROM unnest(?::text[]) WITH ORDINALITY t(uid,n)""",(job,ids))
        return redirect(url_for('cross_workflow',job=job))

    @app.post('/data/jobs/<int:job_id>/close')
    def close_job(job_id):
        authorize()
        job=load(job_id)
        result=field('result') or None
        if not result and job['completed']!=job['total']:
            abort(400)
        updated=g.db.execute("""UPDATE catalog.data_job SET closed_by=?,closed_at=clock_timestamp(),result=?
            WHERE id=? AND closed_at IS NULL""",(g.user['login'],result,job_id))
        if not updated.rowcount:
            abort(409)
        flash(f'Задание № {job_id} закрыто.')
        return redirect(url_for('cross_workflow'))
