"""Проверки фрагментов на синтетической выдаче. Подключение к БД не требуется."""
from contextlib import nullcontext
import json
import os
import re
import subprocess
import unittest
from unittest.mock import Mock, patch

from flask import request

import admin
import factories
import factory_catalog


def example(page,companies,org_id,book,categories,category,term):
    return page('factories',company={'name':'Тест','id':1},book_catalog=True,
                names={book:('Тест','Стойки')},book=book,term=term,
                field=request.args.get('field',''),search_fields=factory_catalog.SEARCH_FIELDS,
                choices={'strut':'Стойки'},selection=dict(org_id=1,book=book),
                total=0 if term else 26,current=1,pages_count=2,rows=[])


class PartialNavigation(unittest.TestCase):
    def setUp(self):
        self.user=dict(id=1,login='tester',owner=True,reset=False)
        db=Mock()

        def execute(query,params):
            if 'FROM permissions' in query:
                return [dict(code=key) for key in params[0]]
            return Mock(fetchone=lambda:self.user)

        db.execute.side_effect=execute
        errors=Mock(UndefinedTable=LookupError,UndefinedColumn=KeyError,InsufficientPrivilege=PermissionError)
        with patch.dict('sys.modules',{'pg_store':Mock(),'psycopg.errors':errors}):
            app=admin.create_app(store_factory=lambda:db)
        app.testing=True
        self.client=app.test_client()
        self.path='/factories/1?book=struts'
        self.enterContext(patch.object(factories,'open_source',return_value=nullcontext()))
        self.enterContext(patch.object(factories,'_directory',return_value={}))
        self.enterContext(patch.object(factory_catalog,'sizes',return_value={'struts':26}))
        self.enterContext(patch.object(factory_catalog,'listing',side_effect=example))

    def get(self,query='',partial=True):
        return self.client.get(self.path+query,headers={'HX-Request':'true'} if partial else {})

    def test_fragment_contract(self):
        full=self.get(partial=False)
        html=full.get_data(as_text=True)
        scope=re.search('data-pim-scope="([0-9a-f]+)"',html)[1]
        self.assertIn('hx-history="false"',html)
        self.assertIn('"historyEnabled":false',html)
        self.assertIn('"allowScriptTags":false',html)
        self.assertIn('"allowEval":false',html)
        part=self.get('&term=A238')
        self.assertEqual(part.headers['X-PIM-Scope'],scope)
        self.assertEqual(part.headers['Cache-Control'],'no-store')
        self.assertIn('HX-Request',part.vary)
        self.assertTrue(part.data.strip().startswith(b'<main '))
        self.assertTrue(part.data.strip().endswith(b'</main>'))
        self.assertNotIn(b'<body',part.data)
        self.assertNotIn(b'/static/pim/',part.data)
        self.assertIn(b'value="A238"',part.data)
        policy=part.headers['Content-Security-Policy']
        self.assertNotIn('unsafe-eval',policy)
        self.assertNotIn("script-src 'unsafe-inline'",policy)
        self.assertNotEqual(policy,full.headers['Content-Security-Policy'])
        self.user['id']=2
        self.assertNotEqual(self.get().headers['X-PIM-Scope'],scope)
        self.user=None
        expired=self.get()
        self.assertEqual(expired.location,'/login')
        self.assertNotIn('X-PIM-Scope',expired.headers)

    def test_local_assets(self):
        self.user=None
        for name in ('htmx-2.0.11.min.js','navigation.js','alpine-csp-3.17.6.min.js'):
            with self.client.get('/static/pim/'+name) as response:
                self.assertEqual(response.status_code,200)
                self.assertEqual(response.mimetype,'text/javascript')
        for name in ('foo.js','../admin.py','htmx-2.0.11.LICENSE.txt','vendor/navigation.js'):
            self.assertEqual(self.client.get('/static/pim/'+name).status_code,404)

    @unittest.skipUnless(os.environ.get('PIM_EDGE_TEST')=='1','Нужны Edge и Playwright')
    def test_search_and_back(self):
        def payload(response):
            return dict(body=response.get_data(as_text=True),headers={
                k:v for k,v in response.headers if k in ('Content-Type','Content-Security-Policy','X-PIM-Scope')})

        assets={}
        for name in ('htmx-2.0.11.min.js','navigation.js','alpine-csp-3.17.6.min.js'):
            path='/static/pim/'+name
            with self.client.get(path) as response:
                assets[path]=payload(response)
        initial=payload(self.get(partial=False))
        found=payload(self.get('&field=application&term=A238'))
        found['body']=found['body'].replace('</main>','<script nonce="wrong">window.untrusted=true</script></main>')
        data=dict(initial=initial,assets=assets,found=found,reset=payload(self.get()))
        script=r"""
        const {chromium}=require('playwright');
        const assert=require('node:assert/strict');
        const data=JSON.parse(require('node:fs').readFileSync(0,'utf8'));
        (async()=>{
          const browser=await chromium.launch({channel:'msedge',headless:true});
          try {
            const page=await browser.newPage({viewport:{width:390,height:700}});
            const errors=[];
            page.on('pageerror',err=>errors.push(err.message));
            page.on('console',msg=>{if (/Content Security Policy/i.test(msg.text())) errors.push(msg.text())});
            let requests=0, finishBack;
            const backReady=new Promise(resolve=>{finishBack=resolve});
            await page.route('**/*',route=>{
              const req=route.request(), url=new URL(req.url());
              if (data.assets[url.pathname]) return route.fulfill(data.assets[url.pathname]);
              if (url.pathname!='/factories/1') return route.abort();
              if (req.headers()['hx-request']==='true') {
                if (url.searchParams.get('term')==='slow') {
                  return new Promise(resolve=>setTimeout(resolve,400)).then(()=>route.fulfill(data.found));
                }
                requests++;
                if (requests===3) return backReady.then(()=>route.fulfill(data.found));
                return route.fulfill(url.searchParams.get('term')?data.found:data.reset);
              }
              return route.fulfill(data.initial);
            });
            page.setDefaultTimeout(5000);
            await page.goto('http://127.0.0.1/factories/1?book=struts');
            await page.evaluate(()=>{window.marker=true});
            const select=page.locator('select[name=field]');
            const input=page.locator('#factory-term');
            await select.selectOption('application');
            assert.equal(await input.getAttribute('placeholder'),await select.locator('option:checked').getAttribute('data-hint'));
            await input.fill('A238');
            await input.press('Enter');
            await page.waitForURL(/term=A238/);
            await page.getByText('Позиций не найдено.',{exact:false}).waitFor();
            assert.equal(await page.evaluate(()=>document.activeElement.id),'factory-term');
            await page.getByText('Сбросить',{exact:true}).click();
            await page.waitForURL(/book=struts$/);
            assert.equal(await input.inputValue(),'');
            await page.goBack();
            await page.waitForSelector('main[inert][aria-busy=true]');
            assert(await page.locator('#catalog-search').evaluate(form=>form.inert));
            await input.evaluate(field=>field.focus());
            assert.notEqual(await page.evaluate(()=>document.activeElement.id),'factory-term');
            finishBack();
            await page.getByText('Позиций не найдено.',{exact:false}).waitFor();
            assert.equal(requests,3);
            assert(await page.evaluate(()=>!document.querySelector('main').inert && !document.querySelector('#catalog-search').inert));
            assert.equal(await input.inputValue(),'A238');
            assert(await page.evaluate(()=> window.marker && !window.untrusted && !sessionStorage.getItem('htmx-history-cache')
                && !localStorage.getItem('htmx-history-cache') && document.querySelector('#factory-image button').onclick!==null));
            await input.fill('slow');
            await input.press('Enter');
            await page.getByText('Ищем…',{exact:true}).waitFor();
            await input.fill('W213');
            await page.waitForTimeout(500);
            assert.equal(await input.inputValue(),'W213');
            // Выбор в комбобоксе мышью синхронизирует скрытый select синтетическим input.
            await page.evaluate(()=>{
              const label=document.createElement('label');
              label.className='filters';
              label.innerHTML='<select hidden form="catalog-search"><option>1</option><option>2</option></select><button type="button">Выбрать</button>';
              document.querySelector('main').prepend(label);
              label.lastElementChild.onclick=()=>{
                const select=label.firstElementChild;
                select.value='2';
                select.dispatchEvent(new Event('input',{bubbles:true}));
              };
            });
            await input.fill('slow');
            await input.press('Enter');
            await page.getByText('Ищем…',{exact:true}).waitFor();
            await page.getByText('Выбрать',{exact:true}).click();
            await page.waitForTimeout(500);
            assert.equal(await page.locator('select[form=catalog-search]').inputValue(),'2');
            await input.fill('W213');
            await input.press('Enter');
            await page.waitForURL(/term=W213/);
            assert.deepEqual(errors,[]);
          } finally {await browser.close()}
        })().catch(error=>{console.error(error);process.exitCode=1});
        """
        result=subprocess.run(['node','-e',script],input=json.dumps(data),capture_output=True,
                              text=True,encoding='utf-8',timeout=50)
        self.assertEqual(result.returncode,0,result.stderr)
