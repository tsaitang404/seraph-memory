from test_schema_fixture import without_forgetting_schema
"""Authenticated MCP aggregation -> reviewed ACL -> actual TLS upstream calls."""
import hashlib,json,secrets,threading,sqlite3,unittest
from unittest.mock import patch
import test_gateway as fixtures
from seraph_platform import PlatformError,Session
from seraph_platform.service import Credential,ToolService,local_server
from seraph_platform.gateway_routing import GatewayRouting
from seraph_platform.gateway import tool_name

class RoutingTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.GatewayTests();self.addCleanup(self.f.doCleanups);self.f.setUp()
        self.store=self.f.store;self.owner=self.f.owner;self.scope=self.f.scope;self.agent=self.f.f.f.agent;self.http=self.f.f.f
        self.f.registry.configure(self.owner,self.scope,plugin_id='gateway',enabled=True,grants=['upstreams.read','upstreams.configure','tools.verify','tools.route','tools.write'],config={},expected_revision=1,reason='Explicit synthetic routing grant',operation_id='routing-grants')
        self.discovery=self.f.discover()['job_id'];self.assertEqual(self.f.process()['state'],'succeeded');self.routing=GatewayRouting(self.store);self.counter=0
        self.admin_token=secrets.token_urlsafe(32);admin=Credential(hashlib.sha256(self.admin_token.encode()).hexdigest(),self.owner.principal_id,frozenset({self.scope}),self.http.now+600)
        self.http.stop();self.http.service=ToolService(self.store,[*self.http.service.credentials,admin],gateway_routing_enabled=True,gateway_client_factory=self.f.factory)
        self.http.server=local_server(self.http.service);self.http.thread=threading.Thread(target=self.http.server.serve_forever,kwargs={'poll_interval':.01},daemon=True);self.http.thread.start()
        self.remote_writes=0
        def call(params):
            if params['name']=='inspect':self.remote_writes+=1
            return {'content':[{'type':'text','text':'Transient private upstream response'}],'structuredContent':{'writes':self.remote_writes},'isError':self.f.business_error}
        self.f.on_call=call;self.read_name=tool_name(self.scope,'synthetic','echo');self.write_name=tool_name(self.scope,'synthetic','inspect')
    def op(self):self.counter+=1;return 'routing-op-'+str(self.counter)
    def policy(self,tool='echo',mode='read',enabled=True,principal_ids=None):
        ids=[self.agent.principal_id] if principal_ids is None else principal_ids
        plan=self.routing.preview(self.owner,self.scope,upstream_id='synthetic',tool_name=tool,mode=mode,principal_ids=ids,enabled=enabled)
        return self.routing.apply(self.owner,self.scope,upstream_id='synthetic',tool_name=tool,mode=mode,principal_ids=ids,enabled=enabled,expected_revision=plan['expected_revision'],plan_digest=plan['plan_digest'],reason='Reviewed synthetic policy',operation_id=self.op())
    def rpc(self,name,args=None,*,token=None,method='tools/call'):
        message={'jsonrpc':'2.0','id':self.op(),'method':method,'params':({'name':name,'arguments':args or {}} if method=='tools/call' else args or {})}
        status,result=self.http.request(message,path='/mcp',token=token,extra={'Accept':'application/json, text/event-stream','MCP-Protocol-Version':'2025-11-25'});self.assertEqual(status,200);return result
    def routed(self,name=None,args=None,operation='call-1',approval=None):
        return self.rpc(name or self.read_name,{'scope_id':self.scope,'arguments':args or {},'operation_id':operation,**({'approval_id':approval} if approval is not None else {})})
    def catalog(self,token=None):
        tools=[];cursor=None
        for _ in range(30):
            response=self.rpc('',{'cursor':cursor} if cursor else {},token=token,method='tools/list')['result'];tools.extend(response['tools']);cursor=response.get('nextCursor')
            if not cursor:return tools
        raise AssertionError('Missing finite catalog termination')
    def approve(self,args,operation):
        plan=self.routing.approval_preview(self.owner,self.scope,upstream_id='synthetic',tool_name='inspect',caller_principal_id=self.agent.principal_id,arguments=args,call_operation_id=operation)
        return self.routing.approval_apply(self.owner,self.scope,upstream_id='synthetic',tool_name='inspect',caller_principal_id=self.agent.principal_id,arguments=args,call_operation_id=operation,plan_digest=plan['plan_digest'],valid_for=300,reason='Approve one exact fictional mutation',operation_id=self.op())['id']
    def assert_error(self,response,code):
        self.assertTrue(response['result']['isError']);self.assertEqual(response['result']['content'][0]['text'],code)
    def test_operational_snapshot_distinguishes_gateway_receipts_and_retries(self):
        self.policy()
        self.assertFalse(self.routed(operation='stats-success')['result']['isError'])
        self.assertFalse(self.routed(operation='stats-success')['result']['isError'])
        self.f.business_error = True
        self.assertTrue(self.routed(operation='stats-known-error')['result']['isError'])
        self.f.business_error = False
        self.http.now += 1
        interval_end = self.http.now
        original_call = self.f.on_call
        assert callable(original_call)

        def lose_reply(params):
            result = original_call(params)
            self.f.wrong_id = True
            return result

        with patch.object(self.f, 'on_call', lose_reply):
            self.assert_error(self.routed(operation='stats-unknown'), 'GATEWAY_PROTOCOL')
        self.f.wrong_id = False
        from seraph_platform.observability import snapshot
        result = snapshot(self.store, self.agent, self.scope)['operations']
        self.assertIsNone(result['native_mcp'])
        gateway = result['gateway_mcp']
        self.assertEqual((gateway['requests'], gateway['issued'], gateway['successes'], gateway['tool_errors'],
                          gateway['unknown']), (3, 3, 1, 1, 1))
        earlier = snapshot(self.store, self.agent, self.scope, end=interval_end)['operations']['gateway_mcp']
        self.assertEqual((earlier['requests'], earlier['unknown']), (2, 0))
        self.assertEqual(gateway['latency']['samples'], 2)
        self.assertEqual(gateway['error_rate'], {'numerator':1,'denominator':2,'value':0.5})
        self.assertNotIn('Transient private upstream response', json.dumps(gateway))
        self.assertNotIn('stats-success', json.dumps(gateway))

    def test_default_deny_aggregate_catalog_and_native_read_result_with_no_knowledge_write_grant(self):
        self.assertNotIn(self.read_name,[t['name'] for t in self.catalog()]);before=len(self.f.requests);self.assert_error(self.routed(),'GATEWAY_ROUTE_UNAVAILABLE');self.assertEqual(len(self.f.requests),before)
        self.policy();self.store.set_grants(self.owner,self.agent.principal_id,self.scope,['read'])
        tools=self.catalog();self.assertIn('memory_search',[t['name'] for t in tools]);descriptor=next(t for t in tools if t['name']==self.read_name);self.assertIn('arguments',descriptor['inputSchema']['required'])
        result=self.routed(args={'text':'Private call arguments not for persistence'})['result'];self.assertFalse(result['isError']);self.assertEqual(result['content'][0]['text'],'Transient private upstream response');self.assertEqual(result['structuredContent'],{'writes':0})
        dump='\n'.join(self.store.db.iterdump());self.assertNotIn('Private call arguments not for persistence',dump);self.assertNotIn('Transient private upstream response',dump)
    def test_scope_credential_ceiling_acl_and_envelope_cannot_be_spoofed(self):
        self.policy();before=len(self.f.requests)
        self.assertNotIn(self.read_name,[t['name'] for t in self.catalog(token=self.admin_token)])
        result=self.rpc(self.read_name,{'scope_id':self.http.private,'arguments':{},'operation_id':'private'});self.assert_error(result,'NOT_FOUND')
        result=self.rpc(self.read_name,{'scope_id':self.scope,'arguments':{},'operation_id':'spoof','principal_id':self.owner.principal_id});self.assert_error(result,'GATEWAY_ARGUMENTS')
        self.assertEqual(len(self.f.requests),before)
    def test_exact_write_approval_is_required_consumed_once_and_never_replayed(self):
        self.policy('inspect','write');args={'value':'Synthetic exact mutation'}
        self.assert_error(self.routed(self.write_name,args,'mutation'),'GATEWAY_APPROVAL_REQUIRED');self.assertEqual(self.remote_writes,0)
        approval=self.approve(args,'mutation');result=self.routed(self.write_name,args,'mutation',approval);self.assertFalse(result['result']['isError']);self.assertEqual(self.remote_writes,1)
        again=self.routed(self.write_name,args,'mutation',approval);self.assertEqual(result['result'],again['result']);self.assertEqual(self.remote_writes,1)
        self.assert_error(self.routed(self.write_name,args,'another-operation',approval),'GATEWAY_APPROVAL_REQUIRED')
        self.assertTrue(self.routing.approval_get(self.agent,self.scope,approval_id=approval)['used'])
    def test_approval_argument_expiry_and_policy_changes_stop_before_business_call(self):
        self.policy('inspect','write');approval=self.approve({'value':'original'},'bound')
        self.assert_error(self.routed(self.write_name,{'value':'changed'},'bound',approval),'GATEWAY_APPROVAL_REQUIRED')
        self.http.now+=301;self.assert_error(self.routed(self.write_name,{'value':'original'},'bound',approval),'GATEWAY_APPROVAL_REQUIRED');self.assertEqual(self.remote_writes,0)
    def test_revocation_and_stale_catalog_remove_routes_and_deny_cached_response(self):
        self.policy();self.routed();self.policy(enabled=False)
        self.assertNotIn(self.read_name,[t['name'] for t in self.catalog()]);self.assert_error(self.routed(),'GATEWAY_ROUTE_UNAVAILABLE')
        self.policy();self.f.changed=True;before=self.remote_writes;self.assert_error(self.routed(operation='new-live-check'),'GATEWAY_CATALOG_CHANGED');self.assertEqual(self.remote_writes,before)
    def test_result_cache_loss_or_process_restart_never_reissues_a_confirmed_call(self):
        self.policy();self.routed();before=len(self.f.requests)
        self.http.service.gateway_router._cache.clear();self.assert_error(self.routed(),'GATEWAY_RESULT_UNAVAILABLE');self.assertEqual(len(self.f.requests),before)
        receipt=self.routing.calls(self.agent,self.scope)['items'][0];self.assertTrue(receipt['may_have_been_sent']);self.assertEqual(receipt['result']['outcome'],'success');self.assertFalse(receipt['response_body_stored'])
    def test_lost_reply_is_unknown_and_same_operation_is_never_replayed(self):
        self.policy('inspect','write');args={'value':'Synthetic once'};approval=self.approve(args,'unknown')
        original=self.f.on_call
        def lost(params):
            result=original(params)
            if params['name']=='inspect':self.f.wrong_id=True
            return result
        self.f.on_call=lost
        result=self.routed(self.write_name,args,'unknown',approval);self.assert_error(result,'GATEWAY_PROTOCOL');self.assertEqual(self.remote_writes,1)
        self.f.wrong_id=False;self.assert_error(self.routed(self.write_name,args,'unknown',approval),'GATEWAY_CALL_UNCERTAIN');self.assertEqual(self.remote_writes,1)
        self.assertEqual(self.routing.calls(self.agent,self.scope)['items'][0]['result']['outcome'],'unknown')
    def test_database_failure_after_wire_keeps_attempt_without_false_confirmation(self):
        self.policy('inspect','write');approval=self.approve({},'db-failure')
        self.store.db.execute("CREATE TRIGGER fail_gateway_call_result BEFORE INSERT ON gateway_call_results WHEN NEW.outcome='success' BEGIN SELECT RAISE(ABORT,'synthetic'); END")
        result=self.routed(self.write_name,{},'db-failure',approval);self.assertEqual(result['error']['code'],-32603);self.assertEqual(self.remote_writes,1)
        receipt=self.routing.calls(self.agent,self.scope)['items'][0];self.assertTrue(receipt['may_have_been_sent']);self.assertIsNone(receipt['result'])
        self.assert_error(self.routed(self.write_name,{},'db-failure',approval),'GATEWAY_CALL_UNCERTAIN');self.assertEqual(self.remote_writes,1)
    def test_catalog_cursor_binds_authority_and_live_policy_snapshot(self):
        self.policy();first=self.rpc('',{},method='tools/list')['result'];cursor=first['nextCursor'];self.policy(enabled=False)
        response=self.rpc('',{'cursor':cursor},method='tools/list');self.assertEqual(response['error']['message'],'GATEWAY_CATALOG_CHANGED')
        self.assertNotIn(self.read_name,[t['name'] for t in self.catalog()])
    def test_nonadmin_cannot_apply_policies_or_issue_write_approvals(self):
        self.policy('inspect','write')
        with self.assertRaises(PlatformError):self.routing.approval_preview(self.agent,self.scope,upstream_id='synthetic',tool_name='inspect',caller_principal_id=self.agent.principal_id,arguments={},call_operation_id='not-admin')
        with self.assertRaises(PlatformError):self.routing.preview(self.agent,self.scope,upstream_id='synthetic',tool_name='echo',mode='read',principal_ids=[self.agent.principal_id],enabled=True)

    def test_slow_upstream_does_not_block_core_and_concurrent_duplicate_never_sends_again(self):
        from concurrent.futures import ThreadPoolExecutor
        entered=threading.Event();release=threading.Event();original=self.f.on_call
        self.policy()
        def paused(params):entered.set();release.wait(5);return original(params)
        self.f.on_call=paused
        with ThreadPoolExecutor(max_workers=1) as pool:
            first=pool.submit(self.routed)
            try:
                self.assertTrue(entered.wait(3))
                memory=self.rpc('memory_search',{'scope_id':self.scope,'query':'Synthetic'});self.assertFalse(memory['result']['isError'])
                self.assert_error(self.routed(),'GATEWAY_CALL_UNCERTAIN')
            finally:release.set()
            self.assertFalse(first.result(timeout=5)['result']['isError'])
        self.assertEqual(sum(r['method']=='tools/call' for r in self.f.requests),1)
    def test_policy_withdrawn_during_actual_write_withholds_result_and_marks_unknown(self):
        self.policy('inspect','write');approval=self.approve({},'withdrawn-flight');original=self.f.on_call
        def withdrawn(params):
            result=original(params);self.policy('inspect','write',enabled=False);return result
        self.f.on_call=withdrawn
        self.assert_error(self.routed(self.write_name,{},'withdrawn-flight',approval),'GATEWAY_ROUTE_UNAVAILABLE');self.assertEqual(self.remote_writes,1)
        receipt=self.routing.calls(self.agent,self.scope)['items'][0];self.assertEqual(receipt['result']['outcome'],'unknown')
    def test_cancel_unissued_call_prevents_a_paused_sender_before_business_request(self):
        self.policy();original=self.f.factory
        def factory(config,**kwargs):
            client=original(config,**kwargs);discover=client.discover
            def cancel_after_discovery():
                found=discover();call=self.routing.calls(self.agent,self.scope)['items'][0]
                self.routing.cancel_unissued(self.agent,self.scope,call_id=call['id'],reason='Cancel before any business send',operation_id='cancel-unissued');return found
            client.discover=cancel_after_discovery;return client
        self.http.service.gateway_router._factory=factory
        self.assert_error(self.routed(),'GATEWAY_CALL_CANCELLED');self.assertEqual(sum(r['method']=='tools/call' for r in self.f.requests),0)
        receipt=self.routing.calls(self.agent,self.scope)['items'][0];self.assertFalse(receipt['may_have_been_sent']);self.assertEqual(receipt['result']['outcome'],'cancelled')
    def test_acl_revocation_and_expired_delivery_cache_cannot_return_previous_private_result(self):
        self.policy();self.routed();before=len(self.f.requests);self.http.now+=301
        self.assert_error(self.routed(),'GATEWAY_RESULT_UNAVAILABLE');self.assertEqual(len(self.f.requests),before)
        self.store.set_grants(self.owner,self.agent.principal_id,self.scope,[]);self.assert_error(self.routed(),'NOT_FOUND');self.assertEqual(len(self.f.requests),before)
    def test_native_call_and_approval_receipts_are_immutable_with_valid_foreign_keys(self):
        self.policy('inspect','write');approval=self.approve({},'immutable');self.routed(self.write_name,{},'immutable',approval)
        for table in ('gateway_route_revisions','gateway_call_approvals','gateway_calls','gateway_call_attempts','gateway_approval_uses','gateway_call_results'):
            with self.subTest(table=table),self.assertRaises(sqlite3.IntegrityError):self.store.db.execute('DELETE FROM '+table)
        self.assertEqual(self.store.db.execute('PRAGMA foreign_key_check').fetchall(),[]);self.assertEqual(self.store.db.execute('PRAGMA integrity_check').fetchone()[0],'ok')

    def test_server_identity_change_with_same_tool_schema_requires_fresh_review(self):
        self.policy();self.f.server_identity_version='2.0.0'
        self.assert_error(self.routed(),'GATEWAY_CATALOG_CHANGED');self.assertEqual(sum(r['method']=='tools/call' for r in self.f.requests),0)
    def test_existing_gateway_upgrade_preserves_old_grants_without_routing(self):
        import copy
        from unittest.mock import patch
        from seraph_platform.plugins import MANIFESTS
        scope=self.store.create_scope(self.owner,'Old gateway fixture');old={**copy.deepcopy(MANIFESTS['gateway']),'version':'1.0.0','capabilities':['upstreams.read','upstreams.configure','tools.verify']}
        with patch.dict(MANIFESTS,{'gateway':old}):self.f.registry.configure(self.owner,scope,plugin_id='gateway',enabled=True,grants=old['capabilities'],config={},expected_revision=0,reason='Existing gateway discovery approval',operation_id='old-gateway')
        inspected=self.f.registry.inspect(self.owner,scope,plugin_id='gateway');self.assertTrue(inspected['review_required']);self.assertFalse(inspected['enabled'])
        plan=self.f.registry.review_preview(self.owner,scope,plugin_id='gateway',enabled=True,grants=old['capabilities'],config={})
        self.f.registry.review_apply(self.owner,scope,plugin_id='gateway',enabled=True,grants=old['capabilities'],config={},expected_revision=1,plan_digest=plan['plan_digest'],reason='Preserve discovery only',operation_id='gateway-preserve')
        with self.assertRaises(PlatformError):self.f.registry.require(self.owner,scope,'gateway','tools.route')
        with self.assertRaises(PlatformError):self.f.registry.require(self.owner,scope,'gateway','tools.write')
    def test_schema37_upgrade_preserves_native_discovery_and_creates_no_routes(self):
        from pathlib import Path
        from seraph_platform import PlatformStore
        from seraph_platform.gateway import Gateway
        path=Path(self.http.temp.name)/'routing-schema37.db';db=sqlite3.connect(path);self.store.db.backup(db)
        for table in ('gateway_authorization_bindings','gateway_session_cleanups','gateway_call_executors','gateway_approval_reconciliations','gateway_call_reconciliations','gateway_call_results','gateway_approval_uses','gateway_call_attempts','gateway_calls','gateway_call_approvals','gateway_route_heads','gateway_route_revisions'):db.execute('DROP TABLE '+table)
        without_forgetting_schema(db);db.execute("DELETE FROM platform_meta WHERE key='migration_43_digest'");db.execute("DELETE FROM platform_meta WHERE key='migration_42_digest'");db.execute("DELETE FROM platform_meta WHERE key='migration_41_digest'");db.execute("DELETE FROM platform_meta WHERE key='migration_40_digest'");db.execute("DELETE FROM platform_meta WHERE key='migration_39_digest'");db.execute("DELETE FROM platform_meta WHERE key='migration_38_digest'");db.execute("UPDATE platform_meta SET value='37' WHERE key='schema_version'");db.commit();db.close()
        reopened=PlatformStore(path)
        try:
            value=Gateway(reopened).get(self.owner,self.scope,upstream_id='synthetic');self.assertEqual(value['discovery_job_id'],self.discovery)
            self.assertEqual(GatewayRouting(reopened).routes(self.owner,self.scope)['items'],[]);self.assertEqual(reopened.db.execute('PRAGMA foreign_key_check').fetchall(),[])
        finally:reopened.close()
    def test_oversize_delivery_records_known_execution_and_does_not_resend(self):
        self.policy()
        self.f.on_call=lambda params:{'content':[{'type':'text','text':'z'*800000}],'isError':False}
        result=self.routed();self.assertTrue(result['result']['isError']);self.assertTrue(result['result']['content'][0]['text'].startswith('GATEWAY_RESULT_SIZE:'))
        before=len(self.f.requests);self.assertEqual(self.routed()['result'],result['result']);self.assertEqual(len(self.f.requests),before)
        receipt=self.routing.calls(self.agent,self.scope)['items'][0];self.assertEqual(receipt['result']['outcome'],'success');self.assertEqual(receipt['result']['error_code'],'GATEWAY_RESULT_SIZE')

    def test_actual_mcp_admin_policy_and_approval_interfaces_authorize_one_mutation(self):
        def admin(name,args):
            response=self.rpc(name,{'scope_id':self.scope,**args},token=self.admin_token);self.assertFalse(response['result']['isError']);return json.loads(response['result']['content'][0]['text'])
        policy_args={'upstream_id':'synthetic','tool_name':'inspect','mode':'write','principal_ids':[self.agent.principal_id],'enabled':True}
        plan=admin('gateway_route_preview',policy_args)
        admin('gateway_route_apply',{**policy_args,'expected_revision':0,'plan_digest':plan['plan_digest'],'reason':'Explicit test write policy','operation_id':'api-policy'})
        args={'value':'Private business argument via API'};approval_args={'upstream_id':'synthetic','tool_name':'inspect','caller_principal_id':self.agent.principal_id,'arguments':args,'call_operation_id':'api-write'}
        review=admin('gateway_call_approval_preview',approval_args)
        approved=admin('gateway_call_approval_apply',{**approval_args,'plan_digest':review['plan_digest'],'valid_for':300,'reason':'Approve exact test action','operation_id':'api-approval'})
        self.assertFalse(self.routed(self.write_name,args,'api-write',approved['id'])['result']['isError']);self.assertEqual(self.remote_writes,1)
        self.assertNotIn('Private business argument via API','\n'.join(self.store.db.iterdump()))
        receipt=json.loads(self.rpc('gateway_call_lookup',{'scope_id':self.scope,'call_operation_id':'api-write'})['result']['content'][0]['text']);self.assertEqual(receipt['result']['outcome'],'success')
        audit=admin('gateway_call_list',{'caller_principal_id':self.agent.principal_id});self.assertEqual(audit['items'][0]['id'],receipt['id'])
    def test_saturated_upstream_budget_does_not_admit_another_intent_or_block_core(self):
        self.policy();slots=self.http.service.gateway_router._slots
        for _ in range(4):self.assertTrue(slots.acquire(blocking=False))
        try:
            before=self.store.db.execute('SELECT count(*) FROM gateway_calls').fetchone()[0];self.assert_error(self.routed(),'GATEWAY_BUSY')
            self.assertEqual(self.store.db.execute('SELECT count(*) FROM gateway_calls').fetchone()[0],before)
            self.assertFalse(self.rpc('memory_search',{'scope_id':self.scope,'query':'Synthetic'})['result']['isError'])
        finally:
            for _ in range(4):slots.release()

    def test_new_operation_id_and_new_approval_cannot_bypass_identical_unknown_write(self):
        self.policy('inspect','write');args={'value':'Same unresolved business operation'};approval=self.approve(args,'first-unknown');original=self.f.on_call
        def lost(params):result=original(params);self.f.wrong_id=True;return result
        self.f.on_call=lost;self.assert_error(self.routed(self.write_name,args,'first-unknown',approval),'GATEWAY_PROTOCOL');self.f.wrong_id=False
        plan=self.routing.approval_preview(self.owner,self.scope,upstream_id='synthetic',tool_name='inspect',caller_principal_id=self.agent.principal_id,arguments=args,call_operation_id='replacement-operation')
        self.assertEqual(len(plan['prior_uncertain_call_ids']),1)
        with self.assertRaises(PlatformError) as error:self.approve(args,'replacement-operation')
        self.assertEqual(error.exception.code,'GATEWAY_PRIOR_CALL_UNCERTAIN');self.assertEqual(self.remote_writes,1)

    def test_new_read_operation_remains_possible_after_a_lost_read_only_response(self):
        self.policy();original=self.f.on_call
        def lost(params):result=original(params);self.f.wrong_id=True;return result
        self.f.on_call=lost;self.assert_error(self.routed(),'GATEWAY_PROTOCOL');self.f.wrong_id=False;self.f.on_call=original
        self.assertFalse(self.routed(operation='explicit-new-read')['result']['isError']);self.assertEqual(self.remote_writes,0)

    def test_aggregation_paginates_large_tool_metadata_by_bytes_and_count(self):
        self.f.catalog[0]['inputSchema']['description']='a'*400000;self.f.catalog[1]['inputSchema']['description']='b'*400000
        self.f.discover();self.assertEqual(self.f.process()['state'],'succeeded');self.policy();self.policy('inspect','read')
        names={t['name'] for t in self.catalog()};self.assertIn(self.read_name,names);self.assertIn(self.write_name,names)
