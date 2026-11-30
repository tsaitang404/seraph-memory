"""OAuth delegation reaches the existing real TLS router without token forwarding."""
import http.client,json,threading,unittest
from urllib.parse import urlsplit,parse_qs
from pathlib import Path
import test_gateway_routing as routing_fixtures
from seraph_platform.web_auth import WebAccounts
from seraph_platform.oauth_store import OAuthStore,pkce
from seraph_platform.web_server import website

class OAuthRoutingTests(unittest.TestCase):
    def setUp(self):
        self.f=routing_fixtures.RoutingTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.a=WebAccounts(Path(self.f.http.temp.name)/'oauth-accounts.db',clock=lambda:self.f.http.now);self.addCleanup(self.a.close)
        self.a.create('caller','fictional-password-123',principal_id=self.f.agent.principal_id,scope_ids=[self.f.scope]);self.identity=self.a.session(self.a.login('caller','fictional-password-123'))
        self.o=OAuthStore(self.f.store,self.a,issuer='https://fictional.invalid',owner_principal_id=self.f.owner.principal_id,allow_registration=True);self.addCleanup(self.o.close)
        self.client=self.o.register({'redirect_uris':['https://client.invalid/callback']})['client_id']
        self.server=website(self.f.http.service,self.a,origin=self.o.issuer,oauth=self.o)
        self.thread=threading.Thread(target=self.server.serve_forever,kwargs={'poll_interval':.01},daemon=True);self.thread.start();self.addCleanup(self.stop)
    def stop(self):self.server.shutdown();self.thread.join(5);self.server.server_close()
    def token(self,scope):
        verifier='x'*43;nonce=self.o.begin({'response_type':'code','client_id':self.client,'redirect_uri':'https://client.invalid/callback','code_challenge':pkce(verifier),'code_challenge_method':'S256','resource':self.o.resource,'scope':scope})
        p=self.o.consent(self.identity,nonce);uri=self.o.approve(self.identity,nonce,scope_ids=[self.f.scope],approved_scopes=[scope],plan_digest=p['plan_digest'],allow=True);code=parse_qs(urlsplit(uri).query)['code'][0]
        return self.o.token({'grant_type':'authorization_code','client_id':self.client,'code':code,'code_verifier':verifier,'redirect_uri':'https://client.invalid/callback','resource':self.o.resource})['access_token']
    def call(self,token,name,args):
        c=http.client.HTTPConnection('127.0.0.1',self.server.server_port,timeout=15)
        body={'jsonrpc':'2.0','id':1,'method':'tools/call','params':{'name':name,'arguments':args}}
        c.request('POST','/mcp',json.dumps(body),{'Host':'fictional.invalid','Authorization':'Bearer '+token,'Content-Type':'application/json','Accept':'application/json, text/event-stream'})
        r=c.getresponse();status=r.status;value=json.loads(r.read());c.close();return status,value
    def test_read_oauth_token_routes_actual_tls_upstream_and_revocation_blocks(self):
        self.f.policy();token=self.token('mcp:read');args={'scope_id':self.f.scope,'arguments':{},'operation_id':'oauth-read'}
        status,value=self.call(token,self.f.read_name,args);self.assertEqual(status,200);self.assertFalse(value['result']['isError']);self.assertIn('Transient',value['result']['content'][0]['text'])
        self.assertNotIn(token,json.dumps(self.f.f.requests))
        self.o.revoke({'client_id':self.client,'token':token});before=len(self.f.f.requests)
        self.assertEqual(self.call(token,self.f.read_name,{**args,'operation_id':'after-revoke'})[0],401);self.assertEqual(len(self.f.f.requests),before)
        self.assertIsNone(self.f.http.service.credential_lookup)
        self.assertFalse(self.f.routed(operation='original-static-after-oauth-revoke')['result']['isError'])
    def test_read_token_cannot_consume_write_approval_but_write_token_can(self):
        self.f.policy('inspect','write');args={'value':'Fictional mutation'};approval=self.f.approve(args,'oauth-write')
        envelope={'scope_id':self.f.scope,'arguments':args,'operation_id':'oauth-write','approval_id':approval}
        before=len(self.f.f.requests);self.assertEqual(self.call(self.token('mcp:read'),self.f.write_name,envelope)[0],403);self.assertEqual(len(self.f.f.requests),before);self.assertEqual(self.f.remote_writes,0)
        status,value=self.call(self.token('mcp:write'),self.f.write_name,envelope);self.assertEqual(status,200);self.assertFalse(value['result']['isError']);self.assertEqual(self.f.remote_writes,1)
