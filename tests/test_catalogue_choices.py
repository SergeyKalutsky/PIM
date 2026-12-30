"""Фильтры каталога на синтетических данных. Рабочие базы не нужны."""
import json
import os
from pathlib import Path
import subprocess
import unittest

from flask import Flask, g, render_template


def catalog_page(cars=True, results=False):
    root = Path(__file__).resolve().parents[1]
    app = Flask(__name__, template_folder=str(root/'app/templates'))
    app.add_url_rule('/catalog/vehicle-options', 'vehicle_options', lambda: '')
    app.add_url_rule('/catalog', 'catalog', lambda: '')
    app.add_url_rule('/catalog/<key>', 'card', lambda key: '')
    with app.test_request_context('/catalog'):
        g.script_nonce = 'demo'
        g.user = dict(login='test', owner=False, reset=False)
        g.allowed = {'catalog.read', 'vehicle.read'} if cars else {'catalog.read'}
        g.categories = ['strut']
        filters = dict(make='BMW' if cars else '', model='', variant='', vehicle='', car='',
                       year='', engine='', category='', state='draft')
        rows = [dict(public_id='sample',code='TEST1',category='Стойки',lifecycle='draft')] if results else None
        return render_template('admin.html', view='catalog', rows=rows, choices={'strut':'Стойки'},
                               count=51, current=2, page_count=3, matches={}, fitments=None,
                               query={'q':'TEST'}, card_query={'q':'TEST','page':2},
                               filters=filters, max_year=2026, versions=[],
                               models={'BMW':['X5 (E53)', 'X3'], 'AUDI':['Q7']} if cars else None)


class CatalogueChoices(unittest.TestCase):
    def test_partial_links_preserve_native_urls(self):
        html = catalog_page(results=True)
        self.assertIn('href="/catalog" data-pim-nav>Сбросить фильтры',html)
        for relation,page in (('prev',1),('next',3)):
            self.assertIn(f'rel="{relation}" href="/catalog?page={page}&amp;q=TEST" data-pim-nav',html)
        self.assertIn('href="/catalog/sample?q=TEST&amp;page=2">TEST1',html)

    def test_native_filters(self):
        for cars in (False, True):
            html = catalog_page(cars)
            for name in ('category', 'state', *(('make','model','year','variant','vehicle') if cars else ())):
                self.assertIn(f'<select name="{name}" form="catalog-search"',html)
            self.assertIn('<script nonce="demo">',html)
            self.assertEqual('id="vehicle-list"' in html, cars)

    @unittest.skipUnless(os.environ.get('PIM_EDGE_TEST') == '1', 'Нужны Playwright и Edge')
    def test_filter_and_choose(self):
        script = """
        const {chromium} = require('playwright');
        const assert = require('node:assert/strict');
        const pages = JSON.parse(require('node:fs').readFileSync(0,'utf8'));
        (async()=>{
          const browser = await chromium.launch({channel:'msedge',headless:true});
          try {
            for (const width of [1360,390]) {
              const mobile = width===390;
              const page = await browser.newPage({viewport:{width,height:720},hasTouch:mobile});
              await page.addInitScript(()=>{
                window.pimPage = new AbortController();
                window.pimPageSignal = window.pimPage.signal;
              });
              const errors = [];
              page.on('pageerror', e => errors.push(e.message));
              await page.route('http://catalog.test/**', route=>{
                const path = new URL(route.request().url()).pathname;
                if (path==='/catalog') return route.fulfill({contentType:'text/html',body:pages[0]});
                if (path==='/limited') return route.fulfill({contentType:'text/html',body:pages[1]});
                if (path==='/catalog/vehicle-options') return route.fulfill({json:[
                  {variant:'3.0 d',engine_codes:'M57 D30',start_month:'2001-01',end_month:'2003-12',hp:184,vehicle:'ABCP:1'},
                  {variant:'4.4 i',engine_codes:'N62',start_month:'2004-01',end_month:'2005-12',hp:320,vehicle:'AutoDoc:2'}
                ]});
                return route.fulfill({status:200,contentType:'image/svg+xml',body:'<svg xmlns="http://www.w3.org/2000/svg"/>'});
              });
              await page.goto('http://catalog.test/catalog');
              const field = name=>page.locator('#choice-'+name);
              const options = page.locator('.choice-list:visible [role=option]');
              const form = ()=>page.evaluate(()=>Object.fromEntries(new FormData(document.querySelector('#catalog-search'))));
              const choose = async(name,query,text)=>{
                await field(name).fill(query);
                assert.equal(await options.count(),1);
                assert((await options.first().innerText()).includes(text));
                if (mobile) await options.first().tap();
                else await field(name).press('Enter');
              };
              assert.equal(await field('make').inputValue(),'BMW');
              assert.equal(await field('state').inputValue(),'Черновики');
              await field('model').fill('x');
              assert.equal(await options.count(),2);
              await field('model').press('ArrowDown');
              assert.equal(await field('model').getAttribute('aria-activedescendant'),'choice-model-list-2');
              await field('model').press('Tab');
              assert.equal(await field('model').evaluate(input=>input.validity.valid),false);
              await field('model').press('Escape');
              await choose('model','e53','X5');
              await page.waitForSelector('#choice-year:enabled');
              await choose('year','2002','2002');
              await choose('variant','3,0','3.0 d');
              await choose('vehicle','m57d30','184');
              assert.equal((await form()).vehicle,'ABCP:1');
              await choose('year','2004','2004');
              assert.equal((await form()).variant,'');
              assert.equal((await form()).vehicle,undefined);
              await field('make').fill('нет марки');
              assert.equal(await options.count(),0);
              await field('make').press('Escape');
              assert.equal(await field('make').inputValue(),'BMW');
              await choose('make','aud','AUDI');
              assert.equal(await page.locator('.choice img').getAttribute('src'),'/catalog/brands/AUDI.png');
              assert.equal((await form()).model,'');
              assert.equal((await form()).year,undefined);
              await page.getByText('Вручную',{exact:true}).click();
              assert.equal((await form()).make,undefined);
              assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true);
              // Перед заменой main прекращаются запросы и глобальные обработчики старых фильтров.
              await page.getByText('По списку',{exact:true}).click();
              await page.evaluate(()=>{
                window.fetch=(_,options)=>{
                  window.oldRequest=options.signal;
                  return new Promise(()=>{});
                };
              });
              await choose('model','Q7','Q7');
              const cleared = await page.evaluate(()=>{
                const main=document.querySelector('main');
                const old=main.querySelector('#choice-model');
                window.pimPage.abort();
                main.remove();
                old.value='Прежний фильтр';
                window.dispatchEvent(new Event('pageshow'));
                return [window.oldRequest.aborted,document.querySelectorAll('.choice-list').length,old.value];
              });
              assert.deepEqual(cleared,[true,0,'Прежний фильтр']);
              await page.goto('http://catalog.test/limited');
              await choose('category','стой','Стойки');
              await choose('state','арх','В архиве');
              assert.deepEqual(await form(),{q:'',category:'strut',state:'archived'});
              await field('state').fill('');
              assert.equal((await form()).state,'');
              assert.deepEqual(errors,[]);
              await page.close();
            }
          } finally {await browser.close()}
        })().catch(error=>{console.error(error);process.exitCode=1});
        """
        result = subprocess.run(['node','-e',script],input=json.dumps([catalog_page(), catalog_page(False)]),
                                capture_output=True,text=True,encoding='utf-8',timeout=70)
        self.assertEqual(result.returncode,0,result.stderr)
