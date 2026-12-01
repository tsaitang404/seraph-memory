from test_schema_fixture import without_forgetting_schema
"""Suspension is local denial, preserves private state and never revives old trust."""
import json,os,sqlite3,time,unittest
from unittest.mock import patch
import test_upstream_activation as fixtures
from seraph_platform.core import PlatformError
from seraph_platform.gateway import tool_name
from seraph_platform.upstream_activation import authorization_binding

class SuspensionTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.ActivationTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.api=self.f.api;self.store=self.f.store;self.owner=self.f.owner;self.scope=self.f.scope
        self.service,self.credential=self.f.routing_service();self.f.activate();self.f.discover();self.routing=self.f.policy()
    def plan(self):return self.api.suspension_preview(self.owner,self.scope,'existing')
    def suspend(self,plan=None,operation='suspend'):
        plan=plan or self.plan()
        return self.api.suspension_apply(self.owner,self.scope,'existing',plan_digest=plan['plan_digest'],reason='Reviewed local suspension',operation_id=operation)
    def binding(self):
        with self.store.transaction():return authorization_binding(self.store,self.scope,'existing',allow_suspended=True)
    def error(self,code,fn):
        with self.assertRaises(PlatformError) as caught:fn()
        self.assertEqual(caught.exception.code,code)
    def test_suspend_then_resume_requires_fresh_discovery_and_policy(self):
        before=self.f.v.status(self.owner,self.f.f.f.reference);plan=self.plan();result=self.suspend(plan)
        self.assertEqual(result['state'],'suspended');self.assertFalse(result['in_flight_requests_cancelled']);self.assertFalse(result['remote_credentials_revoked'])
        self.assertEqual(self.suspend(plan),result);self.assertEqual(self.binding()['state'],'suspended')
        self.assertEqual(self.f.gateway.get(self.owner,self.scope,upstream_id='existing')['oauth_binding_state'],'suspended')
        self.assertEqual(self.f.v.status(self.owner,self.f.f.f.reference),before)
        self.error('GATEWAY_OAUTH_ALREADY_SUSPENDED',lambda:self.suspend(operation='duplicate'))
        self.error('GATEWAY_OAUTH_SUSPENDED',lambda:self.f.host.bind_for_gateway(self.binding()))
        self.error('GATEWAY_OAUTH_SUSPENDED',lambda:self.f.gateway.discover(self.owner,self.scope,upstream_id='existing',expected_revision=3,reason='No discovery while stopped',operation_id='blocked-discovery'))
        self.f.activate('resume');self.assertEqual(self.binding()['state'],'active');self.assertEqual(self.binding()['upstream_revision'],4)
        self.error('GATEWAY_ROUTE_STALE',lambda:self.routing.resolve(self.owner,self.scope,'existing','read'))
        self.f.discover();self.f.policy()
        with patch.dict(os.environ,{'SSL_CERT_FILE':str(self.f.f.f.f.cert)}):result=self.service.gateway_router.call(self.credential,tool_name(self.scope,'existing','read'),{'scope_id':self.scope,'arguments':{},'operation_id':'resumed-read'})
        self.assertEqual(result['content'][0]['text'],'Fictional result')
    def test_busy_original_private_guard_does_not_block_local_denial(self):
        reference=self.f.f.f.reference
        with self.f.v._lease(reference,time.monotonic()+1):
            result=self.suspend();self.assertEqual(result['state'],'suspended')
        self.assertEqual(self.binding()['state'],'suspended')
    def test_missing_original_guard_can_stop_but_cannot_be_recreated_to_resume(self):
        row=self.f.v.db.execute('SELECT guard_id FROM upstream_credentials').fetchone();path=self.f.v.guards.root/row['guard_id'];path.unlink()
        self.suspend();self.error('GATEWAY_EXECUTOR_IDENTITY',lambda:self.api.preview(self.owner,self.scope,'existing'))
        self.assertFalse(path.exists());self.assertEqual(self.binding()['state'],'suspended')
    def test_old_pinned_client_is_fenced_without_static_fallback(self):
        pinned=self.f.host.bind_for_gateway(self.binding());self.suspend()
        self.error('GATEWAY_OAUTH_SUSPENDED',lambda:pinned.resolve_for_gateway(self.f.f.f.reference,self.f.client.resource,deadline=time.monotonic()+1,allow_refresh=True,before_send=lambda:None))
        self.error('GATEWAY_OAUTH_HOST_REQUIRED',lambda:self.f.host.resolve_for_gateway(self.f.f.f.reference,self.f.client.resource))
    def test_active_snapshot_cannot_be_reused_as_a_suspension_review(self):
        plan=self.api.preview(self.owner,self.scope,'existing')
        self.error('REVISION_CONFLICT',lambda:self.suspend(plan))
        self.assertEqual(self.binding()['state'],'active')
    def test_schema42_upgrade_preserves_existing_active_binding(self):
        from seraph_platform import PlatformStore
        path=self.store.path.parent/'schema42-suspension.db';db=sqlite3.connect(path);self.store.db.backup(db)
        db.execute('ALTER TABLE gateway_authorization_bindings DROP COLUMN state');without_forgetting_schema(db);db.execute("DELETE FROM platform_meta WHERE key='migration_43_digest'");db.execute("UPDATE platform_meta SET value='42' WHERE key='schema_version'");db.commit();db.close();inode=path.stat().st_ino
        upgraded=PlatformStore(path)
        try:
            with upgraded.transaction():bound=authorization_binding(upgraded,self.scope,'existing')
            self.assertEqual(bound['state'],'active');self.assertEqual(bound['grant_id'],self.binding()['grant_id']);self.assertEqual(path.stat().st_ino,inode)
            self.assertEqual(upgraded.db.execute('PRAGMA foreign_key_check').fetchall(),[])
        finally:upgraded.close()
    def test_issued_call_is_recorded_unknown_not_claimed_cancelled_or_replayed(self):
        import io
        tls=self.f.f.f.f;handler=tls.server.RequestHandlerClass;original=handler.do_POST;stopped=[]
        def post(h):
            if h.path=='/mcp':
                raw=h.rfile.read(int(h.headers['Content-Length']));message=json.loads(raw);h.rfile=io.BytesIO(raw)
                if message.get('method')=='tools/call':stopped.append(self.suspend())
            return original(h)
        with patch.object(handler,'do_POST',post),patch.dict(os.environ,{'SSL_CERT_FILE':str(tls.cert)}):
            self.error('GATEWAY_ROUTE_STALE',lambda:self.service.gateway_router.call(self.credential,tool_name(self.scope,'existing','read'),{'scope_id':self.scope,'arguments':{},'operation_id':'inflight-read'}))
        self.assertEqual(len(stopped),1);self.assertFalse(stopped[0]['in_flight_requests_cancelled'])
        row=self.store.db.execute('SELECT r.outcome FROM gateway_calls c JOIN gateway_call_results r ON r.call_id=c.id WHERE c.operation_id=?',('inflight-read',)).fetchone();self.assertEqual(row['outcome'],'unknown')
        self.assertEqual(sum(isinstance(r[2],dict) and r[2].get('method')=='tools/call' for r in tls.requests),1)
        self.assertEqual(self.binding()['state'],'suspended')
    def test_shared_reference_failure_rolls_back_all_suspension_revisions(self):
        other=self.f.add_shared();self.f.activate('include-shared')
        before=[tuple(row) for row in self.store.db.execute('SELECT * FROM gateway_upstream_heads ORDER BY scope_id,upstream_id')]
        self.store.db.execute("CREATE TRIGGER fail_second_suspension BEFORE INSERT ON gateway_authorization_bindings WHEN NEW.state='suspended' AND EXISTS(SELECT 1 FROM gateway_authorization_bindings WHERE state='suspended') BEGIN SELECT RAISE(ABORT,'Synthetic suspension failure'); END")
        with self.assertRaises(sqlite3.IntegrityError):self.suspend()
        self.assertEqual([tuple(row) for row in self.store.db.execute('SELECT * FROM gateway_upstream_heads ORDER BY scope_id,upstream_id')],before)
        self.assertEqual(self.store.db.execute("SELECT count(*) FROM gateway_authorization_bindings WHERE state='suspended'").fetchone()[0],0)
    def test_schema43_failure_does_not_leave_a_partial_state_column(self):
        from pathlib import Path
        from seraph_platform import PlatformStore
        path=self.store.path.parent/'schema42-failed-state.db';db=sqlite3.connect(path);self.store.db.backup(db)
        db.execute('ALTER TABLE gateway_authorization_bindings DROP COLUMN state');without_forgetting_schema(db);db.execute("DELETE FROM platform_meta WHERE key='migration_43_digest'");db.execute("UPDATE platform_meta SET value='42' WHERE key='schema_version'");db.commit();db.close()
        original=Path.read_text
        def read(source,*args,**kwargs):
            value=original(source,*args,**kwargs)
            return value+'\nCREATE TABLE incomplete (' if source.name=='migration_v43.sql' else value
        with patch.object(Path,'read_text',read):self.error('SCHEMA_VERSION',lambda:PlatformStore(path))
        db=sqlite3.connect(path)
        try:
            self.assertEqual(db.execute("SELECT value FROM platform_meta WHERE key='schema_version'").fetchone()[0],'42')
            self.assertNotIn('state',[row[1] for row in db.execute('PRAGMA table_info(gateway_authorization_bindings)')])
        finally:db.close()
    def test_scope_ceiling_and_replay_cannot_suspend_an_unreviewed_space(self):
        import hashlib
        from seraph_platform.service import Credential,ToolService
        other=self.f.add_shared();self.f.activate('include-scoped-shared')
        service=ToolService(self.store,[]);service.configure_upstream_host(self.f.v,{(self.scope,'existing'):(self.f.client,('read',))})
        broad=Credential(hashlib.sha256(b'fictional-broad-stop').hexdigest(),self.owner.principal_id,frozenset([self.scope,other]),self.f.f.f.f.now+1000)
        narrow=Credential(hashlib.sha256(b'fictional-narrow-stop').hexdigest(),self.owner.principal_id,frozenset([self.scope]),self.f.f.f.f.now+1000)
        with self.assertRaises(PlatformError):service.call(narrow,'gateway_oauth_suspension_preview',{'scope_id':self.scope,'upstream_id':'existing'})
        plan=service.call(broad,'gateway_oauth_suspension_preview',{'scope_id':self.scope,'upstream_id':'existing'})
        args={'scope_id':self.scope,'upstream_id':'existing','plan_digest':plan['plan_digest'],'reason':'Reviewed shared suspension','operation_id':'shared-suspend'}
        result=service.call(broad,'gateway_oauth_suspension_apply',args);self.assertEqual(len(result['affected']),2)
        self.error('OPERATION_REUSED',lambda:service.call(narrow,'gateway_oauth_suspension_apply',args))
