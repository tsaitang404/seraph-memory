"""Owner-only upstream browser broker, using an actual fictional TLS provider."""
import unittest
from urllib.parse import urlsplit,parse_qs
import test_upstream_vault as fixtures
from seraph_platform.core import PlatformError
from seraph_platform.plugins import PluginRegistry
from seraph_platform.gateway import Gateway
from seraph_platform.service import ToolService
from seraph_platform.web_auth import WebAccounts
from seraph_platform.upstream_web import UpstreamWeb

class UpstreamWebTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.VaultTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.store=self.f.platform;self.owner=self.f.owner;self.scope=self.store.create_scope(self.owner,'Browser fixture')
        PluginRegistry(self.store).configure(self.owner,self.scope,plugin_id='gateway',enabled=True,grants=['upstreams.read','upstreams.configure'],config={},expected_revision=0,reason='Fictional browser fixture',operation_id='browser-plugin')
        self.gateway=Gateway(self.store);self.config={'name':'Existing fictional MCP','endpoint':self.f.f.resource,'transport':'streamable-http','auth':'bearer','credential_ref':self.f.reference,'verification_tool':'echo'}
        self.gateway.configure(self.owner,self.scope,upstream_id='existing',values=self.config,expected_revision=0,reason='Existing fixture',operation_id='browser-config')
        self.accounts=WebAccounts(self.f.folder/'accounts.db',clock=lambda:self.f.f.now);self.addCleanup(self.accounts.close)
        self.accounts.create('admin','fictional-password-123',principal_id=self.owner.principal_id,scope_ids=[self.scope])
        self.identity=self.login();self.service=ToolService(self.store,[]);self.broker=self.open()
    def login(self):return self.accounts.session(self.accounts.login('admin','fictional-password-123'))
    def open(self):return UpstreamWeb(self.service,self.accounts,self.f.vault,origin='https://fictional.invalid',providers={(self.scope,'existing'):(self.f.f.client,['read'])})
    def begin(self):
        plan=self.broker.preview(self.identity,self.scope,'existing')
        result=self.broker.begin(self.identity,self.scope,'existing',plan['plan_digest'])
        state=parse_qs(urlsplit(result['authorization_url']).query)['state'][0]
        return result,{'state':state,'code':'fictional-code','iss':self.f.f.issuer}
    def error(self,code,fn):
        with self.assertRaises(PlatformError) as caught:fn()
        self.assertEqual(caught.exception.code,code)
    def test_views_are_read_only_and_completion_does_not_switch_gateway(self):
        before=self.gateway.get(self.owner,self.scope,upstream_id='existing')
        self.assertEqual(len(self.broker.connections(self.identity)['items']),1)
        self.broker.preview(self.identity,self.scope,'existing')
        self.assertEqual(self.f.vault.db.execute('SELECT count(*) FROM upstream_authorizations').fetchone()[0],0)
        result,reply=self.begin();self.broker=self.open()
        completed=self.broker.complete(self.identity,reply)
        self.assertEqual(completed['state'],'ready');self.assertFalse(completed['activation_available'])
        self.assertEqual(self.gateway.get(self.owner,self.scope,upstream_id='existing'),before)
        self.error('GATEWAY_OAUTH_STATE',lambda:self.broker.complete(self.identity,reply))
    def test_other_cookie_cannot_exchange_but_owner_can_cancel(self):
        result,reply=self.begin();other=self.login()
        self.error('GATEWAY_OAUTH_WEB_SESSION',lambda:self.broker.complete(other,reply))
        self.broker.cancel(other,result['pending_id'])
        self.assertEqual(self.f.vault.status(self.owner,self.f.reference)['state'],'ready')
        self.error('GATEWAY_OAUTH_STATE',lambda:self.broker.complete(self.identity,reply))
    def test_stale_review_and_changed_connection_are_rejected(self):
        plan=self.broker.preview(self.identity,self.scope,'existing')
        self.error('REVISION_CONFLICT',lambda:self.broker.begin(self.identity,self.scope,'existing','stale'))
        result,reply=self.begin()
        self.gateway.configure(self.owner,self.scope,upstream_id='existing',values={**self.config,'name':'Changed fixture'},expected_revision=1,reason='Changed fixture',operation_id='changed')
        self.error('REVISION_CONFLICT',lambda:self.broker.complete(self.identity,reply))
        self.assertEqual(self.f.vault.status(self.owner,self.f.reference)['revision'],1)
    def test_callback_rejects_unknown_fields_and_wrong_state(self):
        _,reply=self.begin()
        self.error('GATEWAY_OAUTH_STATE',lambda:self.broker.complete(self.identity,{**reply,'access_token':'fictional'}))
        self.error('GATEWAY_OAUTH_STATE',lambda:self.broker.complete(self.identity,{**reply,'state':'unknown'}))
    def test_http_requires_cookie_csrf_and_same_origin_but_callback_get_is_static(self):
        import json,threading
        from http.client import HTTPConnection
        from seraph_platform.web_server import website,COOKIE
        server=website(self.service,self.accounts,origin=self.broker.origin,upstream_authorization=self.broker)
        thread=threading.Thread(target=server.serve_forever,kwargs={'poll_interval':.01},daemon=True);thread.start()
        def http(method,path,body=None,headers=None):
            connection=HTTPConnection('127.0.0.1',server.server_port,timeout=10)
            connection.request(method,path,None if body is None else json.dumps(body),{'Host':'fictional.invalid',**(headers or {})})
            response=connection.getresponse();result=response.status,response.read(),dict(response.getheaders());connection.close();return result
        try:
            self.assertEqual(http('GET','/api/upstream-oauth/status')[0],401)
            cookie=self.accounts.login('admin','fictional-password-123');identity=self.accounts.session(cookie)
            headers={'Cookie':COOKIE+'='+cookie,'Content-Type':'application/json','Origin':self.broker.origin}
            body={'scope_id':self.scope,'upstream_id':'existing'}
            self.assertEqual(http('POST','/api/upstream-oauth/preview',body,headers)[0],403)
            headers['X-CSRF-Token']=identity['csrf']
            self.assertEqual(http('POST','/api/upstream-oauth/preview',body,headers)[0],200)
            self.assertEqual(http('POST','/api/upstream-oauth/preview',body,{**headers,'Origin':'https://foreign.invalid'})[0],401)
            status,raw,response_headers=http('GET','/oauth/upstream/callback?code=secret-marker&state=unknown',headers={'Sec-Fetch-Site':'cross-site'})
            self.assertEqual(status,200);self.assertNotIn(b'secret-marker',raw)
            self.assertEqual(response_headers['Referrer-Policy'],'no-referrer')
            self.assertEqual(self.f.vault.db.execute('SELECT count(*) FROM upstream_authorizations').fetchone()[0],0)
        finally:server.shutdown();thread.join(5);server.server_close()
    def test_expired_original_session_cannot_complete(self):
        from seraph_platform.web_auth import LoginError
        _,reply=self.begin()
        self.accounts.db.execute('UPDATE web_sessions SET expires_at=? WHERE digest=?',(self.f.f.now-1,self.identity['digest']))
        with self.assertRaises(LoginError):self.broker.complete(self.identity,reply)
        self.assertEqual(self.f.vault.status(self.owner,self.f.reference)['revision'],1)
    def test_reference_shared_outside_account_scope_blocks_authorization(self):
        other=self.store.create_scope(self.owner,'Excluded browser scope')
        PluginRegistry(self.store).configure(self.owner,other,plugin_id='gateway',enabled=True,grants=['upstreams.read','upstreams.configure'],config={},expected_revision=0,reason='Fictional other scope',operation_id='other-plugin')
        self.gateway.configure(self.owner,other,upstream_id='existing',values=self.config,expected_revision=0,reason='Fictional shared reference',operation_id='other-config')
        self.error('FORBIDDEN',lambda:self.broker.preview(self.identity,self.scope,'existing'))
