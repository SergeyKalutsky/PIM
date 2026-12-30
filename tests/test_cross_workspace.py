"""Подбор кроссов в разрешённой очереди без подключения к рабочей базе."""
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

from flask import Flask, g, render_template
from werkzeug.exceptions import BadRequest, Forbidden

import cross_workspace as workspace


ROOT = Path(__file__).resolve().parents[1]


class Workspace(unittest.TestCase):
    def setUp(self):
        self.app = Flask(__name__, template_folder=str(ROOT/'app/templates'))
        for endpoint in ('cross_workflow','cross_tasks','catalog','card'):
            self.app.add_url_rule('/'+endpoint, endpoint)
        self.items = [dict(public_id=code, code=code, name=None, category_code='strut',
                           category='Стойки', rev=2) for code in ('S2','S1','S3')]
        self.drafts = {a['code']:a for a in self.items}
        self.rights = {'catalog.read','cross.read','cross.propose'}
        self.row = dict(id=14,rev=2,brand='Марка',value='A01',kind='aftermarket',type='Аналог',
                        state='candidate',confirmed=False,status='Кандидат',relation=None,
                        sources=['Описание <детали>'])
        self.data = dict(numbers={'aftermarket':[self.row],'oe':[]}, rejected={'aftermarket':[],'oe':[]},
                         assembly=[], photo=None, specs=[], application=[], vehicle_tables={},
                         source_state='ready')
        self.stats = [dict(public_id='S2',oe=2,aftermarket=1,pending=1)]

    def page(self, name, **values):
        self.assertEqual(name,'crosses')
        return render_template('cross_workspace.html',token=lambda rev: 'Редакция '+str(rev),
                               allowed=g.allowed,**values)

    def show(self, query='', **kw):
        with self.app.test_request_context('/crosses?'+query), patch.object(
                workspace.article_card,'details',return_value=self.data) as details:
            g.allowed = self.rights
            g.cross_progress = {'S2':dict(checked=True,notes='Проверено')}
            g.categories = ['strut']
            g.script_nonce = 'example'
            g.task_count = 1
            g.db = Mock()
            g.db.execute.return_value = self.stats
            response = workspace.render(self.page,self.items[0],self.drafts,self.items[:2],{},ROOT)
            if details.called:
                self.assertTrue(details.call_args.kwargs['review'])
                self.assertEqual(details.call_args.kwargs['categories'],['strut'])
            return response

    def test_queue_and_rights(self):
        html = self.show()
        self.assertIn('1 из 2',html)
        self.assertIn('Только непроверенные',html)
        self.assertIn('data-unchecked checked',self.show('checked=0'))
        self.assertIn('rel="next"',html)
        self.assertNotIn('code=S3',html)
        self.assertIn('value="add_cross"',html)
        self.assertNotIn('value="approve_cross"',html)
        self.assertNotIn('value="reject_cross"',html)
        self.assertNotIn('value="add_oe"',self.show('panel=oe'))
        self.assertIn('Описание &lt;детали&gt;',html)
        self.assertIn('Задачи · 1',html)

    def test_empty_oe_groups_and_incomplete_numbers(self):
        self.rights.update({'cross.oe','cross.approve'})
        html = self.show('panel=oe')
        for heading in ('Прямые OE','Узлы','Без привязки'):
            self.assertIn(heading+' <span>0</span>',html)
        self.assertIn('aria-label="Подтвердить аналог A01"',self.show())
        self.row['brand'] = ''
        self.assertNotIn('aria-label="Подтвердить аналог A01"',self.show())

    def test_bulk_rejection_is_separate_from_approval(self):
        self.rights.update({'cross.oe','cross.approve','cross.reject'})
        self.data['numbers']['oe'] = [dict(self.row,kind='oe',relationship='unspecified',state='needs_review')]
        for panel, kind in [('aftermarket','cross'), ('oe','oe')]:
            html = self.show('panel='+panel)
            bulk = html.split('id="x-bulk"',1)[1].split('</form>',1)[0]
            self.assertNotIn('name="note"',bulk)
            self.assertIn('type="button" data-reject-selected',bulk)
            dialog = html.split('id="x-bulk-reject"',1)[1].split('</dialog>',1)[0]
            self.assertIn('<textarea name="note" required',dialog)
            self.assertIn('type="hidden" name="action" value="reject_'+kind+'"',dialog)
            self.assertNotIn('approve_',dialog)
            self.assertEqual(dialog.count('name="action"'),1)
            if panel=='oe':
                row = html.split('data-number-group="unlinked"',1)[1].split('</tbody>',1)[0]
                self.assertNotIn('value="approve_oe"',row)
                self.assertNotIn('value="unlink_oe"',row)
                self.assertIn('value="direct_oe"',row)
                self.assertIn('value="assembly_oe"',row)

    def test_filters(self):
        self.assertIn('code=S1',self.show('checked=0&locate=1').location)
        self.assertIn('code=S1',self.show('gap=aftermarket&locate=1').location)
        self.assertIn('1 из 1',self.show('gap=pending'))
        self.assertIn('По фильтрам артикулов нет',self.show('checked=0&gap=pending'))
        with patch.object(workspace,'_matches',return_value=({'S1'},False)):
            self.assertIn('code=S1',self.show('find=ABC&locate=1').location)
        for query in ('wg=compressor','panel=vehicles'):
            with self.assertRaises(Forbidden):
                self.show(query)
        for query in ('panel=other','checked=yes','gap=other','find='+'a'*101):
            with self.assertRaises(BadRequest):
                self.show(query)

    def test_oe_and_sections(self):
        self.rights.add('cross.oe')
        self.data['numbers']['oe'] = [dict(self.row,kind='oe',relationship='fits_assembly'),
                                      dict(self.row,kind='oe',relationship='unspecified',state='needs_review')]
        html = self.show('panel=oe')
        self.assertIn('OE узла',html)
        self.assertIn('Без привязки',html)
        self.assertIn('value="add_oe"',html)
        self.assertNotIn('value="approve_oe"',html)
        self.rights.update({'cross.approve','cross.reject','vehicle.read'})
        html = self.show('panel=oe')
        for action in ('approve_oe','reject_oe','assembly_oe','unlink_oe','direct_oe'):
            self.assertIn('value="'+action+'"',html)
        self.assertIn('value="14:2"',html)
        for panel in ('technical','vehicles','assemblies','photos','sources'):
            with self.subTest(panel=panel):
                self.assertIn('aria-current=page',self.show('panel='+panel))
