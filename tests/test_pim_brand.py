"""Локальный значок GS и видимость марки PIM до и после входа."""
from hashlib import sha256
import secrets
import unittest
from unittest.mock import patch

import admin


class PimBrand(unittest.TestCase):
    def test_icon_and_navigation(self):
        path = admin.ROOT/('test-brand-'+secrets.token_hex(12)+'.sqlite3')
        self.addCleanup(path.unlink,missing_ok=True)
        password = secrets.token_urlsafe()
        admin.initialize(path,'tester',password)
        app = admin.create_app(path)
        app.testing = True
        client = app.test_client()
        with patch.object(admin,'connect',side_effect=AssertionError('Значку не нужна база')):
            with client.get('/static/favicon.ico') as response:
                self.assertEqual(response.status_code,200)
                self.assertEqual(response.mimetype,'image/x-icon')
                self.assertEqual(sha256(response.data).hexdigest(),
                                 '9c1a2d3e582c05f1337f52b57a4ff532b034b4b108c47df416df91060b70f01e')
            self.assertEqual(client.get('/static/brands/test.png').status_code,404)
            self.assertEqual(client.get('/static/other.ico').status_code,404)
        login = client.get('/login')
        with client.session_transaction() as state:
            token = state['csrf']
        result = client.post('/login',data=dict(login='tester',password=password,csrf=token))
        self.assertEqual(result.status_code,302)
        for response in (login,client.get('/users')):
            self.assertEqual(response.status_code,200)
            self.assertIn("img-src 'self'",response.headers['Content-Security-Policy'])
            html = response.get_data(as_text=True)
            for marker in ('· GS PIM</title>','rel="icon" href="/static/favicon.ico"',
                           '<img src="/static/favicon.ico"','<strong>PIM</strong>','#00679e','#d83124'):
                self.assertIn(marker,html)
            self.assertNotIn('127.0.0.1:8765',html)
