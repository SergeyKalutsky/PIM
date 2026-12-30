"""Автообновление панели проверяем на отдельной базе без рабочего сервера."""
import os
import re
import secrets
import unittest
from unittest.mock import patch

import admin
import dev_reload


class DevReload(unittest.TestCase):
    def setUp(self):
        self.path=admin.ROOT/('test-access-'+secrets.token_hex(12)+'.sqlite3')
        admin.initialize(self.path,'developer',secrets.token_urlsafe())
        self.addCleanup(self.path.unlink)

    def test_normal_run_has_no_reload(self):
        client=admin.create_app(self.path).test_client()
        response=client.get('/login')
        self.assertNotIn(b'dev-update',response.data)
        self.assertNotIn('connect-src',response.headers['Content-Security-Policy'])
        self.assertEqual(client.get('/_dev/revision').status_code,404)

    def test_poll_and_script_are_dev_only(self):
        app=admin.create_app(self.path,dev=True)
        client=app.test_client()
        self.assertTrue(app.jinja_env.auto_reload)
        self.assertFalse(app.debug)
        with patch.object(admin,'connect',side_effect=AssertionError('Опрос открыл базу')):
            revision=client.get('/_dev/revision')
            self.assertEqual(set(revision.json),{'revision'})
            self.assertEqual(client.get('/_dev/revision').json,revision.json)
            self.assertNotIn('Set-Cookie',revision.headers)
            self.assertEqual(revision.headers['Cache-Control'],'no-store')
        response=client.get('/login')
        html=response.get_data(as_text=True)
        self.assertIn(revision.json['revision'],html)
        nonce=re.search(r'<script nonce="([^"]+)"',html)[1]
        self.assertIn("script-src 'nonce-"+nonce+"'",response.headers['Content-Security-Policy'])
        self.assertNotIn(nonce,client.get('/login').get_data(as_text=True))
        post=client.post('/login',data={})
        self.assertEqual(post.status_code,403)
        self.assertNotIn(b'dev-update',post.data)

    def test_key_survives_reload_but_not_manual_restart(self):
        def start(child):
            app=admin.create_app(self.path,dev=True)
            with patch.object(app,'run') as run, patch.object(dev_reload,'is_running_from_reloader',return_value=child):
                dev_reload.serve(app)
                self.assertTrue(run.call_args.kwargs['use_reloader'])
                self.assertFalse(run.call_args.kwargs['use_debugger'])
            return app
        with patch.dict(os.environ):
            parent=start(False)
            with patch.dict(os.environ):
                first=start(True)
            second=start(True)
            self.assertEqual(parent.secret_key,first.secret_key)
            self.assertEqual(first.secret_key,second.secret_key)
            self.assertNotEqual(first.test_client().get('/_dev/revision').json,
                                second.test_client().get('/_dev/revision').json)
            self.assertNotEqual(first.secret_key,start(False).secret_key)
