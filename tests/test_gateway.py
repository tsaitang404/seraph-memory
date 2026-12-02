from test_schema_fixture import without_forgetting_schema
"""Actual synthetic HTTPS MCP, complete pagination, owner ledgers and verification."""
import copy,json,sqlite3,unittest
from http.server import BaseHTTPRequestHandler
import test_plugin_network as fixtures
from seraph_platform import PlatformError,PlatformStore
from seraph_platform.plugins import PluginRegistry
from seraph_platform.gateway import Gateway,tool_name
from seraph_platform.gateway_transport import MCPUpstreamClient
from seraph_platform.plugin_worker import NativePluginWorker
from seraph_platform.queue import JobQueue

class GatewayTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.NetworkTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.store=self.f.store;self.owner=self.f.owner;self.scope=self.f.scope;self.api=Gateway(self.store);self.registry=PluginRegistry(self.store)
        self.registry.configure(self.owner,self.scope,plugin_id='gateway',enabled=True,grants=['upstreams.read','upstreams.configure','tools.verify'],config={},expected_revision=0,reason='Synthetic native gateway',operation_id='gateway-plugin')
        self.config={'name':'Synthetic MCP','endpoint':self.f.config['endpoint'],'transport':'streamable-http','auth':'bearer','credential_ref':'secret://existing/mcp','verification_tool':'echo'}
        self.deletes=[];self.delete_status=204;self.before_http=None;self.delete_hook=None;self.server_identity_version='1.0.0';self.on_call=None;self.requests=[];self.sse=False;self.repeat=False;self.duplicate=False;self.business_error=False;self.auth_status=200;self.wrong_id=False;self.changed=False
        self.catalog=[{'name':'echo','description':'Read-only synthetic echo','inputSchema':{'type':'object','properties':{'text':{'type':'string'}}},'annotations':{'readOnlyHint':True}},{'name':'inspect','inputSchema':{'type':'object','additionalProperties':False}}]
        owner=self
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*args):pass
            def do_DELETE(self):
                owner.deletes.append({'path':self.path,'auth_ok':self.headers.get('Authorization')=='Bearer '+owner.f.remote.token,'session_ok':self.headers.get('MCP-Session-Id')=='fictional-session','version':self.headers.get('MCP-Protocol-Version')})
                if owner.delete_hook:owner.delete_hook(self)
                else:self.send_response(owner.delete_status);self.send_header('Content-Length','0');self.end_headers()
            def do_POST(self):
                message=json.loads(self.rfile.read(int(self.headers['Content-Length'])));method=message['method']
                owner.requests.append({'method':method,'path':self.path,'auth_ok':self.headers.get('Authorization')=='Bearer '+owner.f.remote.token,'session_ok':self.headers.get('MCP-Session-Id')=='fictional-session','version':self.headers.get('MCP-Protocol-Version'),'accept':self.headers.get('Accept')})
                if owner.before_http and owner.before_http(self,message):return
                if owner.auth_status!=200:
                    raw=json.dumps({'error':owner.f.remote.token}).encode();self.send_response(owner.auth_status);self.send_header('Content-Length',str(len(raw)));self.end_headers();self.wfile.write(raw);return
                if method=='notifications/initialized':
                    self.send_response(202);self.send_header('Content-Length','0');self.end_headers();return
                if method=='initialize':result={'protocolVersion':'2025-11-25','capabilities':{'tools':{}},'serverInfo':{'name':'synthetic-mcp','version':owner.server_identity_version}}
                elif method=='tools/list':
                    cursor=message.get('params',{}).get('cursor');tool=copy.deepcopy(owner.catalog[1] if cursor else owner.catalog[0])
                    if owner.duplicate and cursor:tool['name']='echo'
                    if owner.changed:tool['description']='Changed catalog'
                    result={'tools':[tool]}
                    if not cursor or owner.repeat:result['nextCursor']='next-page'
                elif method=='tools/call':result=owner.on_call(message['params']) if owner.on_call else {'content':[{'type':'text','text':'synthetic verification output'}],'isError':owner.business_error}
                else:result={}
                response={'jsonrpc':'2.0','id':'wrong-id' if owner.wrong_id else message['id'],'result':result}
                if owner.sse:
                    raw=b': keepalive\r\nid: start\r\ndata:\r\n\r\n'+b'data: '+json.dumps({'jsonrpc':'2.0','method':'notifications/message'}).encode()+b'\r\n\r\n'+b'data: '+json.dumps(response).encode()+b'\r\n\r\n'
                else:raw=json.dumps(response).encode()
                self.send_response(200);self.send_header('Content-Type','text/event-stream' if owner.sse else 'application/json');self.send_header('Content-Length',str(len(raw)))
                if method=='initialize':self.send_header('MCP-Session-Id','fictional-session')
                self.end_headers();self.wfile.write(raw)
        self.f.remote.server.RequestHandlerClass=Handler
        self.api.configure(self.owner,self.scope,upstream_id='synthetic',values=self.config,expected_revision=0,reason='Existing synthetic upstream only',operation_id='gateway-upstream');self.counter=0
    def op(self):self.counter+=1;return 'gateway-op-'+str(self.counter)
    def discover(self):return self.api.discover(self.owner,self.scope,upstream_id='synthetic',expected_revision=1,reason='Explicit full tool discovery',operation_id=self.op())
    def factory(self,config,**kwargs):return MCPUpstreamClient(config,resolve_secret=lambda ref:self.f.remote.token,ca_file=self.f.cert,**kwargs)
    def process(self):return self.api.process_one(self.owner,self.scope,client_factory=self.factory)
    def current(self):return self.api.get(self.owner,self.scope,upstream_id='synthetic')
    def verify(self,discovery):return self.api.verify(self.owner,self.scope,upstream_id='synthetic',expected_revision=1,discovery_job_id=discovery,arguments={'text':'fictional verification'},reason='Operator-reviewed side-effect-free tool',operation_id=self.op())
    def test_complete_native_discovery_then_explicit_call_verified_over_tls(self):
        self.assertEqual(self.current()['state'],'configured_not_checked');request=self.discover();self.assertEqual(self.requests,[])
        self.assertEqual(self.process()['state'],'succeeded');self.assertEqual(self.current()['state'],'tools_loaded');self.assertEqual(self.current()['tools_count'],2)
        self.assertEqual([r['method'] for r in self.requests],['initialize','notifications/initialized','tools/list','tools/list'])
        self.assertTrue(all(r['auth_ok'] for r in self.requests));self.assertTrue(all(r['session_ok'] for r in self.requests[1:]));self.assertTrue(all(r['version']=='2025-11-25' for r in self.requests[1:]));self.assertTrue(all('text/event-stream' in r['accept'] for r in self.requests))
        tools=self.api.tools(self.owner,self.scope,upstream_id='synthetic',limit=1);more=self.api.tools(self.owner,self.scope,upstream_id='synthetic',after=tools['next_after']);self.assertEqual(len(more['items']),1);self.assertTrue(tools['items'][0]['name'].startswith('gw_'))
        verified=self.verify(request['job_id']);self.assertEqual(self.current()['state'],'tools_loaded');self.assertEqual(self.process()['state'],'succeeded');self.assertEqual(self.current()['state'],'call_verified')
        status=self.api.status(self.owner,self.scope,job_id=verified['job_id']);self.assertTrue(status['native_verification']);self.assertNotIn('synthetic verification output',json.dumps(status));self.assertNotIn(self.f.remote.token,'\n'.join(self.store.db.iterdump()))
    def test_post_sse_with_empty_events_and_notifications_uses_same_native_path(self):
        self.sse=True;request=self.discover();self.assertEqual(self.process()['state'],'succeeded');self.verify(request['job_id']);self.assertEqual(self.process()['state'],'succeeded');self.assertEqual(self.current()['state'],'call_verified')
    def test_repeated_cursor_or_duplicate_name_discards_entire_partial_catalog(self):
        for mode in ('repeat','duplicate'):
            setattr(self,mode,True);req=self.discover();result=self.process();self.assertEqual(result['state'],'failed');self.assertEqual(self.current()['state'],'configured_not_checked');setattr(self,mode,False)
            self.assertFalse(self.api.status(self.owner,self.scope,job_id=req['job_id'])['native_observation'])
    def test_credentials_and_protocol_errors_have_distinct_safe_codes_without_retry(self):
        self.auth_status=401;self.discover();result=self.process();self.assertEqual(result['error_code'],'GATEWAY_AUTHENTICATION');self.assertEqual(len(self.requests),1)
        self.auth_status=200;self.wrong_id=True;self.discover();result=self.process();self.assertEqual(result['error_code'],'GATEWAY_PROTOCOL');self.assertNotIn(self.f.remote.token,json.dumps(result));self.assertEqual(len(self.requests),2)
    def test_changed_catalog_and_business_error_cannot_mark_verified(self):
        req=self.discover();self.process();self.changed=True;self.verify(req['job_id']);result=self.process();self.assertEqual(result['error_code'],'GATEWAY_CATALOG_CHANGED');self.assertNotIn('tools/call',[r['method'] for r in self.requests])
        self.changed=False;self.business_error=True;self.verify(req['job_id']);result=self.process();self.assertEqual(result['error_code'],'GATEWAY_TOOL_ERROR');self.assertEqual(self.current()['state'],'tools_loaded')
    def test_forged_queue_and_changed_configuration_stop_before_network(self):
        JobQueue(self.store).enqueue(self.owner,self.scope,kind='gateway.discover/1',dedupe_key='forged-gateway',payload={'actor':self.owner.principal_id});self.assertEqual(self.process()['error_code'],'GATEWAY_REQUEST_UNTRUSTED');self.assertEqual(self.requests,[])
        self.discover();self.api.configure(self.owner,self.scope,upstream_id='synthetic',values={**self.config,'name':'Same stable upstream'},expected_revision=1,reason='New reviewed revision',operation_id=self.op());self.assertEqual(self.process()['error_code'],'GATEWAY_CONFIGURATION_CHANGED');self.assertEqual(self.requests,[])
    def test_whole_registry_reuse_and_scope_pagination_do_not_depend_on_display_name(self):
        for n in range(27):self.api.configure(self.owner,self.scope,upstream_id='extra'+str(n),values={**self.config,'endpoint':'https://example.invalid/mcp/'+str(n)},expected_revision=0,reason='Synthetic metadata',operation_id=self.op())
        first=self.api.list(self.owner,self.scope);second=self.api.list(self.owner,self.scope,after=first['next_after']);self.assertEqual(len(first['items'])+len(second['items']),28)
        with self.assertRaises(PlatformError) as error:self.api.configure(self.owner,self.scope,upstream_id='duplicate',values={**self.config,'name':'Another display name','endpoint':'https://example.invalid/mcp/26'},expected_revision=0,reason='Must reuse',operation_id=self.op())
        self.assertEqual(error.exception.code,'GATEWAY_UPSTREAM_EXISTS');self.assertEqual(self.requests,[])
        self.assertEqual(self.api.list(self.owner,self.f.f.private)['items'],[])
    def test_configuration_does_not_verify_and_jobs_need_owner_work_permission(self):
        with self.assertRaises(PlatformError):self.api.discover(self.f.f.agent,self.scope,upstream_id='synthetic',expected_revision=1,reason='No administrative authority',operation_id=self.op())
        self.assertEqual(self.current()['state'],'configured_not_checked')
        with self.assertRaises(PlatformError):self.verify('missing-native-discovery')
        self.assertEqual(len(tool_name(self.scope,'synthetic','x'*128)),128);self.assertNotEqual(tool_name(self.scope,'synthetic','x'*128),tool_name(self.scope,'synthetic','x'*127+'y'))
    def test_receipt_transaction_failure_is_not_native_success_and_reopen_preserves_state(self):
        request=self.discover();self.store.db.execute("CREATE TRIGGER fail_gateway_complete BEFORE UPDATE OF state ON jobs WHEN NEW.kind='gateway.discover/1' AND NEW.state='succeeded' BEGIN SELECT RAISE(ABORT,'synthetic'); END")
        with self.assertRaises(sqlite3.IntegrityError):self.process()
        self.assertEqual(self.current()['state'],'configured_not_checked');self.assertEqual(self.store.db.execute('SELECT count(*) FROM gateway_observations').fetchone()[0],0)
        with self.assertRaises(sqlite3.IntegrityError):self.store.db.execute('DELETE FROM gateway_requests')
        reopened=PlatformStore(self.store.path);self.addCleanup(reopened.close);self.assertEqual(Gateway(reopened).get(self.owner,self.scope,upstream_id='synthetic')['revision'],1)
        self.assertEqual(self.store.db.execute('PRAGMA foreign_key_check').fetchall(),[])
    def test_native_worker_network_requires_explicit_flag_and_keeps_catalog_out_of_logs(self):
        self.discover();disabled=NativePluginWorker(self.store,resolver=lambda ref:None);self.assertEqual(disabled.gateway(self.owner,self.scope)['state'],'network_disabled');self.assertEqual(self.requests,[])
        worker=NativePluginWorker(self.store,resolver=lambda ref:None,gateway_enabled=True,gateway_client_factory=self.factory)
        result=worker.step(self.owner,self.scope);self.assertEqual(result['gateway']['state'],'succeeded');self.assertNotIn('Read-only synthetic echo',json.dumps(result));self.assertNotIn(self.f.remote.token,json.dumps(result))

    def test_authenticated_inbound_mcp_uses_separate_upstream_credentials_and_scope_ceiling(self):
        import secrets,hashlib
        from seraph_platform.service import Credential
        service=self.f.f.service;admin_token=secrets.token_urlsafe(32)
        service.credentials=(*service.credentials,Credential(hashlib.sha256(admin_token.encode()).hexdigest(),self.owner.principal_id,frozenset({self.scope}),self.f.f.now+600))
        arguments={'scope_id':self.scope,'upstream_id':'synthetic','expected_revision':1,'reason':'Synthetic MCP discovery','operation_id':'inbound-discovery'}
        status,response=self.f.f.request({'jsonrpc':'2.0','id':'inbound','method':'tools/call','params':{'name':'gateway_discovery_request','arguments':arguments}},path='/mcp',token=admin_token,extra={'Accept':'application/json, text/event-stream','MCP-Protocol-Version':'2025-11-25'})
        self.assertEqual(status,200);self.assertFalse(response['result']['isError']);request=json.loads(response['result']['content'][0]['text']);self.assertEqual(self.requests,[])
        self.assertEqual(self.process()['state'],'succeeded');self.assertTrue(all(r['auth_ok'] for r in self.requests))
        status,_=self.f.f.request({'name':'gateway_upstream_list','arguments':{'scope_id':self.f.f.private}},token=admin_token);self.assertEqual(status,404)
        self.assertEqual(self.f.f.call('gateway_discovery_request',upstream_id='synthetic',expected_revision=1,reason='Not admin',operation_id='forbidden')[0],403)
        descriptions={t['name']:t for t in service.descriptors()};self.assertEqual(descriptions['gateway_upstream_configure']['inputSchema']['properties']['expected_revision']['minimum'],0);self.assertEqual(descriptions['gateway_verification_request']['inputSchema']['properties']['arguments']['type'],'object')
        self.assertTrue(self.api.status(self.owner,self.scope,job_id=request['job_id'])['native_observation'])
    def test_schema36_upgrade_preserves_old_plugin_grants_without_enabling_gateway(self):
        from pathlib import Path
        unconfigured_scope=self.store.create_scope(self.owner,'Unconfigured gateway fixture')
        legacy=Path(self.f.f.temp.name)/'gateway-schema36.db';db=sqlite3.connect(legacy);self.store.db.backup(db)
        for table in ('gateway_authorization_bindings','gateway_session_cleanups','gateway_call_executors','gateway_approval_reconciliations','gateway_call_reconciliations','gateway_call_results','gateway_approval_uses','gateway_call_attempts','gateway_calls','gateway_call_approvals','gateway_route_heads','gateway_route_revisions','gateway_verifications','gateway_observations','gateway_requests','gateway_upstream_heads','gateway_upstream_revisions'):db.execute('DROP TABLE '+table)
        without_forgetting_schema(db);db.execute("DELETE FROM platform_meta WHERE key='migration_43_digest'");db.execute("DELETE FROM platform_meta WHERE key='migration_42_digest'");db.execute("DELETE FROM platform_meta WHERE key='migration_41_digest'");db.execute("DELETE FROM platform_meta WHERE key='migration_40_digest'");db.execute("DELETE FROM platform_meta WHERE key='migration_39_digest'");db.execute("DELETE FROM platform_meta WHERE key='migration_38_digest'");db.execute("DELETE FROM platform_meta WHERE key='migration_37_digest'");db.execute("UPDATE platform_meta SET value='36' WHERE key='schema_version'");db.commit();db.close()
        upgraded=PlatformStore(legacy)
        try:
            existing=PluginRegistry(upgraded).get(self.owner,self.scope,plugin_id='trilium');self.assertEqual(existing['revision'],1);self.assertEqual(existing['grants'],['notes.read'])
            self.assertEqual(upgraded.db.execute('PRAGMA foreign_key_check').fetchall(),[]);self.assertEqual(upgraded.db.execute('PRAGMA integrity_check').fetchone()[0],'ok')
            unconfigured=PluginRegistry(upgraded).get(self.owner,unconfigured_scope,plugin_id='gateway');self.assertFalse(unconfigured['enabled']);self.assertEqual(unconfigured['revision'],0)
            # The original scope was explicitly enabled before backup; no upstream is invented.
            self.assertEqual(Gateway(upgraded).list(self.owner,self.scope)['items'],[])
            self.assertEqual(upgraded.db.execute("SELECT value FROM platform_meta WHERE key='schema_version'").fetchone()[0],'61')
        finally:upgraded.close()

    def test_request_and_configuration_history_survive_reopen_without_replaying_network(self):
        first=self.discover();self.auth_status=401;self.process();second=self.discover()
        page=self.api.requests(self.owner,self.scope,limit=1);next_page=self.api.requests(self.owner,self.scope,after=page['next_after'],limit=1)
        self.assertEqual({page['items'][0]['job_id'],next_page['items'][0]['job_id']},{first['job_id'],second['job_id']})
        self.assertEqual(self.api.requests(self.f.f.agent,self.scope)['items'],[])
        self.api.configure(self.owner,self.scope,upstream_id='synthetic',values={**self.config,'name':'Reviewed rename'},expected_revision=1,reason='Same stable identity',operation_id=self.op())
        history=self.api.history(self.owner,self.scope,upstream_id='synthetic',limit=1);older=self.api.history(self.owner,self.scope,upstream_id='synthetic',before_revision=history['next_before'])
        self.assertEqual(older['items'][0]['revision'],1);self.assertEqual(older['items'][0]['config']['endpoint'],history['items'][0]['config']['endpoint']);self.assertEqual(len(self.requests),1)

    def test_generic_job_completion_cannot_forge_verification_or_expose_raw_result(self):
        req=self.discover();queue=JobQueue(self.store);job=queue.claim(self.owner,self.scope,kinds=['gateway.discover/1'])
        queue.complete(self.owner,self.scope,job['id'],job['fencing_token'],result={'state':'call_verified','untrusted_output':'Must never be exposed by gateway metadata'})
        status=self.api.status(self.owner,self.scope,job_id=req['job_id']);self.assertIsNone(status['result']);self.assertFalse(status['native_observation']);self.assertFalse(status['native_verification']);self.assertEqual(self.current()['state'],'configured_not_checked');self.assertEqual(self.requests,[])

    def test_long_tool_name_does_not_alias_a_valid_short_truncation_spelling(self):
        from seraph_platform.core import digest
        long='a'*128;short=long[:95]+'_'+digest(long)[:16]
        self.assertNotEqual(tool_name(self.scope,'synthetic',long),tool_name(self.scope,'synthetic',short))
        self.catalog[0]['name']=long;self.catalog[1]['name']=short;self.discover();self.assertEqual(self.process()['state'],'succeeded')
        names=[t['name'] for t in self.api.tools(self.owner,self.scope,upstream_id='synthetic')['items']];self.assertEqual(len(set(names)),2)
        client=self.factory(self.config);client.discover();client.discover()
        initializations=[r for r in self.requests if r['method']=='initialize'];self.assertTrue(all(not r['session_ok'] and r['version'] is None for r in initializations))
