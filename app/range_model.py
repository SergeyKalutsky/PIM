"""Load draft templates and source-linked suggestions into an existing v3 pilot."""
import re
import sqlite3
import history
from contextlib import closing
from pathlib import Path
from range_templates import FIELDS, GROUPS, LEAVES

ROOT = Path(__file__).resolve().parents[1]
LEAF_ROWS = [tuple(row.split('|',5)) for row in LEAVES.splitlines()]
RULES = [(code,re.compile(r'^(?:'+pattern+r')\b')) for _,code,_,_,_,pattern in LEAF_ROWS]
PREFIX = re.compile(r'^(?:(?:новая|новый|оригинальная|оригинальный|укомплектованая) )+')
NUM = r'\d+(?:[.,]\d+)?'
PART = rf'{NUM}(?:\s*/\s*{NUM})*'
DIMS = re.compile(rf'(?<![\w.,/])({PART}(?:\s*[*хx×]\s*{PART})+)(?![\d.,/хx×*])\s*(мм|mm)?')
BALL = re.compile(rf'^стальной шар\s+[dд]\s*({NUM})(?![\d.,/])\s*(мм|mm)?')
AXES = {'seal':('bore','outer_diameter','height'),
        'bearing':('bore','outer_diameter','width'),
        'ptfe_ring':('bore','outer_diameter','width'),
        'rubber_ring':(), 'ball':('outer_diameter',),
        'bush':('bore','outer_diameter','length'), 'clamp':(), 'boot':()}
SHAFT = re.compile(r'вала? диаметром\s*('+NUM+r')\s*мм\b')


def classify(code,title):
    text=' '.join(title.casefold().split()).removeprefix(code.casefold()+' ')
    text=PREFIX.sub('',text)
    key=next((k for k,p in RULES if p.match(text)),None)
    return key,text


def dimensions(key,text):
    if key not in AXES:
        return
    shaft=SHAFT.search(text) if key=='bush' else None
    if shaft:
        token=shaft[1]
        yield 1,1,token,float(token.replace(',','.')),'mm','shaft'
    matches=list((BALL if key=='ball' else DIMS).finditer(text))
    if len(matches)!=1:
        return
    match=matches[0]
    # Model badges such as "Fiat 500X 2014-" resemble a two-axis measurement.
    if not match[2] and re.search(r'\b(?:19|20)\d{2}\b',match[1]):
        return
    groups=re.split('[*хx×]',match[1])
    roles=AXES[key] if len(groups)==len(AXES[key]) else ()
    values=[]
    for axis,group in enumerate(groups,1):
        for part,token in enumerate(group.split('/'),1):
            value=float(token.strip().replace(',','.'))
            if value<=0:
                return
            role=roles[axis-1] if roles and '/' not in group else None
            values.append((axis+int(bool(shaft)),part,token.strip(),value,'mm' if match[2] else None,role))
    yield from values


def install(db):
    for code,(name,unit) in FIELDS.items():
        attr=db.execute('INSERT INTO attribute(name,unit,value_type) VALUES(?,?,?)',
                        ('Engineering · '+name,unit,'number' if unit else 'text')).lastrowid
        db.execute('INSERT INTO characteristic VALUES(?,?,?,?,?)',
                   (code,attr,name,int(unit=='count'),int(unit not in (None,'°C'))))
    for parent,code,en,ru,fields,_ in [(p,c,*rest) for c,p,*rest in GROUPS]+LEAF_ROWS:
        db.execute('INSERT INTO category VALUES(?,?,?,?)',(code,parent,en,ru))
        db.execute('INSERT INTO template_review(category_code) VALUES(?)',(code,))
        db.executemany('INSERT INTO category_rule VALUES(?,?,0)',[(code,f) for f in fields.split()])


def populate(db):
    db.execute('INSERT INTO range_item(brand,code) SELECT DISTINCT brand,code FROM src.occurrence ORDER BY brand,code')
    ids={(b,c):i for i,b,c in db.execute('SELECT * FROM range_item')}
    for file,sheet,row,b,c,rb,rc,title in db.execute(
            'SELECT file,sheet,row_no,brand,code,related_brand,related_code,title FROM src.description ORDER BY file,sheet,row_no'):
        # The adjacent-item description identifies D/E, not A/B.
        if file.startswith('Смежные'):
            b,c=rb,rc
        if not (b and c and title.strip()):
            continue
        if (b,c) not in ids:
            ids[b,c]=db.execute('INSERT INTO range_item(brand,code) VALUES(?,?)',(b,c)).lastrowid
        key,text=classify(c,title)
        result=db.execute('INSERT INTO range_title(item_id,title,category_code,file,sheet,row_no) VALUES(?,?,?,?,?,?) ON CONFLICT(item_id,title) DO NOTHING',
                          (ids[b,c],title,key,file,sheet,row))
        if result.rowcount:
            db.executemany('INSERT INTO dimension_candidate VALUES(?,?,?,?,?,?,?)',
                           [(result.lastrowid,*v) for v in dimensions(key,text)])


def upgrade(path):
    with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=rw',uri=True)) as db:
        db.execute('PRAGMA foreign_keys=ON')
        if db.execute('PRAGMA user_version').fetchone()!=(3,):
            raise ValueError('Требуется пилотная база версии 3')
        db.execute('ATTACH ? AS src',((ROOT/'data/range.sqlite3').as_uri()+'?mode=ro',))
        with db:
            history.prepare(db,'range_model.py',(ROOT/'database/sqlite/range.sql').read_text(encoding='utf-8-sig'))
            install(db)
            populate(db)
            if db.execute('PRAGMA main.foreign_key_check').fetchone():
                raise ValueError('Ошибка проверки внешних ключей')
            print(db.execute('SELECT status,sum(total),sum(gs) FROM range_coverage GROUP BY status').fetchall())


if __name__=='__main__':
    import sys
    upgrade(Path(sys.argv[1]) if len(sys.argv)>1 else ROOT/'data/pim.sqlite3')
