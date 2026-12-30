"""Проверки импорта кодов GS на синтетических файлах в памяти."""
from io import BytesIO
import unittest
from zipfile import ZipFile, ZIP_DEFLATED

from cross_files import MAX_BYTES, MAX_UNPACKED, parse_codes


def workbook(rows, extra=None, target='worksheets/sheet2.xml'):
    # Второй лист в архиве идёт первым в книге.
    parts = {
        'xl/workbook.xml': '''<workbook xmlns:r="urn:relationships"><sheets>
            <sheet name="Первый" r:id="r2"/><sheet name="Второй" r:id="r1"/>
            </sheets></workbook>''',
        'xl/_rels/workbook.xml.rels': f'''<Relationships>
            <Relationship Id="r1" Type="urn:test/worksheet" Target="worksheets/sheet1.xml"/>
            <Relationship Id="r2" Type="urn:test/worksheet" Target="{target}"/>
            </Relationships>''',
        'xl/worksheets/sheet1.xml': '<worksheet><sheetData><row><c><v>999</v></c></row></sheetData></worksheet>',
        'xl/worksheets/sheet2.xml': f'<worksheet xmlns="urn:sheet"><sheetData>{rows}</sheetData></worksheet>',
    }
    data = BytesIO()
    with ZipFile(data, 'w', compression=ZIP_DEFLATED) as archive:
        for name, body in (parts | (extra or {})).items():
            archive.writestr(name, body)
    return data.getvalue()


class CodeFiles(unittest.TestCase):
    def test_text_order_and_duplicates(self):
        data = '\n  0012 \r\n \n gs-01\n0012\n'.encode('utf-8-sig')
        self.assertEqual(parse_codes('Список.TXT', data), ['0012', 'gs-01', '0012'])
        self.assertEqual(parse_codes('Коды.csv', b'001,22\n002,34'), ['001', '002'])

    def test_headers_and_delimiters(self):
        self.assertEqual(parse_codes('data.csv', b'\t\nname;article\n1;GS123'), ['GS123'])
        for delimiter, label in [(';', 'Артикул GS'), ('\t', 'Артикул'), (',', 'GS')]:
            with self.subTest(delimiter=delimiter):
                data = f'Марка{delimiter}"{label}"\nGS{delimiter}" 001B "\nGS\n'
                self.assertEqual(parse_codes('Файл.csv', data.encode('cp1251')), ['001B'])
        data = 'sep=;\nАртикул;Артикул (GS)\n"чужой, номер";GS-001'
        self.assertEqual(parse_codes('Файл.csv', data.encode('utf-8-sig')), ['GS-001'])

    def test_header_priority_and_unlabelled_brand(self):
        for header in ['Код;Артикул', 'Code;GS', 'Артикул;GS code']:
            with self.subTest(header=header):
                data = (header + '\n001;GS123').encode()
                self.assertEqual(parse_codes('a.csv', data), ['GS123'])
        self.assertEqual(parse_codes('a.csv', b'001;GS\n002;GS'), ['001', '002'])
        for header in ['Артикул;Артикул', 'GS code;Артикул GS', 'Код;Code']:
            with self.subTest(header=header), self.assertRaisesRegex(ValueError, 'Несколько столбцов'):
                parse_codes('a.csv', (header + '\n001;GS123').encode())

    def test_missing_and_duplicate_sheet_links(self):
        rows = '<row><c><v>777</v></c></row>'
        link = '<Relationship Id="r2" Type="urn:test/worksheet"'
        for links in [link + '/>', link + ' Target=" "/>', (link + ' Target="worksheets/sheet2.xml"/>') * 2]:
            book = workbook(rows, {'xl/_rels/workbook.xml.rels': '<Relationships>' + links + '</Relationships>'})
            with self.assertRaisesRegex(ValueError, 'лист'):
                parse_codes('a.xlsx', book)
        for attr in ['', 'r:id=""']:
            book = workbook(rows, {'xl/workbook.xml':
                f'<workbook xmlns:r="urn:relationships"><sheets><sheet {attr}/></sheets></workbook>'})
            with self.assertRaisesRegex(ValueError, 'идентификатор'):
                parse_codes('a.xlsx', book)

    def test_boolean_only_rejected_in_selected_column(self):
        for value in ('0', '1'):
            cell = f'<c t="b"><v>{value}</v></c>'
            with self.assertRaisesRegex(ValueError, 'логическое'):
                parse_codes('a.xlsx', workbook(f'<row>{cell}</row>'))
            self.assertEqual(parse_codes('a.xlsx', workbook(
                f'<row><c><v>001</v></c>{cell}</row>')), ['001'])

    def test_sheet_order_shared_rich_text_and_sparse_cells(self):
        strings = '''<sst><si><t>Артикул GS</t></si>
            <si><r><t>00</t></r><r><t>042</t></r></si></sst>'''
        data = workbook('''
            <row><c r="B1" t="s"><v>0</v></c></row>
            <row><c r="A2"><v>20</v></c></row>
            <row><c r="B3" t="s"><v>1</v></c></row>
            <row><c r="B7" t="inlineStr"><is><t>  SHS2003 </t></is></c></row>
            <row><c r="B9"><v>123</v></c></row>''',
            {'xl/sharedStrings.xml': strings}, target='/xl/worksheets/sheet2.xml')
        self.assertEqual(parse_codes('Книга.xlsx', data), ['00042', 'SHS2003', '123'])
        self.assertEqual(parse_codes('Книга.xlsx', workbook('<row><c><v>77</v></c></row>')), ['77'])

    def test_limits(self):
        self.assertEqual(len(parse_codes('a.txt', b'0\n'*10_000)), 10_000)
        self.assertEqual(parse_codes('a.txt', b'0'*64), ['0'*64])
        for data, msg in [(b'0\n'*10_001, '10 000'), (b'0'*65, '64'), (b'0'*(MAX_BYTES+1), '2 МБ')]:
            with self.assertRaisesRegex(ValueError, msg):
                parse_codes('a.txt', data)
        with self.assertRaisesRegex(ValueError, 'слишком велика'):
            parse_codes('a.xlsx', workbook('', {'data.bin': b'0'*MAX_UNPACKED}))
        with self.assertRaisesRegex(ValueError, 'сложная'):
            parse_codes('a.xlsx', workbook('<row>'*50+'</row>'*50))

    def test_reject_unsafe_and_malformed_files(self):
        for filename, data in [
                ('a.txt', b'   '), ('a.xls', b'001'), ('a.csv', b'GS\n'),
                ('a.csv', b'head\x00'), ('a.txt', b'=123'), ('a.csv', b'"a'),
                ('a.xlsx', b'001'), ('a.xlsx', workbook('<row>')),
                ('a.xlsx', workbook('<row><c t="s"><v>99</v></c></row>')),
                ('a.xlsx', workbook('<row><c><f>1+2</f><v>3</v></c></row>')),
                ('a.xlsx', workbook('<row><c><v>1</v></c></row>', {
                    'xl/worksheets/_rels/sheet2.xml.rels':
                    '<Relationships><Relationship TargetMode="External"/></Relationships>'})),
                ('a.xlsx', workbook('<row><c><v>1</v></c></row>', {
                    'xl/sharedStrings.xml': '<!DOCTYPE sst><sst/>'}))]:
            with self.subTest(filename=filename, size=len(data)):
                with self.assertRaisesRegex(ValueError, '[А-Яа-я]'):
                    parse_codes(filename, data)
