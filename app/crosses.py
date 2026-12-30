"""Подбор кроссов и изменение существующих связей. Запись только внутри транзакции панели."""
import json

from flask import abort, flash, g, redirect, request, url_for

from article_numbers import key
import cross_picker
import cross_tasks
import data_jobs


def _text(name,limit=100,required=False):
    value=request.form.get(name,'').strip()
    if (required and not value) or len(value)>limit or any(ord(ch)<32 for ch in value):
        abort(400)
    return value


def check_draft(item):
    if item['lifecycle']!='draft':
        abort(409)


def touch(item):
    result=g.db.execute("""UPDATE catalog.article SET rev=rev+1
                         WHERE public_id=? AND rev=? AND lifecycle='draft'""",
                        (item['public_id'],item['rev']))
    if result.rowcount!=1:
        abort(409)


def _number_fields(item,kind,old=None):
    label=_text('brand',required=kind=='aftermarket')
    value=_text('number',required=True)
    source=_text('source',240,required=True)
    normalized=key(value)
    if not normalized or (label and not key(label)):
        abort(400)
    if old and (label,value)==(old['label'],old['value']):
        abort(400)
    # Не обходим прежнее решение повторным предложением с иными разделителями.
    peers=g.db.execute("""SELECT id,label FROM catalog.article_number
                        WHERE public_id=? AND kind=? AND search_key=?""",
                       (item['public_id'],kind,normalized))
    for peer in peers:
        if (not old or peer['id']!=old['id']) and key(peer['label'])==key(label):
            abort(409)
    evidence=json.dumps([{'origin':'Панель PIM','locator':source}],ensure_ascii=False)
    return label,value,normalized,evidence


def _insert(item,kind):
    label,value,normalized,evidence=_number_fields(item,kind)
    g.db.execute("""INSERT INTO catalog.article_number
                 (public_id,kind,label,value,search_key,relationship,status,evidence)
                 VALUES(?,?,?,?,?,'as_reported','candidate',?::jsonb)""",
                 (item['public_id'],kind,label,value,normalized,evidence))


def _existing(item,kind,target=None):
    if target is not None:
        number_id,rev=target
    else:
        number_id=request.form.get('number_id',type=int)
        rev=request.form.get('number_rev')
    if not number_id or not 0<number_id<2**63:
        abort(400)
    row=g.db.execute("""SELECT id,label,value,status,relationship,rev FROM catalog.article_number
                     WHERE public_id=? AND kind=? AND id=? FOR UPDATE""",
                     (item['public_id'],kind,number_id)).fetchone()
    if not row:
        abort(404)
    if str(rev)!=str(row['rev']):
        abort(409)
    return row


def change(item,action,require,target=None):
    """В карточке можно вводить OE и править существующие кроссы, но не создавать их."""
    require('cross.read')
    kind,permission={
        'add_oe':('oe','cross.oe'), 'edit_oe':('oe','cross.oe'),
        'edit_cross':('aftermarket','cross.propose'),
        'approve_cross':('aftermarket','cross.approve'),
        'reject_cross':('aftermarket','cross.reject'),
        'approve_oe':('oe','cross.approve'), 'reject_oe':('oe','cross.reject'),
        'assembly_oe':('oe','cross.oe'), 'direct_oe':('oe','cross.oe'), 'unlink_oe':('oe','cross.oe'),
    }[action]
    require(permission)
    if kind=='oe':
        require('cross.oe')
    check_draft(item)
    if action=='add_oe':
        _insert(item,kind)
        return kind,'Номер OE добавлен.'
    old=_existing(item,kind,target)
    identity=(item['public_id'],kind,old['id'],old['rev'])
    if action in ('edit_oe','edit_cross','assembly_oe','direct_oe','unlink_oe') and old['status'] in ('confirmed','rejected'):
        require('cross.approve' if old['status']=='confirmed' else 'cross.reject')
    if action in ('edit_oe','edit_cross'):
        fields=_number_fields(item,kind,old)
        result=g.db.execute("""UPDATE catalog.article_number
            SET label=?,value=?,search_key=?,evidence=?::jsonb,relationship='as_reported',
                status='candidate',reviewer=NULL,reviewed_at=NULL,note=NULL,rev=rev+1
            WHERE public_id=? AND kind=? AND id=? AND rev=?""",fields+identity)
        message='Номер изменён. Связь требует повторной проверки.'
    elif action in ('assembly_oe','direct_oe','unlink_oe'):
        # Не переносим OE на соседний артикул. Новую классификацию проверяют отдельно.
        if old['status']=='rejected' and action=='unlink_oe':
            abort(409)
        relation={'assembly_oe':'fits_assembly','direct_oe':'direct_replacement','unlink_oe':'unspecified'}[action]
        if relation==old['relationship'] and old['status']!='rejected':
            abort(409)
        result=g.db.execute("""UPDATE catalog.article_number
            SET relationship=?,status='needs_review',reviewer=?,reviewed_at=clock_timestamp(),note=NULL,rev=rev+1
            WHERE public_id=? AND kind=? AND id=? AND rev=?""",
            (relation,g.user['login'])+identity)
        message='Тип связи OE изменён. Требуется подтверждение.'
    else:
        status='confirmed' if action.startswith('approve_') else 'rejected'
        if old['status']==status:
            abort(409)
        if action=='approve_oe' and old['relationship'] not in ('direct_replacement','fits_assembly'):
            abort(409)
        note=_text('note',500,required=status=='rejected')
        result=g.db.execute("""UPDATE catalog.article_number
            SET status=?,reviewer=?,reviewed_at=clock_timestamp(),note=?,rev=rev+1
            WHERE public_id=? AND kind=? AND id=? AND rev=?""",
            (status,g.user['login'],note or None)+identity)
        subject='Кросс' if kind=='aftermarket' else 'Номер OE'
        message=subject+(' подтверждён.' if status=='confirmed' else ' отклонён и исключён из поиска.')
    if result.rowcount!=1:
        abort(409)
    return kind,message


def _progress(item,action):
    uid=item['public_id']
    row=g.db.execute('SELECT checked,notes FROM catalog.cross_progress WHERE public_id=? FOR UPDATE',
                     (uid,)).fetchone() or dict(checked=False,notes='')
    if action=='checked':
        value=cross_tasks.field('checked',1,required=True)
        if value not in ('0','1'):
            abort(400)
        if g.job:
            data_jobs.check_item(uid,value=='1')
            return
        row['checked']=value=='1'
    else:
        if 'notes' not in request.form:
            abort(400)
        row['notes']=cross_tasks.field('notes')
    g.db.execute("""INSERT INTO catalog.cross_progress(public_id,checked,notes)
        VALUES(?,?,?) ON CONFLICT(public_id) DO UPDATE SET checked=excluded.checked,notes=excluded.notes""",
        (uid,row['checked'],row['notes']))


def _save(article,require):
    action=request.form.get('action','add_cross')
    targets=request.form.getlist('targets')
    if targets:
        if (len(targets)>500 or 'number_id' in request.form or action not in
                ('approve_cross','reject_cross','approve_oe','reject_oe','assembly_oe','direct_oe','unlink_oe')):
            abort(400)
        refs=[cross_tasks.reference(value) for value in targets]
        if len(set(refs))!=len(refs):
            abort(400)
        for ref in refs:
            change(article,action,require,ref)
        message=f'Обработано номеров — {len(refs)}.'
    elif action=='add_cross':
        _insert(article,'aftermarket')
        message='Кросс предложен для '+article['code']+'. Статус — «Кандидат».'
    elif action in ('notes','checked'):
        _progress(article,action)
        message='Заметка сохранена.' if action=='notes' else 'Отметка проверки сохранена.'
    elif action in ('add_oe','edit_oe','edit_cross','approve_cross','reject_cross',
                    'approve_oe','reject_oe','assembly_oe','direct_oe','unlink_oe'):
        _,message=change(article,action,require)
    else:
        abort(400)
    if not (action=='checked' and g.job):
        touch(article)
    flash(message)


def register(app,page,require,check_rev,catalog_query,categories,pilot_path):
    lists=cross_picker.Worklists()
    @app.post('/crosses/file',endpoint='cross_file')
    @app.post('/crosses/selection',endpoint='cross_selection')
    @app.route('/crosses',methods=['GET','POST'])
    def cross_workflow():
        require('catalog.read')
        require('cross.read')
        require('cross.propose')
        if not g.categories:
            abort(403)
        params=catalog_query()
        g.job=data_jobs.load(request.args.get('job',type=int)) if 'job' in request.args else None
        if request.method=='POST' and request.endpoint=='cross_workflow':
            article=g.db.execute("""SELECT public_id,code,rev,lifecycle FROM catalog.article
                WHERE brand='GS' AND category_code=ANY(?) AND public_id=?""",
                (g.categories,request.form['article'])).fetchone()
            if not article:
                abort(404)
            if g.job and article['public_id'] not in g.job['progress']:
                abort(404)
            check_rev(article)
            check_draft(article)
            _save(article,require)
            filters={k:request.args[k] for k in ('panel','find','wg','gap','checked') if k in request.args}
            if g.job:
                filters['job']=g.job['id']
            return redirect(url_for('cross_workflow',code=article['code'],**filters,**params))
        code=request.args.get('code','').strip().upper()
        if len(code)>64:
            abort(400)
        drafts=cross_picker.drafts()
        revision,ids=lists.get()
        queue=[drafts[uid] for uid in ids if uid in drafts]
        if g.job:
            if request.endpoint!='cross_workflow':
                abort(400)
            queue=[drafts[uid] for uid in g.job['progress'] if uid in drafts]
            if not queue:
                abort(409)
            if not code:
                first=next((a for a in queue if not g.job['progress'][a['public_id']]),queue[0])
                panel='vehicles' if g.job['kind']=='application' else 'aftermarket'
                return redirect(url_for('cross_workflow',job=g.job['id'],code=first['code'],panel=panel))
        if request.endpoint=='cross_selection':
            return cross_picker.choose(lists,queue,drafts,params)
        cross_tasks.setup_workspace()
        if g.task_count is None or request.endpoint=='cross_file' or not code:
            if request.endpoint=='cross_workflow' and not any(k in request.args for k in ('pick','group','supplier')):
                g.jobs=data_jobs.pending()
            if g.task_count and request.endpoint=='cross_workflow' and not any(
                    k in request.args for k in ('pick','group','supplier')):
                g.start_tasks=cross_tasks.open_tasks()
            return cross_picker.picker(page,categories,pilot_path,drafts,queue,revision,params)
        article=next((a for a in (queue if g.job else drafts.values()) if a['code']==code),None)
        if not article:
            flash('Артикул недоступен. Проверьте код и состояние карточки.')
            return redirect(url_for('cross_workflow',**params))
        import cross_workspace
        g.cross_progress={r['public_id']:r for r in g.db.execute("""
            SELECT public_id,checked,notes FROM catalog.cross_progress WHERE public_id=ANY(?)""",
            (list(drafts),))}
        if g.job:
            for uid,done in g.job['progress'].items():
                g.cross_progress.setdefault(uid,dict(notes=''))['checked']=done
        cross_tasks.for_article(article)
        return cross_workspace.render(page,article,drafts,queue,params,pilot_path)
