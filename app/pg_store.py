"""Подключение панели к PostgreSQL и чтение объединённого журнала."""
import os
from datetime import date, datetime
import psycopg
from psycopg.rows import dict_row


def connection(user='gs_pim_app'):
    password=os.environ['PIM_DB_PASSWORD'] if user=='gs_pim_app' else os.environ['PGPASSWORD']
    return psycopg.connect(host='127.0.0.1',hostaddr='127.0.0.1',port=5432,dbname='gs_pim',
        user=user,password=password,connect_timeout=5,row_factory=dict_row,
        application_name='gs_panel' if user=='gs_pim_app' else 'gs_accounts_import',
        options='-c search_path=pg_catalog,accounts,catalog -c timezone=UTC -c lock_timeout=5000')


class Store:
    def __init__(self):
        self.raw=connection()

    def execute(self,sql,params=()):
        # Общие запросы панели используют позиционные параметры SQLite.
        return self.raw.execute(sql.replace('?','%s'),params)

    def commit(self):
        self.raw.commit()

    def close(self):
        self.raw.close()

    def context(self,actor,route):
        self.execute("SELECT set_config('pim.actor',?,true),set_config('pim.route',?,true)",(actor,route))


def events(db,filters):
    where=[]
    params=[]
    def add(expr,*values):
        where.append(expr)
        params.extend(values)
    for field in ('entity','action','area','batch'):
        if filters.get(field):
            add(field+'=?',filters[field])
    for field in ('actor','source'):
        if filters.get(field):
            add('strpos('+field+',?)>0',filters[field])
    if filters.get('key'):
        add('EXISTS (SELECT FROM jsonb_each_text(record_key) WHERE value=?)',filters['key'])
    if filters.get('field'):
        add('jsonb_exists(changes,?)',filters['field'])
    if filters.get('start'):
        add('stamp>=?',date.fromisoformat(filters['start']))
    if filters.get('end'):
        add('stamp<(?::date+1)',date.fromisoformat(filters['end']))
    if filters.get('before'):
        stamp,area,seq=filters['before'].split('|')
        add('(stamp,area,id)<(?,?,?)',datetime.fromisoformat(stamp),area,int(seq))
    condition=' AND '.join(where) or 'true'
    rows=db.execute('SELECT * FROM audit.entries WHERE '+condition+' ORDER BY stamp DESC,area DESC,id DESC LIMIT 51',params).fetchall()
    for row in rows:
        row['stamp']=row['stamp'].isoformat(timespec='milliseconds').replace('+00:00','Z')
    return rows

