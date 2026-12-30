"""Read the 2512 1C relationship exports. Preserve article identifiers as text."""
from collections import Counter
from pathlib import Path
import re
import sqlite3
import history
import zipfile
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
ROW = re.compile(rb'<row [^>]*?r="(\d+)"[^>]*>(.*?)</row>',re.S)
CELL = re.compile(rb'<c r="([A-Z])\d+"([^>]*?)(?:/>|>\s*<v>([^<]*)</v>)')


def sheets(path):
    with zipfile.ZipFile(path) as book:
        strings = [''.join(n.text or '' for n in elem.findall('.//{*}t'))
                   for elem in ET.fromstring(book.read('xl/sharedStrings.xml'))]
        names = ET.fromstring(book.read('xl/workbook.xml')).findall('.//{*}sheet')
        for index,sheet in enumerate(names,1):
            xml = book.read(f'xl/worksheets/sheet{index}.xml')
            count = 0
            for match in ROW.finditer(xml):
                count += 1
                cells = [''] * 6
                for col,attr,val in CELL.findall(match[2]):
                    if val:
                        cells[col[0]-65] = strings[int(val)] if b't="s"' in attr else val.decode()
                yield sheet.get('name'),int(match[1]),cells
            if count!=xml.count(b'<row ') or not count:
                raise ValueError((path,sheet.get('name'),count))


def scan(db):
    db.executescript("""
    CREATE TABLE inventory(file TEXT,sheet TEXT,rows INTEGER,missing_key INTEGER,PRIMARY KEY(file,sheet));
    CREATE TABLE occurrence(file TEXT,brand TEXT,code TEXT,hits INTEGER,PRIMARY KEY(file,brand,code));
    CREATE TABLE description(file TEXT,sheet TEXT,row_no INTEGER,brand TEXT,code TEXT,
      related_brand TEXT,related_code TEXT,title TEXT,flag TEXT,PRIMARY KEY(file,sheet,row_no));
    """)
    history.prepare(db,'scan_range.py')
    for path in sorted((ROOT/'65000').glob('*.xlsx')):
        kind=path.name.split(' 2512')[0]
        hits,counts,missing=Counter(),Counter(),Counter()
        for sheet,row,c in sheets(path):
            if row==1:
                header=c
                continue
            counts[sheet]+=1
            related=('','')
            title=flag=''
            if kind=='Аналоги':
                brand,code,rb,rc,title,flag=c
                related=(rb,rc)
            elif kind=='Смежные номенклатуры':
                code,brand,flag,rb,rc,title=c
                related=(rb,rc)
            elif kind=='Применяемость к оригинальным номерам':
                brand,code,title=(c[4].split(', ',2)+['',''])[:3]
                title=title.removeprefix(code+' ')
                flag=c[2]
            elif header[2]=='Наш':
                brand,code=c[2:4]
            else:
                brand,code=c[:2]
            if brand and code:
                hits[brand,code]+=1
            else:
                missing[sheet]+=1
            if title:
                db.execute('INSERT INTO description VALUES(?,?,?,?,?,?,?,?,?)',
                           (path.name,sheet,row,brand,code,*related,title,flag))
        db.executemany('INSERT INTO inventory VALUES(?,?,?,?)',[(path.name,s,n,missing[s]) for s,n in counts.items()])
        db.executemany('INSERT INTO occurrence VALUES(?,?,?,?)',[(path.name,b,c,n) for (b,c),n in hits.items()])
        db.commit()
        print(path.name,sum(counts.values()),len(hits),sum(missing.values()),flush=True)


if __name__=='__main__':
    with sqlite3.connect(ROOT/'data/range.sqlite3') as db:
        scan(db)
