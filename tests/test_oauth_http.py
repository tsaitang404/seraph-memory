"""Real HTTP authorization flow with fictional local identities and callbacks."""
import http.client
import json
import threading
from urllib.parse import urlencode,urlsplit,parse_qs
from test_oauth_store import OAuthFixture
from seraph_platform.service import ToolService,Credential
from seraph_platform.web_server import website,COOKIE
from seraph_platform.oauth_store import hashed,pkce


class OAuthHTTPTests(OAuthFixture):
    def setUp(self):
        super().setUp()
        self.static='fictional-static-agent-credential-00000000000'
        service=ToolService(self.store,[Credential(hashed(self.static),self.owner.principal_id,frozenset([self.scope]),self.now+1000)])
        self.server=website(service,self.a,origin=self.oauth.issuer,oauth=self.oauth)
        self.thread=threading.Thread(target=self.server.serve_forever,kwargs={'poll_interval':.01},daemon=True);self.thread.start();self.addCleanup(self.stop)
    def stop(self):self.server.shutdown();self.thread.join(5);self.server.server_close()
    def http(self,method,path,body=None,headers=None):
        c=http.client.HTTPConnection('127.0.0.1',self.server.server_port,timeout=10)
        c.request(method,path,body,{'Host':'fictional.invalid',**(headers or {})});r=c.getresponse();result=(r.status,r.read(),dict(r.getheaders()));c.close();return result
    def browser_flow(self):
        query=urlencode({'response_type':'code','client_id':self.client,'redirect_uri':'http://127.0.0.1:4001/callback','code_challenge':pkce(self.verifier),'code_challenge_method':'S256','state':'fictional state','resource':self.oauth.resource})
        status,_,headers=self.http('GET','/authorize?'+query,headers={'Sec-Fetch-Site':'cross-site'});self.assertEqual(status,303)
        nonce=parse_qs(urlsplit(headers['Location']).query)['request'][0]
        cookies={'Cookie':COOKIE+'='+self.cookie}
        status,body,_=self.http('GET','/api/oauth/consent?request='+nonce,headers=cookies);self.assertEqual(status,200);plan=json.loads(body)
        data={'request':nonce,'scope_ids':[self.scope],'approved_scopes':['mcp:read'],'plan_digest':plan['plan_digest'],'allow':True}
        status,body,_=self.http('POST','/api/oauth/consent',json.dumps(data),{'Content-Type':'application/json','Origin':self.oauth.issuer,'X-CSRF-Token':self.identity['csrf'],**cookies});self.assertEqual(status,200)
        code=parse_qs(urlsplit(json.loads(body)['redirect_uri']).query)['code'][0]
        status,body,_=self.http('POST','/token',urlencode({'grant_type':'authorization_code','client_id':self.client,'redirect_uri':'http://127.0.0.1:4001/callback','code_verifier':self.verifier,'code':code,'resource':self.oauth.resource}),{'Content-Type':'application/x-www-form-urlencoded'})
        self.assertEqual(status,200);return json.loads(body)
    def rpc(self,token,message,**headers):
        return self.http('POST','/mcp',json.dumps(message),{'Content-Type':'application/json','Accept':'application/json, text/event-stream','Authorization':'Bearer '+token,**headers})
    def test_real_consent_exchange_read_and_write_challenge(self):
        tokens=self.browser_flow()
        status,body,_=self.rpc(tokens['access_token'],{'jsonrpc':'2.0','id':1,'method':'tools/call','params':{'name':'memory_search','arguments':{'scope_id':self.scope,'query':'fictional'}}});self.assertEqual(status,200);self.assertFalse(json.loads(body)['result']['isError'])
        status,body,headers=self.rpc(tokens['access_token'],{'jsonrpc':'2.0','id':2,'method':'tools/call','params':{'name':'source_record','arguments':{'scope_id':self.scope,'system':'test','external_id':'x','content':'x','operation_id':'x'}}})
        self.assertEqual(status,403);self.assertIn('mcp:write',headers['WWW-Authenticate']);self.assertEqual(self.store.db.execute('SELECT count(*) FROM sources').fetchone()[0],0)
    def test_metadata_discovery_and_registration_no_cookie(self):
        for path,key in [('/.well-known/oauth-authorization-server','issuer'),('/.well-known/oauth-protected-resource/mcp','resource')]:
            status,body,headers=self.http('GET',path,headers={'Sec-Fetch-Site':'cross-site'});self.assertEqual(status,200);self.assertIn(key,json.loads(body));self.assertEqual(headers['Access-Control-Allow-Origin'],'*')
        status,_,headers=self.http('OPTIONS','/token',headers={'Origin':'https://client.invalid'});self.assertEqual(status,204);self.assertIn('Authorization',headers['Access-Control-Allow-Headers'])
    def test_cookies_and_static_agent_tokens_cannot_authenticate_public_mcp(self):
        rpc={'jsonrpc':'2.0','id':1,'method':'ping'}
        self.assertEqual(self.rpc(self.static,rpc)[0],401)
        status,_,headers=self.http('POST','/mcp',json.dumps(rpc),{'Cookie':COOKIE+'='+self.cookie,'Content-Type':'application/json','Accept':'application/json, text/event-stream'})
        self.assertEqual(status,401);self.assertIn('resource_metadata=',headers['WWW-Authenticate'])
    def test_duplicate_parameters_redirects_and_csrf_are_rejected(self):
        self.assertEqual(self.http('GET','/authorize?client_id=a&client_id=b')[0],400)
        self.assertEqual(self.http('POST','/token','client_id=a&client_id=b',{'Content-Type':'application/x-www-form-urlencoded'})[0],400)
        nonce=self.begin();plan=self.oauth.consent(self.identity,nonce);data={'request':nonce,'scope_ids':[self.scope],'approved_scopes':['mcp:read'],'plan_digest':plan['plan_digest'],'allow':True}
        status,_,_=self.http('POST','/api/oauth/consent',json.dumps(data),{'Cookie':COOKIE+'='+self.cookie,'Origin':self.oauth.issuer,'Content-Type':'application/json'})
        self.assertEqual(status,403);self.assertEqual(self.oauth.db.execute('SELECT count(*) FROM oauth_codes').fetchone()[0],0)
    def test_foreign_origin_and_live_revoke(self):
        tokens=self.browser_flow();rpc={'jsonrpc':'2.0','id':1,'method':'ping'}
        self.assertEqual(self.rpc(tokens['access_token'],rpc,Origin='https://attacker.invalid')[0],403)
        self.oauth.revoke({'client_id':self.client,'token':tokens['refresh_token']});self.assertEqual(self.rpc(tokens['access_token'],rpc)[0],401)

    def test_basic_client_authentication_and_mixed_secret_rejected(self):
        import base64
        client=self.oauth.register({'redirect_uris':['https://basic.invalid/cb'],'token_endpoint_auth_method':'client_secret_basic'},session=self.owner,client_id='basic-client')
        nonce=self.oauth.begin({'response_type':'code','client_id':client['client_id'],'redirect_uri':'https://basic.invalid/cb','code_challenge':pkce(self.verifier),'code_challenge_method':'S256','resource':self.oauth.resource})
        plan=self.oauth.consent(self.identity,nonce);uri=self.oauth.approve(self.identity,nonce,scope_ids=[self.scope],approved_scopes=['mcp:read'],plan_digest=plan['plan_digest'],allow=True)
        params={'grant_type':'authorization_code','redirect_uri':'https://basic.invalid/cb','code':parse_qs(urlsplit(uri).query)['code'][0],'code_verifier':self.verifier,'resource':self.oauth.resource}
        headers={'Content-Type':'application/x-www-form-urlencoded','Authorization':'Basic '+base64.b64encode((client['client_id']+':'+client['client_secret']).encode()).decode()}
        self.assertEqual(self.http('POST','/token',urlencode({**params,'client_secret':client['client_secret']}),headers)[0],401)
        status,body,response_headers=self.http('POST','/token',urlencode(params),headers);self.assertEqual(status,200);self.assertIn('access_token',json.loads(body));self.assertEqual(response_headers['Cache-Control'],'no-store')

    def test_notifications_have_empty_body_and_invalid_json_is_rpc_error(self):
        tokens=self.exchange();headers={'Content-Type':'application/json','Accept':'application/json, text/event-stream','Authorization':'Bearer '+tokens['access_token']}
        status,body,response=self.http('POST','/mcp',json.dumps({'jsonrpc':'2.0','method':'notifications/initialized'}),headers)
        self.assertEqual(status,202);self.assertEqual(body,b'');self.assertEqual(response['Content-Length'],'0')
        status,body,_=self.http('POST','/mcp','{broken',headers);self.assertEqual(status,400);self.assertEqual(json.loads(body)['error']['code'],-32700)

    def test_management_endpoints_csrf_and_stale_preview(self):
        headers={'Cookie':COOKIE+'='+self.cookie,'Origin':self.oauth.issuer,'Content-Type':'application/json','X-CSRF-Token':self.identity['csrf']}
        status,body,_=self.http('GET','/api/oauth/status',headers=headers);self.assertEqual(status,200);self.assertTrue(json.loads(body)['is_owner'])
        status,body,_=self.http('GET','/api/oauth/clients?limit=1',headers=headers);self.assertEqual(status,200);self.assertEqual(json.loads(body)['items'][0]['client_id'],self.client)
        values={'client_id':self.client,'enabled':False,'expected_revision':1}
        self.assertEqual(self.http('POST','/api/oauth/client-preview',json.dumps(values),{k:v for k,v in headers.items() if k!='X-CSRF-Token'})[0],403)
        status,body,_=self.http('POST','/api/oauth/client-preview',json.dumps(values),headers);self.assertEqual(status,200);plan=json.loads(body)
        self.assertEqual(self.http('POST','/api/oauth/client-apply',json.dumps({**values,'plan_digest':plan['plan_digest']}),headers)[0],200)
        self.assertEqual(self.http('POST','/api/oauth/client-apply',json.dumps({**values,'plan_digest':plan['plan_digest']}),headers)[0],409)
        status,_,_=self.http('GET','/oauth-management.mjs');self.assertEqual(status,200)


    def test_read_delegation_lists_paginated_native_tools_and_revocation_stops_listing(self):
        tokens=self.browser_flow();token=tokens['access_token'];cursor=None;names=[];first_cursor=None
        before=self.store.db.total_changes
        for _ in range(20):
            status,body,_=self.rpc(token,{'jsonrpc':'2.0','id':'catalog','method':'tools/list',
                'params':{} if cursor is None else {'cursor':cursor}},**{'MCP-Protocol-Version':'2025-11-25'})
            self.assertEqual(status,200);value=json.loads(body);self.assertNotIn('error',value)
            page=value['result'];self.assertLessEqual(len(page['tools']),50)
            names.extend(tool['name'] for tool in page['tools']);cursor=page.get('nextCursor')
            if first_cursor is None:first_cursor=cursor
            if cursor is None:break
        else:self.fail('OAuth native catalog pagination did not terminate')
        self.assertIn('memory_search',names);self.assertNotIn('source_record',names)
        self.assertNotIn('model_configuration_configure',names);self.assertEqual(len(names),len(set(names)))
        status,body,_=self.rpc(token,{'jsonrpc':'2.0','id':'capabilities','method':'tools/call',
            'params':{'name':'memory_capabilities','arguments':{'scope_id':self.scope}}})
        self.assertEqual(status,200);result=json.loads(body)['result'];self.assertFalse(result['isError'])
        capabilities=json.loads(result['content'][0]['text'])
        grouped={t['name'] for group in capabilities['groups'].values() for t in group}
        self.assertTrue(grouped<=set(names));self.assertNotIn('knowledge_assess',grouped)
        self.assertTrue(capabilities['groups_filtered_by_scope_permissions'])
        self.assertEqual(self.store.db.total_changes,before)
        self.oauth.revoke({'client_id':self.client,'token':tokens['refresh_token']})
        status,_,_=self.rpc(token,{'jsonrpc':'2.0','id':'revoked-list','method':'tools/list',
            'params':{} if first_cursor is None else {'cursor':first_cursor}})
        self.assertEqual(status,401)


import unittest

class ConcurrentShutdownTests(unittest.TestCase):
    def test_server_close_waits_for_admitted_handler(self):
        from http.server import BaseHTTPRequestHandler
        from seraph_platform.service import GatewayHTTPServer
        entered=threading.Event();release=threading.Event();closed=threading.Event()
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*args):pass
            def do_GET(self):
                entered.set();release.wait(5);self.send_response(200);self.end_headers()
        server=GatewayHTTPServer(('127.0.0.1',0),Handler)
        serving=threading.Thread(target=server.serve_forever,kwargs={'poll_interval':.01});serving.start()
        def request():
            c=http.client.HTTPConnection('127.0.0.1',server.server_port,timeout=8)
            try:c.request('GET','/');c.getresponse().read()
            finally:c.close()
        caller=threading.Thread(target=request);caller.start();closing=None
        try:
            self.assertTrue(entered.wait(3));server.shutdown();serving.join(3)
            def close():server.server_close();closed.set()
            closing=threading.Thread(target=close);closing.start();self.assertFalse(closed.wait(.1))
            release.set();self.assertTrue(closed.wait(3))
        finally:
            release.set();server.shutdown();serving.join(3);caller.join(3)
            if closing:closing.join(3)
            server.server_close()
