import hashlib
import http.client
import json
from pathlib import Path
import secrets
import tempfile
import threading
import unittest

from seraph_platform import PlatformStore,Session
from seraph_platform.service import ToolService
from seraph_platform.web_auth import WebAccounts
from seraph_platform.web_server import website,COOKIE


class WebsiteTests(unittest.TestCase):
    def setUp(self):
        scratch=Path(__file__).resolve().parents[1]/'artifacts/web-tests';scratch.mkdir(parents=True,exist_ok=True)
        self.tmp=tempfile.TemporaryDirectory(dir=scratch);self.root=Path(self.tmp.name)
        self.store=PlatformStore(self.root/'knowledge.db');self.owner=Session(self.store.bootstrap('Test','Owner')['principal_id'])
        self.scope=self.store.create_scope(self.owner,'Allowed');self.other=self.store.create_scope(self.owner,'Other')
        self.accounts=WebAccounts(self.root/'accounts.db');self.password=secrets.token_urlsafe(24)
        self.accounts.create('admin',self.password,principal_id=self.owner.principal_id,scope_ids=[self.scope])
        self.server=website(ToolService(self.store,[]),self.accounts,origin='https://seraph.example')
        self.thread=threading.Thread(target=self.server.serve_forever,kwargs={'poll_interval':.01},daemon=True);self.thread.start()
    def tearDown(self):
        self.server.shutdown();self.thread.join();self.server.server_close();self.accounts.close();self.store.close();self.tmp.cleanup()
    def request(self,path,body=None,*,token=None,csrf=None,origin='https://seraph.example',host='seraph.example'):
        connection=http.client.HTTPConnection('127.0.0.1',self.server.server_port,timeout=10)
        headers={'Host':host}
        if token:headers['Cookie']=COOKIE+'='+token
        if csrf:headers['X-CSRF-Token']=csrf
        if body is not None:
            headers.update({'Content-Type':'application/json','Origin':origin})
        connection.request('GET' if body is None else 'POST',path,body=None if body is None else json.dumps(body),headers=headers)
        response=connection.getresponse();data=response.read();status=response.status;response_headers=dict(response.getheaders());connection.close()
        return status,data,response_headers
    def login(self):
        status,_,headers=self.request('/auth/login',{'username':'admin','password':self.password});self.assertEqual(status,200)
        cookie=headers['Set-Cookie'];self.assertIn('Secure',cookie);self.assertIn('HttpOnly',cookie);self.assertIn('SameSite=Strict',cookie)
        token=cookie.split(';')[0].split('=',1)[1];status,body,_=self.request('/api/session',token=token);self.assertEqual(status,200)
        return token,json.loads(body)['csrf']
    def test_anonymous_assets_do_not_include_knowledge(self):
        status,body,headers=self.request('/');self.assertEqual(status,200);self.assertIn(b'login-form',body)
        self.assertEqual(headers['Cache-Control'],'no-store');self.assertIn("frame-ancestors 'none'",headers['Content-Security-Policy'])
        for path in ('/api/session','/api/tools','/api/overview','/api/entities?scope='+self.scope):self.assertEqual(self.request(path)[0],401)
    def test_l1_processing_assets_and_authenticated_full_workbench(self):
        for path in ('/plugins-ui.mjs','/profiles-ui.mjs','/settings-ui.mjs','/processing-ui.mjs','/app.js'):
            status,body,_=self.request(path);self.assertEqual(status,200);self.assertNotIn(b'fictional-cache-content',body)
        from seraph_platform.cache import MemoryCache
        created=MemoryCache(self.store).create(self.owner,self.scope,name='memory/FICTIONAL.md',content='fictional-cache-content',auto_compress=False,operation_id='web-fixture')
        token,csrf=self.login()
        payload={'name':'cache_workbench_get','arguments':{'scope_id':self.scope,'cache_id':created['cache_id']}}
        status,body,_=self.request('/api/call',payload,token=token,csrf=csrf)
        self.assertEqual(status,200);self.assertEqual(json.loads(body)['result']['cache']['content'],'fictional-cache-content')
        self.assertEqual(self.request('/api/call',payload,token=token)[0],403)

    def test_login_overview_scope_and_logout(self):
        token,csrf=self.login();status,body,_=self.request('/api/overview',token=token)
        self.assertEqual(status,200);self.assertEqual([r['id'] for r in json.loads(body)['scopes']],[self.scope])
        self.assertEqual(self.request('/api/entities?scope='+self.other,token=token)[0],401)
        self.assertEqual(self.request('/auth/logout',{},token=token,csrf=csrf)[0],200)
        self.assertEqual(self.request('/api/session',token=token)[0],401)
    def test_csrf_origin_host_and_injected_identity(self):
        token,csrf=self.login()
        self.assertEqual(self.request('/auth/logout',{},token=token)[0],403)
        self.assertEqual(self.request('/auth/logout',{},token=token,csrf=csrf,origin='https://attacker.example')[0],401)
        self.assertEqual(self.request('/api/session',token=token,host='attacker.example')[0],401)
        payload={'name':'plugin_list','arguments':{'scope_id':self.scope,'principal_id':self.owner.principal_id}}
        self.assertEqual(self.request('/api/call',payload,token=token,csrf=csrf)[0],400)
        payload['arguments']={'scope_id':self.other}
        status,body,_=self.request('/api/call',payload,token=token,csrf=csrf);self.assertEqual(status,400);self.assertEqual(json.loads(body)['error'],'NOT_FOUND')
    def test_real_tool_read_write_and_live_revocation(self):
        token,csrf=self.login();payload={'name':'plugin_list','arguments':{'scope_id':self.scope}}
        status,body,_=self.request('/api/call',payload,token=token,csrf=csrf);self.assertEqual(status,200);self.assertEqual({item['manifest']['id'] for item in json.loads(body)['result']['items']},{'gateway','git','hermes','trilium'});self.assertFalse(next(item for item in json.loads(body)['result']['items'] if item['manifest']['id']=='git')['enabled'])
        self.accounts.reset_password('admin','another-fictional-password')
        self.assertEqual(self.request('/api/call',payload,token=token,csrf=csrf)[0],401)
    def test_password_change_revokes_sessions_and_requires_old_password(self):
        first,csrf=self.login();second,_=self.login()
        self.assertEqual(self.request('/auth/password',{'old_password':'wrong','new_password':'another-fictional-password'},token=first,csrf=csrf)[0],401)
        self.assertEqual(self.request('/auth/password',{'old_password':self.password,'new_password':'another-fictional-password'},token=first,csrf=csrf)[0],200)
        for token in (first,second):self.assertEqual(self.request('/api/session',token=token)[0],401)
    def test_no_public_signup_and_no_path_escape(self):
        self.assertEqual(self.request('/auth/signup',{'username':'attacker','password':self.password})[0],401)
        self.assertEqual(self.request('/../web_auth.py')[0],401)
        self.assertEqual(self.accounts.db.execute('SELECT count(*) FROM accounts').fetchone()[0],1)

    def test_disabled_oauth_status_requires_login_and_does_not_migrate_accounts(self):
        self.assertEqual(self.request('/api/oauth/status')[0],401)
        token,_=self.login();status,body,_=self.request('/api/oauth/status',token=token)
        self.assertEqual(status,200);self.assertEqual(json.loads(body),{'enabled':False})
        self.assertEqual(self.accounts.db.execute('PRAGMA user_version').fetchone()[0],1)
        self.assertEqual(self.accounts.db.execute("SELECT count(*) FROM sqlite_master WHERE name='oauth_clients'").fetchone()[0],0)
        status,_,headers=self.request('/oauth-management.mjs');self.assertEqual(status,200);self.assertTrue(headers['Content-Type'].startswith('text/javascript'))


if __name__=='__main__':unittest.main()
