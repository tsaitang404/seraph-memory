from test_schema_fixture import without_forgetting_schema
"""Complete existing-reference activation, immutable Core revision and native grant pin."""
import sqlite3,time,unittest
import test_upstream_web as fixtures
from seraph_platform.core import PlatformError,Session
from seraph_platform.gateway import Gateway
from seraph_platform.plugins import PluginRegistry
from seraph_platform.gateway_transport import MCPUpstreamClient
from seraph_platform.upstream_activation import GatewayActivation,ActivatedResolver,authorization_binding

class ActivationTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.UpstreamWebTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.v=self.f.f.vault;self.store=self.f.store;self.owner=self.f.owner;self.scope=self.f.scope;self.client=self.f.f.f.client
        self.api=GatewayActivation(self.v,self.client);self.gateway=Gateway(self.store)
        self.host=ActivatedResolver(self.v,{(self.scope,'existing'):(self.client,('read',))},static_fallback=lambda ref:self.fail('No fallback for an activated reference'))
    def error(self,code,fn):
        with self.assertRaises(PlatformError) as caught:fn()
        self.assertEqual(caught.exception.code,code)
    def activate(self,operation='activate',plan=None):
        plan=plan or self.api.preview(self.owner,self.scope,'existing')
        return self.api.apply(self.owner,self.scope,'existing',plan_digest=plan['plan_digest'],reason='Reviewed fictional grant',operation_id=operation)
    def binding(self):
        with self.store.transaction():return authorization_binding(self.store,self.scope,'existing')
    def factory(self,config,**kwargs):return MCPUpstreamClient(config,resolve_secret=self.host,ca_file=self.f.f.f.cert,timeout=5,**kwargs)
    def discover(self):
        row=self.gateway.get(self.owner,self.scope,upstream_id='existing')
        self.gateway.discover(self.owner,self.scope,upstream_id='existing',expected_revision=row['revision'],reason='Synthetic discover',operation_id='discover-'+str(row['revision']))
        result=self.gateway.process_one(self.owner,self.scope,client_factory=self.factory)
        self.assertEqual(result['state'],'succeeded');return self.gateway.get(self.owner,self.scope,upstream_id='existing')
    def test_activation_reuses_connection_invalidates_discovery_and_is_idempotent(self):
        old=self.gateway.get(self.owner,self.scope,upstream_id='existing');plan=self.api.preview(self.owner,self.scope,'existing')
        self.assertFalse(plan['network_request_made']);self.assertEqual(old['revision'],1)
        result=self.activate(plan=plan);self.assertEqual(result['affected'][0]['upstream_revision'],2)
        self.assertEqual(self.activate(plan=plan),result)
        current=self.gateway.get(self.owner,self.scope,upstream_id='existing');self.assertEqual(current['config'],old['config']);self.assertIsNone(current['discovery_job_id'])
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM gateway_upstream_heads').fetchone()[0],1)
        self.error('GATEWAY_OAUTH_ALREADY_ACTIVE',lambda:self.activate('another'))
        with self.assertRaises(sqlite3.IntegrityError):self.store.db.execute('UPDATE gateway_authorization_bindings SET grant_id=grant_id')
    def test_native_discovery_uses_active_binding_and_static_host_is_refused(self):
        self.activate();row=self.discover();self.assertEqual(row['state'],'tools_loaded')
        with self.assertRaises(PlatformError) as caught:MCPUpstreamClient(row['config'],resolve_secret=lambda ref:'a'*32,authorization_binding=self.binding())
        self.assertEqual(caught.exception.code,'GATEWAY_OAUTH_HOST_REQUIRED')
    def test_refresh_preserves_binding_but_new_grant_blocks_old_activation(self):
        self.activate();binding=self.binding();bound=self.host.bind_for_gateway(binding);self.f.f.f.now+=121
        value=bound.resolve_for_gateway(self.f.f.reference,self.client.resource,deadline=time.monotonic()+5,allow_refresh=True,before_send=lambda:None)
        self.assertEqual(value,'b'*32);self.assertEqual(self.binding(),binding)
        tokens,_=self.f.f.f.authorize();status=self.v.status(self.owner,self.f.f.reference)
        self.v.install(self.owner,self.f.f.reference,self.client,tokens,expected_revision=status['revision'])
        self.error('GATEWAY_OAUTH_GRANT_CHANGED',lambda:bound.resolve_for_gateway(self.f.f.reference,self.client.resource,deadline=time.monotonic()+5,allow_refresh=True,before_send=lambda:None))
        self.activate('new-grant');self.assertEqual(self.binding()['upstream_revision'],3)
    def test_configuration_edit_never_falls_back_to_static(self):
        self.activate();old=self.gateway.get(self.owner,self.scope,upstream_id='existing')
        self.gateway.configure(self.owner,self.scope,upstream_id='existing',values={**old['config'],'name':'Changed fixture'},expected_revision=2,reason='Changed fixture',operation_id='change')
        self.error('GATEWAY_OAUTH_ACTIVATION_REQUIRED',self.binding)
        self.error('GATEWAY_OAUTH_HOST_REQUIRED',lambda:self.host.resolve_for_gateway(self.f.f.reference,self.client.resource))
    def test_shared_references_are_atomic_and_account_scope_ceiling_is_enforced(self):
        other=self.store.create_scope(self.owner,'Other fixture')
        PluginRegistry(self.store).configure(self.owner,other,plugin_id='gateway',enabled=True,grants=['upstreams.read','upstreams.configure'],config={},expected_revision=0,reason='Fixture',operation_id='other-plugin')
        self.gateway.configure(self.owner,other,upstream_id='shared',values=self.f.config,expected_revision=0,reason='Existing shared fixture',operation_id='other-upstream')
        self.error('FORBIDDEN',lambda:self.api.preview(self.owner,self.scope,'existing',allowed_scopes=[self.scope]))
        result=self.activate();self.assertEqual(len(result['affected']),2)
        self.assertEqual(self.gateway.get(self.owner,other,upstream_id='shared')['revision'],2)
    def test_stale_plan_and_busy_jobs_do_not_change_any_heads(self):
        plan=self.api.preview(self.owner,self.scope,'existing')
        self.gateway.discover(self.owner,self.scope,upstream_id='existing',expected_revision=1,reason='Queued fixture',operation_id='queued')
        self.error('REVISION_CONFLICT',lambda:self.activate(plan=plan))
        self.error('GATEWAY_OAUTH_ACTIVATION_BUSY',self.activate)
        self.assertEqual(self.gateway.get(self.owner,self.scope,upstream_id='existing')['revision'],1)
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM gateway_authorization_bindings').fetchone()[0],0)
    def test_ordinary_identity_cannot_activate(self):
        other=Session(self.store.provision_principal(self.owner,'Other'))
        self.error('FORBIDDEN',lambda:self.api.preview(other,self.scope,'existing'))
    def routing_service(self):
        import hashlib
        from seraph_platform.service import ToolService,Credential
        plugin=PluginRegistry(self.store).get(self.owner,self.scope,plugin_id='gateway')
        PluginRegistry(self.store).configure(self.owner,self.scope,plugin_id='gateway',enabled=True,grants=['upstreams.read','upstreams.configure','tools.route','tools.write'],config={},expected_revision=plugin['revision'],reason='Reviewed fixture routing',operation_id='routing-plugin')
        credential=Credential(hashlib.sha256(b'fictional-agent-credential').hexdigest(),self.owner.principal_id,frozenset([self.scope]),self.f.f.f.now+1000)
        service=ToolService(self.store,[credential],gateway_routing_enabled=True)
        service.configure_upstream_host(self.v,{(self.scope,'existing'):(self.client,('read',))})
        return service,credential
    def policy(self,mode='read'):
        from seraph_platform.gateway_routing import GatewayRouting
        routing=GatewayRouting(self.store);plan=routing.preview(self.owner,self.scope,upstream_id='existing',tool_name='read',mode=mode,principal_ids=[self.owner.principal_id],enabled=True)
        routing.apply(self.owner,self.scope,upstream_id='existing',tool_name='read',mode=mode,principal_ids=[self.owner.principal_id],enabled=True,expected_revision=plan['expected_revision'],plan_digest=plan['plan_digest'],reason='Reviewed fixture tool',operation_id='policy-'+str(plan['expected_revision']))
        return routing
    def test_agent_activation_tools_and_native_routed_read_require_fresh_policy(self):
        import os
        from unittest.mock import patch
        from seraph_platform.gateway import tool_name
        service,credential=self.routing_service()
        plan=service.call(credential,'gateway_oauth_activation_preview',{'scope_id':self.scope,'upstream_id':'existing'})
        service.call(credential,'gateway_oauth_activation_apply',{'scope_id':self.scope,'upstream_id':'existing','plan_digest':plan['plan_digest'],'reason':'Reviewed synthetic identity','operation_id':'agent-activation'})
        name=tool_name(self.scope,'existing','read');envelope={'scope_id':self.scope,'arguments':{},'operation_id':'routed-read'}
        self.error('GATEWAY_ROUTE_UNAVAILABLE',lambda:service.gateway_router.call(credential,name,envelope))
        self.discover();self.policy()
        with patch.dict(os.environ,{'SSL_CERT_FILE':str(self.f.f.f.cert)}):result=service.gateway_router.call(credential,name,envelope)
        self.assertEqual(result['content'][0]['text'],'Fictional result')
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM gateway_authorization_bindings').fetchone()[0],1)
    def test_old_write_approval_does_not_survive_activation_but_refresh_keeps_new_approval(self):
        import os
        from unittest.mock import patch
        from seraph_platform.gateway import tool_name
        service,credential=self.routing_service()
        # Establish an actual native static discovery and exact prior write approval.
        self.gateway.discover(self.owner,self.scope,upstream_id='existing',expected_revision=1,reason='Original fixture discovery',operation_id='original-discovery')
        static_factory=lambda config,**kwargs:MCPUpstreamClient(config,resolve_secret=lambda ref:self.f.f.tokens.access_token,ca_file=self.f.f.f.cert,timeout=5,**kwargs)
        self.assertEqual(self.gateway.process_one(self.owner,self.scope,client_factory=static_factory)['state'],'succeeded')
        routing=self.policy('write')
        def approve(operation):
            plan=routing.approval_preview(self.owner,self.scope,upstream_id='existing',tool_name='read',caller_principal_id=self.owner.principal_id,arguments={},call_operation_id=operation)
            return routing.approval_apply(self.owner,self.scope,upstream_id='existing',tool_name='read',caller_principal_id=self.owner.principal_id,arguments={},call_operation_id=operation,plan_digest=plan['plan_digest'],valid_for=300,reason='One synthetic purpose',operation_id='approval-'+operation)['id']
        old=approve('old-purpose');self.activate()
        self.error('GATEWAY_ROUTE_STALE',lambda:routing.resolve(self.owner,self.scope,'existing','read'))
        self.discover();self.policy('write');name=tool_name(self.scope,'existing','read');before=len(self.f.f.f.requests)
        self.error('GATEWAY_APPROVAL_REQUIRED',lambda:service.gateway_router.call(credential,name,{'scope_id':self.scope,'arguments':{},'operation_id':'old-purpose','approval_id':old}))
        self.assertEqual(len(self.f.f.f.requests),before)
        fresh=approve('fresh-purpose');binding=self.binding();self.f.f.f.now+=121
        with patch.dict(os.environ,{'SSL_CERT_FILE':str(self.f.f.f.cert)}):result=service.gateway_router.call(credential,name,{'scope_id':self.scope,'arguments':{},'operation_id':'fresh-purpose','approval_id':fresh})
        self.assertEqual(result['content'][0]['text'],'Fictional result');self.assertEqual(self.binding(),binding);self.assertEqual(self.f.f.f.refresh_count,1)
    def test_core_failure_rolls_back_every_shared_head_and_binding(self):
        other=self.add_shared()
        self.store.db.execute("CREATE TRIGGER synthetic_activation_failure BEFORE INSERT ON gateway_authorization_bindings WHEN (SELECT count(*) FROM gateway_authorization_bindings)>0 BEGIN SELECT RAISE(ABORT,'Synthetic Core commit failure'); END")
        old=self.gateway.get(self.owner,self.scope,upstream_id='existing')
        with self.assertRaises(sqlite3.IntegrityError):self.activate()
        self.assertEqual(self.gateway.get(self.owner,self.scope,upstream_id='existing'),old)
        self.assertEqual(self.gateway.get(self.owner,other,upstream_id='shared')['revision'],1)
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM gateway_authorization_bindings').fetchone()[0],0)
    def test_scoped_agent_cannot_activate_references_outside_credential_ceiling(self):
        import hashlib
        from seraph_platform.service import ToolService,Credential
        other=self.store.create_scope(self.owner,'Other credential space')
        PluginRegistry(self.store).configure(self.owner,other,plugin_id='gateway',enabled=True,grants=['upstreams.read','upstreams.configure'],config={},expected_revision=0,reason='Fixture',operation_id='other-agent-plugin')
        self.gateway.configure(self.owner,other,upstream_id='shared',values=self.f.config,expected_revision=0,reason='Shared fixture',operation_id='other-agent-upstream')
        credential=Credential(hashlib.sha256(b'fictional-limited-agent').hexdigest(),self.owner.principal_id,frozenset([self.scope]),self.f.f.f.now+1000)
        service=ToolService(self.store,[credential]);service.configure_upstream_host(self.v,{(self.scope,'existing'):(self.client,('read',))})
        with self.assertRaises(PlatformError):service.call(credential,'gateway_oauth_activation_preview',{'scope_id':self.scope,'upstream_id':'existing'})
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM gateway_authorization_bindings').fetchone()[0],0)
    def add_shared(self):
        other=self.store.create_scope(self.owner,'Additional shared fixture')
        PluginRegistry(self.store).configure(self.owner,other,plugin_id='gateway',enabled=True,grants=['upstreams.read','upstreams.configure'],config={},expected_revision=0,reason='Fixture',operation_id='additional-plugin')
        self.gateway.configure(self.owner,other,upstream_id='shared',values=self.f.config,expected_revision=0,reason='Shared fixture',operation_id='additional-upstream')
        return other
    def test_idempotent_receipt_does_not_escape_reduced_agent_scope(self):
        import hashlib
        from seraph_platform.service import ToolService,Credential
        other=self.add_shared();service=ToolService(self.store,[]);service.configure_upstream_host(self.v,{(self.scope,'existing'):(self.client,('read',))})
        broad=Credential(hashlib.sha256(b'fictional-broad').hexdigest(),self.owner.principal_id,frozenset([self.scope,other]),self.f.f.f.now+1000)
        narrow=Credential(hashlib.sha256(b'fictional-narrow').hexdigest(),self.owner.principal_id,frozenset([self.scope]),self.f.f.f.now+1000)
        plan=service.call(broad,'gateway_oauth_activation_preview',{'scope_id':self.scope,'upstream_id':'existing'})
        args={'scope_id':self.scope,'upstream_id':'existing','plan_digest':plan['plan_digest'],'reason':'Reviewed shared fixture','operation_id':'scoped-activation'}
        result=service.call(broad,'gateway_oauth_activation_apply',args)
        self.assertEqual(service.call(broad,'gateway_oauth_activation_apply',args),result)
        self.error('OPERATION_REUSED',lambda:service.call(narrow,'gateway_oauth_activation_apply',args))
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM gateway_authorization_bindings').fetchone()[0],2)
    def test_activation_refuses_nested_core_transaction(self):
        with self.store.transaction():self.error('GATEWAY_TRANSACTION',lambda:self.api.preview(self.owner,self.scope,'existing'))
    def test_schema41_upgrade_preserves_configuration_and_creates_no_activation(self):
        from seraph_platform import PlatformStore
        path=self.store.path.parent/'schema41-fixture.db';db=sqlite3.connect(path);self.store.db.backup(db)
        db.execute('DROP TABLE gateway_authorization_bindings');without_forgetting_schema(db);db.execute("DELETE FROM platform_meta WHERE key='migration_43_digest'");db.execute("DELETE FROM platform_meta WHERE key='migration_42_digest'");db.execute("UPDATE platform_meta SET value='41' WHERE key='schema_version'");db.commit();db.close();inode=path.stat().st_ino
        reopened=PlatformStore(path)
        try:
            self.assertEqual(path.stat().st_ino,inode);self.assertEqual(reopened.db.execute("SELECT value FROM platform_meta WHERE key='schema_version'").fetchone()[0],'55')
            self.assertEqual(Gateway(reopened).get(self.owner,self.scope,upstream_id='existing'),self.gateway.get(self.owner,self.scope,upstream_id='existing'))
            self.assertEqual(reopened.db.execute('SELECT count(*) FROM gateway_authorization_bindings').fetchone()[0],0)
            self.assertEqual(reopened.db.execute('PRAGMA foreign_key_check').fetchall(),[])
        finally:reopened.close()
    def test_schema42_failure_rolls_back_new_binding_table_and_version(self):
        from pathlib import Path
        from unittest.mock import patch
        from seraph_platform import PlatformStore
        path=self.store.path.parent/'schema41-rollback.db';db=sqlite3.connect(path);self.store.db.backup(db)
        db.execute('DROP TABLE gateway_authorization_bindings');without_forgetting_schema(db);db.execute("DELETE FROM platform_meta WHERE key='migration_43_digest'");db.execute("DELETE FROM platform_meta WHERE key='migration_42_digest'");db.execute("UPDATE platform_meta SET value='41' WHERE key='schema_version'");db.commit();db.close()
        original=Path.read_text
        def read(source,*args,**kwargs):
            value=original(source,*args,**kwargs)
            return value+'\nCREATE TABLE synthetic_incomplete (' if source.name=='migration_v42.sql' else value
        with patch.object(Path,'read_text',read):self.error('SCHEMA_VERSION',lambda:PlatformStore(path))
        db=sqlite3.connect(path)
        try:
            self.assertEqual(db.execute("SELECT value FROM platform_meta WHERE key='schema_version'").fetchone()[0],'41')
            self.assertIsNone(db.execute("SELECT name FROM sqlite_master WHERE name='gateway_authorization_bindings'").fetchone())
        finally:db.close()
