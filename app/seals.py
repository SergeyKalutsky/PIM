"""Установка справочника сальников и выгрузка локальной страницы поиска."""
from pathlib import Path
from contextlib import closing
from decimal import Decimal
from ru import ArgumentParser
import json
import re
import sqlite3
import history
import ru

ROOT = Path(__file__).resolve().parents[1]
N = r'\d+(?:[.,]\d+)?'
SEP = r'(?:\s*[*xх×]\s*|\s+)'
SIZE = re.compile(rf'(?P<use>сальник .+?)\s+({N}){SEP}({N})(?:\s*/\s*({N}))?{SEP}({N})(?:\s*/\s*({N}))?'
                  r'\s*(mm|мм)?\s*(?:\(([^()]+)\))?\s*(.*)', re.I)


def um(text):
    if text is None:
        return None
    n = Decimal(str(text).replace(',', '.')) * 1000
    if n != n.to_integral_value() or n < 0:
        raise ValueError('Укажите неотрицательный размер в миллиметрах с точностью до трёх знаков после запятой')
    return int(n)


def parse(code,title):
    text = ' '.join(title.split())
    if text.casefold().startswith(code.casefold()+' '):
        text = text[len(code)+1:]
    m = SIZE.fullmatch(text)
    if not m:
        raise ValueError(title)
    use,d,D,D2,h,h2,unit,profile,suffix = m.groups()
    dims = tuple(map(um,(d,D,D2,h,h2)))
    issue = 'Check axis order' if dims[0]>=dims[1] else None
    if dims[0]==0:
        issue = 'Zero ID in source'
    if suffix and suffix.upper()!='LH':
        issue = 'Check suffix'
    return use,profile,suffix or None,*dims,'explicit' if unit else 'assumed',ru.TERMS.get(issue,issue)


def install(db):
    if db.execute('pragma user_version').fetchone()!=(4,):
        raise ValueError('Требуется база ассортимента версии 4')
    history.prepare(db,'seals.py',(ROOT/'database/sqlite/seals.sql').read_text(encoding='utf-8-sig'))
    for table in ('seal_spec','seal_callout'):
        for action,ids in [('INSERT','NEW.design_id'),('DELETE','OLD.design_id'),('UPDATE','OLD.design_id,NEW.design_id')]:
            db.execute(f"""CREATE TRIGGER freeze_{table}_{action} BEFORE {action} ON {table}
                WHEN EXISTS(SELECT 1 FROM design_release WHERE design_id IN ({ids}))
                BEGIN SELECT RAISE(ABORT,'Released seal'); END""")
    rows=db.execute("""SELECT t.id,i.code,t.title FROM range_title t JOIN range_item i ON i.id=t.item_id
                       WHERE t.category_code='seal'""")
    db.executemany('INSERT INTO seal_candidate VALUES(?,?,?,?,?,?,?,?,?,?,?)',
                   ((key,*parse(code,title)) for key,code,title in rows))
    if db.execute('pragma foreign_key_check').fetchone():
        raise ValueError('Нарушена целостность ссылки')


def search(db, *, sizes=None, windows=None, brand=None, profile=None, include_flagged=False):
    """Match all specified axes simultaneously. Windows are symmetric half-widths in mm."""
    conditions,params=[],[]
    if not include_flagged:
        conditions.append('review_reason IS NULL')
    for axis,value in (sizes or {}).items():
        if axis not in ('id','od','od2','h','h2'):
            raise ValueError(axis)
        n,w=um(value),um((windows or {}).get(axis,0))
        conditions.append(f'{axis}_um BETWEEN ? AND ?')
        params.extend([n-w,n+w])
    for key,value in [('brand',brand),('profile_label',profile)]:
        if value is not None:
            conditions.append(key+'=?')
            params.append(value)
    return db.execute('SELECT * FROM seal_catalogue WHERE '+(' AND '.join(conditions) or '1')+
                      ' ORDER BY id_um,od_um,h_um,brand,code',params)


def released(db, *, measurements=None, family=None, compound=None, profile=None):
    """Find released designs whose specified limits contain every supplied measurement."""
    where=["d.category_code='seal'"]
    params=[]
    for column,value in [('m.family',family),('s.lip_compound',compound),('s.profile_code',profile)]:
        if value is not None:
            where.append(column+'=?')
            params.append(value)
    for axis,value in (measurements or {}).items():
        if axis not in ('bore','outer_diameter','od2','height','height2'):
            raise ValueError(axis)
        where.append("""EXISTS(SELECT 1 FROM seal_limits l WHERE l.design_id=d.id
                      AND l.axis=? AND ? BETWEEN l.min_mm AND l.max_mm)""")
        params.extend([axis,float(str(value).replace(',','.'))])
    return db.execute("""SELECT d.id,p.engineering_code,d.version,s.profile_code,
                         s.lip_compound,m.family,m.grade
                         FROM design d JOIN product p ON p.id=d.product_id
                         JOIN design_release rel ON rel.design_id=d.id
                         JOIN seal_spec s ON s.design_id=d.id
                         JOIN seal_compound m ON m.code=s.lip_compound WHERE """
                      +' AND '.join(where)+' ORDER BY p.engineering_code,d.version',params)


def export(db,path):
    rows=db.execute("""SELECT brand,code,id_um,od_um,od2_um,h_um,h2_um,profile_label,application,
       review_reason,title,file,sheet,row_no,unit_basis FROM seal_catalogue
       ORDER BY brand<>'GS',brand,code""").fetchall()
    data=json.dumps(rows,ensure_ascii=False,separators=(',',':')).replace('<',r'\u003c')
    labels=[r[0] for r in db.execute('SELECT DISTINCT label FROM profile_reference')] if db.execute('pragma user_version').fetchone()[0]>=6 else []
    path.write_text((ROOT/'app/templates/seal_search.template.html').read_text(encoding='utf-8-sig').replace('/*RECORDS*/',data).replace('/*PROFILES*/',json.dumps(labels)),encoding='utf-8')


if __name__=='__main__':
    parser=ArgumentParser(description=__doc__)
    parser.add_argument('database',metavar='БАЗА',help='Путь к базе SQLite',type=Path,nargs='?',default=ROOT/'data/pim.sqlite3')
    parser.add_argument('--export',metavar='ФАЙЛ',help='Сохранить страницу поиска в формате HTML',type=Path)
    args=parser.parse_args()
    with closing(sqlite3.connect(args.database.resolve().as_uri()+'?mode=rw',uri=True)) as db:
        db.execute('PRAGMA foreign_keys=ON')
        if db.execute('PRAGMA user_version').fetchone()==(4,):
            with db:
                install(db)
        if args.export:
            export(db,args.export)
        print(db.execute("""select count(*),count(distinct profile_label),count(profile_label),
              count(od2_um),count(h2_um),count(review_reason) from seal_candidate""").fetchone())

