"""Путь в панели. Адреса строятся сервером, права проверяются повторно при переходе."""
from flask import g, request, url_for


def trail(view,data):
    if not g.get('user') or g.user['reset'] or view in ('login','error'):
        return []
    path=[('PIM','/')]
    can_work={'catalog.read','cross.read','cross.propose'}<=g.allowed and g.categories
    if view=='catalog':
        path.append(('Каталог','/catalog'))
        if data.get('rows') is not None:
            path.append(('Результаты поиска',None))
    elif view=='card':
        item=data.get('item')
        if not item:
            return [*path,('Каталог','/catalog'),('Новый артикул',None)]
        params=data.get('catalog_query',{})
        if 'from_book' in params and {'procurement.suppliers','cross.read'}<=g.allowed:
            query={k[5:]:v for k,v in params.items() if k.startswith('from_')}
            path.extend([('Заводы','/factories'),('Каталог завода',url_for('factories',**query))])
        elif can_work and params.get('from_panel'):
            query={k[5:] if k.startswith('from_') else k:v for k,v in params.items()}
            caption=('Задание № '+query['job'] if 'job' in query else
                     'Задача № '+query['task'] if 'task' in query else 'Подбор кроссов')
            path.extend([('Управление данными','/crosses'),(caption,
                         url_for('cross_workflow',code=item['code'],**query))])
        else:
            path.append(('Каталог','/catalog'))
            if '?' in data['back']:
                path.append(('Результаты поиска',data['back']))
        path.append((item['code'],data['urls']['overview']))
        tab=data['tab']
        if tab!='overview':
            path.append((data['tabs'].get(tab,{'specs':'Характеристики','edit':'Редактирование'}.get(tab)),None))
    elif view=='procurement_demo':
        path.append(('Закупки · Демо',None))
    elif view=='factories':
        company=data.get('company')
        path.append(('Заводы',url_for('factories',**data.get('params',{}))))
        if company:
            path.append((company['name'],url_for('factories',org_id=company['id'])))
        if data.get('book_catalog'):
            if data['book']!='all':
                path.append(('Все каталоги',url_for('factories',org_id=company['id'],book='all')))
                path.append((data['names'][data['book']][1],None))
            else:
                path.append(('Все каталоги',None))
    elif view=='crosses':
        path.append(('Управление данными','/crosses'))
        if data.get('workspace'):
            if g.get('job'):
                path.append(('Задание № '+str(g.job['id']),url_for('cross_workflow',job=g.job['id'])))
            elif g.get('article_tasks') and request.args.get('task'):
                path.append(('Открытые задачи',url_for('cross_tasks')))
            elif data.get('queue'):
                path.append(('Рабочий список',url_for('cross_workflow',pick='current')))
            else:
                path.append(('Подбор кроссов',url_for('cross_workflow',pick='catalog')))
            path.append((data['selected']['code'],url_for('card',key=data['selected']['public_id'],
                                                         **data['card_context'])))
            path.append((data['panels'][data['panel']],None))
        elif data.get('task_list'):
            path.append(('Закрытые задачи' if data['state']=='closed' else 'Открытые задачи',None))
        elif data.get('mode'):
            path.append(({'file':'Артикулы из файла','catalog':'Выбор артикулов','current':'Рабочий список'}[data['mode']],None))
    elif view=='exchange':
        if can_work:
            path.append(('Управление данными','/crosses'))
        path.append(('Обмен данными','/data/exchange'))
        if data.get('upload_preview'):
            path.append(('Проверка названий',None))
    elif view in ('users','edit','rename','new','roles','audit','history'):
        path.append(('Администрирование','#admin-sections'))
        if view in ('edit','rename','new') and 'users.read' in g.allowed:
            path.append(('Сотрудники','/users'))
        title={'users':'Сотрудники','edit':'Права сотрудника','rename':'Имя сотрудника','new':'Новый сотрудник',
               'roles':'Роли','audit':'Входы и доступ','history':'История изменений'}[view]
        path.append((title,None))
    elif view=='password':
        path.append(('Сменить пароль',None))
    elif view=='home':
        path.append(('Справочники' if request.endpoint=='references' else 'Мой доступ',None))
    return path if len(path)>1 else []
