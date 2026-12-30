"""Боковая колонка на длинной и короткой странице. Для запуска нужны Playwright и Edge."""
import json
import os
import subprocess
import unittest

from flask import Flask, g, render_template
from pathlib import Path


@unittest.skipUnless(os.environ.get('PIM_EDGE_TEST') == '1', 'Нужен браузерный запуск с Playwright')
class Navigation(unittest.TestCase):
    def test_sidebar_spans_document(self):
        pages = []
        app = Flask(__name__, template_folder=str(Path(__file__).resolve().parents[1]/'app/templates'))
        with app.test_request_context('/'):
            g.user = dict(login='tester', reset=False, owner=False)
            g.categories = ['compressor']
            for g.allowed in (set(), {'catalog.read', 'cross.read', 'cross.propose'}):
                pages.append(render_template('admin.html', view='error', use_pg=True))
        # Проверяем реальную высоту колонки при прокрутке, включая область под окном.
        script = """
        const {chromium} = require('playwright');
        const assert = require('node:assert/strict');
        const pages = JSON.parse(require('node:fs').readFileSync(0,'utf8'));
        (async()=>{
          const browser = await chromium.launch({channel:'msedge',headless:true});
          try {
            const page = await browser.newPage();
            for (const html of pages) for (const width of [390,1360]) {
              await page.setViewportSize({width,height:640});
              await page.setContent(html);
              for (const height of [150,1800]) {
                const state = await page.evaluate(height=>{
                  document.querySelector('main').style.minHeight = height+'px';
                  const doc = document.documentElement;
                  scrollTo(0,doc.scrollHeight);
                  const rail = document.querySelector('.rail');
                  return [rail.offsetHeight>=doc.scrollHeight-1,
                          rail.querySelector('.brand').getBoundingClientRect().top>=0,
                          doc.scrollWidth<=innerWidth];
                },height);
                assert.deepEqual(state,[true,true,true]);
              }
              if (width<1000) {
                await page.click('.rail .toggle');
                assert(await page.isVisible('.shade'));
                await page.mouse.click(width-10,150);
                assert(!await page.isVisible('.shade'));
              }
            }
          } finally {await browser.close()}
        })().catch(error=>{console.error(error);process.exitCode=1});
        """
        result = subprocess.run(['node','-e',script], input=json.dumps(pages), capture_output=True,
                                text=True, encoding='utf-8', timeout=60)
        self.assertEqual(result.returncode,0,result.stderr)
