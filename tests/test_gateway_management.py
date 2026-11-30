"""Account-authenticated gateway management against existing platform identities."""
import http.client,json,secrets,threading,unittest
from pathlib import Path
import test_gateway as fixtures
from seraph_platform import PlatformError,Session
from seraph_platform.service import ToolService
from seraph_platform.web_auth import WebAccounts
from seraph_platform.web_server import website,COOKIE
from seraph_platform.gateway_routing import GatewayRouting

class ManagementTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.GatewayTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.store=self.f.store;self.owner=self.f.owner;self.scope=self.f.scope;self.routing=GatewayRouting(self.store)
        self.accounts=WebAccounts(Path(self.f.f.f.temp.name)/'gateway-accounts.db');self.addCleanup(self.accounts.close)
        self.password=secrets.token_urlsafe(24);self.accounts.create('admin',self.password,principal_id=self.owner.principal_id,scope_ids=[self.scope])
        self.accounts.create('reader',self.password,principal_id=self.f.f.f.agent.principal_id,scope_ids=[self.scope])
        self.server=website(ToolService(self.store,[]),self.accounts,origin='https://seraph.example');self.thread=threading.Thread(target=self.server.serve_forever,kwargs={'poll_interval':.01},daemon=True);self.thread.start();self.addCleanup(self.stop)
    def stop(self):self.server.shutdown();self.thread.join();self.server.server_close()
    def request(self,path,body=None,*,session=None,csrf=True):
        c=http.client.HTTPConnection('127.0.0.1',self.server.server_port,timeout=10);headers={'Host':'seraph.example'}
        if session:
            headers['Cookie']=COOKIE+'='+session[0]
            if csrf:headers['X-CSRF-Token']=session[1]
        if body is not None:headers.update({'Origin':'https://seraph.example','Content-Type':'application/json'})
        c.request('GET' if body is None else 'POST',path,body=None if body is None else json.dumps(body),headers=headers);r=c.getresponse();raw=r.read();status=r.status;h=dict(r.getheaders());c.close();return status,raw,h
    def login(self,name='admin'):
        status,_,headers=self.request('/auth/login',{'username':name,'password':self.password});self.assertEqual(status,200);token=headers['Set-Cookie'].split(';')[0].split('=',1)[1]
        status,raw,_=self.request('/api/session',session=(token,''));self.assertEqual(status,200);return token,json.loads(raw)['csrf']
    def api(self,session,name,**args):
        status,raw,_=self.request('/api/call',{'name':name,'arguments':{'scope_id':self.scope,**args}},session=session);return status,json.loads(raw)
    def discovery(self):
        self.f.registry.configure(self.owner,self.scope,plugin_id='gateway',enabled=True,grants=['upstreams.read','upstreams.configure','tools.verify','tools.route','tools.write'],config={},expected_revision=1,reason='Synthetic gateway review',operation_id='management-plugin')
        self.f.discover();self.assertEqual(self.f.process()['state'],'succeeded')
    def test_asset_and_configuration_preview_save_exact_digest_and_replay(self):
        status,raw,_=self.request('/gateway-ui.mjs');self.assertEqual(status,200);self.assertIn(b'createGatewayUI',raw)
        session=self.login();before=self.store.db.execute('SELECT count(*) FROM operations').fetchone()[0]
        status,p=self.api(session,'gateway_upstream_preview',upstream_id='synthetic',values={**self.f.config,'name':'Reviewed service'});self.assertEqual(status,200);p=p['result'];self.assertEqual(p['expected_revision'],1);self.assertFalse(p['network_request_made']);self.assertEqual(self.store.db.execute('SELECT count(*) FROM operations').fetchone()[0],before)
        args=dict(upstream_id='synthetic',values=p['values'],expected_revision=1,plan_digest=p['plan_digest'],reason='Exact UI review',operation_id='save-existing')
        status,result=self.api(session,'gateway_upstream_configure',**args);self.assertEqual(status,200);self.assertEqual(result['result']['revision'],2);self.assertEqual(self.api(session,'gateway_upstream_configure',**args),(status,result));self.assertEqual(self.f.requests,[])
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM gateway_upstream_heads').fetchone()[0],1)
    def test_stale_preview_and_cross_scope_or_csrf_cannot_change_configuration(self):
        session=self.login();_,p=self.api(session,'gateway_upstream_preview',upstream_id='synthetic',values=self.f.config);p=p['result']
        self.f.api.configure(self.owner,self.scope,upstream_id='synthetic',values={**self.f.config,'name':'Concurrent edit'},expected_revision=1,reason='Another review',operation_id='concurrent-edit')
        args=dict(upstream_id='synthetic',values=p['values'],expected_revision=1,plan_digest=p['plan_digest'],reason='Stale review',operation_id='stale-review')
        status,r=self.api(session,'gateway_upstream_configure',**args);self.assertEqual(status,400);self.assertEqual(r['error'],'REVISION_CONFLICT')
        body={'name':'gateway_upstream_preview','arguments':{'scope_id':self.scope,'upstream_id':'synthetic','values':self.f.config}}
        self.assertEqual(self.request('/api/call',body,session=session,csrf=False)[0],403)
        body['arguments']['scope_id']=self.f.f.f.private;self.assertEqual(self.request('/api/call',body,session=session)[0],400);self.assertEqual(self.f.current()['revision'],2);self.assertEqual(self.f.requests,[])
    def test_existing_identity_pages_are_tenant_scoped_read_only_and_admin_only(self):
        self.store.db.execute("INSERT INTO workspaces VALUES ('foreign-workspace','Foreign workspace')");self.store.db.execute("INSERT INTO principals(id,workspace_id,name,admin) VALUES ('foreign-owner','foreign-workspace','Foreign owner',1)");foreign=Session('foreign-owner')
        disabled=self.store.provision_principal(self.owner,'Disabled existing');self.store.db.execute('UPDATE principals SET disabled=1 WHERE id=?',(disabled,))
        for n in range(27):self.store.provision_principal(self.owner,'Existing '+str(n))
        before=self.store.db.execute('SELECT count(*) FROM principals').fetchone()[0];grants=list(self.store.db.execute('SELECT * FROM scope_grants'))
        admin=self.login();status,r=self.api(admin,'gateway_caller_list',limit=25);self.assertEqual(status,200);rows=r['result']['items'];self.assertIsNotNone(r['result']['next_after']);status,p=self.api(admin,'gateway_caller_list',limit=25,after=r['result']['next_after']);rows+=p['result']['items'];ids={p['principal_id'] for p in rows};self.assertNotIn(foreign.principal_id,ids);self.assertIn(self.owner.principal_id,ids);self.assertEqual(next(p for p in rows if p['principal_id']==disabled)['permissions'],[])
        reader=self.login('reader');status,r=self.api(reader,'gateway_access_get');self.assertEqual(status,200);self.assertFalse(r['result']['is_admin']);self.assertEqual(r['result']['principal_id'],self.f.f.f.agent.principal_id)
        self.assertEqual(self.api(reader,'gateway_caller_list')[0],403);self.assertEqual(self.store.db.execute('SELECT count(*) FROM principals').fetchone()[0],before);self.assertEqual(list(self.store.db.execute('SELECT * FROM scope_grants')),grants);self.assertEqual(self.f.requests,[])
    def test_duplicate_endpoint_preview_checks_beyond_first_page_without_creating_fallback(self):
        for n in range(27):self.f.api.configure(self.owner,self.scope,upstream_id='existing'+str(n),values={**self.f.config,'endpoint':'https://example.invalid/mcp/'+str(n)},expected_revision=0,reason='Synthetic existing metadata',operation_id='existing-'+str(n))
        status,r=self.api(self.login(),'gateway_upstream_preview',upstream_id='fallback',values={**self.f.config,'name':'Different display name','endpoint':'https://example.invalid/mcp/26'});self.assertEqual(status,400);self.assertEqual(r['error'],'GATEWAY_UPSTREAM_EXISTS');self.assertEqual(self.store.db.execute("SELECT count(*) FROM gateway_upstream_heads WHERE upstream_id='fallback'").fetchone()[0],0);self.assertEqual(self.f.requests,[])
    def test_account_route_preview_approval_and_read_only_audit_never_call_business_tool(self):
        self.discovery();session=self.login();agent=self.f.f.f.agent.principal_id
        before=len(self.f.requests);status,r=self.api(session,'gateway_route_get',upstream_id='synthetic',tool_name='inspect');self.assertEqual(status,200);self.assertIsNone(r['result']['policy']);self.assertEqual(self.store.db.execute('SELECT count(*) FROM gateway_route_heads').fetchone()[0],0)
        args=dict(upstream_id='synthetic',tool_name='inspect',mode='write',enabled=True,principal_ids=[agent]);status,p=self.api(session,'gateway_route_preview',**args);self.assertEqual(status,200);p=p['result'];self.assertIsNone(p['previous_policy'])
        status,r=self.api(session,'gateway_route_apply',**args,expected_revision=0,plan_digest=p['plan_digest'],reason='Exact existing caller',operation_id='route-save');self.assertEqual(status,200)
        status,r=self.api(session,'gateway_route_get',upstream_id='synthetic',tool_name='inspect');self.assertEqual(r['result']['policy']['principal_ids'],[agent])
        input=dict(upstream_id='synthetic',tool_name='inspect',caller_principal_id=agent,arguments={'text':'transient fictional input'},call_operation_id='agent-purpose')
        status,p=self.api(session,'gateway_call_approval_preview',**input);self.assertEqual(status,200);p=p['result'];status,r=self.api(session,'gateway_call_approval_apply',**input,plan_digest=p['plan_digest'],valid_for=900,reason='One synthetic write',operation_id='approve-purpose');self.assertEqual(status,200);self.assertFalse(r['result']['used'])
        self.assertEqual(self.api(session,'gateway_call_list',caller_principal_id=agent)[1]['result']['items'],[]);self.assertEqual(len(self.f.requests),before);self.assertNotIn('transient fictional input','\n'.join(self.store.db.iterdump()))
        reader=self.login('reader');self.assertEqual(self.api(reader,'gateway_route_get',upstream_id='synthetic',tool_name='inspect')[0],403);self.assertEqual(self.api(reader,'gateway_call_approval_preview',**input)[0],403)

if __name__=='__main__':unittest.main()
