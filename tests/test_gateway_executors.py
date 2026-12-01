from test_schema_fixture import without_forgetting_schema
"""Real spawned executors, SIGKILL/SIGSTOP and actual synthetic TLS business calls."""
import hashlib,json,multiprocessing,os,signal,sqlite3,threading,time,unittest
from pathlib import Path
from unittest.mock import patch
import test_gateway_routing as fixtures
from seraph_platform import PlatformStore,Session,PlatformError
from seraph_platform.gateway_executors import GatewayExecutors,GatewayRecovery
from seraph_platform.gateway_routing import GatewayRouting


def executor_process(database,principal,scope,now,config,remote_token,cert,operation,approval,channel,before):
    from seraph_platform.gateway_router import GatewayRouter
    from seraph_platform.gateway_transport import MCPUpstreamClient
    from seraph_platform.gateway import tool_name
    from seraph_platform.service import Credential
    store=PlatformStore(database,clock=lambda:now)
    def factory(values,**kwargs):
        client=MCPUpstreamClient(values,resolve_secret=lambda ref:remote_token,ca_file=cert,**kwargs)
        if before:
            original=client.discover
            def paused():
                channel.send('guarded-before-discovery');channel.recv();return original()
            client.discover=paused
        return client
    router=GatewayRouter(store,authorize=lambda credential,scope,permission:store._authorize(Session(credential.principal_id),scope,permission),enabled=True,client_factory=factory)
    credential=Credential(hashlib.sha256(b'synthetic-child-identity').hexdigest(),principal,frozenset({scope}),now+600)
    try:
        router.call(credential,tool_name(scope,'synthetic','inspect'),{'scope_id':scope,'arguments':{},'operation_id':operation,'approval_id':approval});channel.send('completed')
    except PlatformError as error:channel.send(error.code)
    finally:channel.close();store.close()


def hold_inherited_guard(fd,channel):
    from seraph_platform.gateway_wire import _secure_child
    _secure_child(os.getppid());channel.send('holding-original-inode')
    try:channel.recv()
    finally:os.close(fd);channel.close()


class ExecutorTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.RoutingTests();self.f.setUp();self.addCleanup(self.f.doCleanups);self.store=self.f.store;self.owner=self.f.owner;self.agent=self.f.agent;self.scope=self.f.scope
        self.api=self.f.routing;self.host=GatewayExecutors(self.store);self.recovery=GatewayRecovery(self.store,self.host);self.f.policy('inspect','write');self.children=[];self.addCleanup(self.stop_children)
        self.f.f.f.remote.server.handle_error=lambda *args:None
    def stop_children(self):
        for process,channel in self.children:
            if process.is_alive():process.kill()
            process.join(5);channel.close()
    def start(self,before=True,operation='child-call'):
        approval=self.f.approve({},operation);context=multiprocessing.get_context('spawn');parent,child=context.Pipe()
        process=context.Process(target=executor_process,args=(str(self.store.path),self.agent.principal_id,self.scope,self.f.http.now,self.f.f.config,self.f.f.f.remote.token,str(self.f.f.f.cert),operation,approval,child,before));process.start();child.close();self.children.append((process,parent))
        if before:self.assertTrue(parent.poll(5));self.assertEqual(parent.recv(),'guarded-before-discovery')
        return process,parent,approval
    def receipt(self,operation='child-call'):return self.api.lookup(self.agent,self.scope,call_operation_id=operation)
    def kill(self,process):process.kill();process.join(5);self.assertFalse(process.is_alive())
    def recover(self,call,wait_for_kernel=False):
        deadline=time.monotonic()+3
        while True:
            try:plan=self.recovery.preview(self.owner,self.scope,call_id=call['id']);break
            except PlatformError as error:
                if not wait_for_kernel or error.code!='GATEWAY_EXECUTOR_ACTIVE' or time.monotonic()>=deadline:raise
                time.sleep(.01)
        return self.recovery.apply(self.owner,self.scope,call_id=call['id'],plan_digest=plan['plan_digest'],reason='Original kernel execution lock is now free',operation_id=self.f.op())
    def assert_code(self,code,fn):
        with self.assertRaises(PlatformError) as error:fn()
        self.assertEqual(error.exception.code,code)
    def test_live_and_sigstopped_process_cannot_be_recovered_even_after_clock_advances(self):
        process,channel,_=self.start();call=self.receipt();self.assertTrue(call['executor_guarded']);self.assertIsNone(call['result']);self.assert_code('GATEWAY_EXECUTOR_ACTIVE',lambda:self.recovery.preview(self.owner,self.scope,call_id=call['id']))
        os.kill(process.pid,signal.SIGSTOP);self.f.http.now+=100000
        self.assert_code('GATEWAY_EXECUTOR_ACTIVE',lambda:self.recovery.preview(self.owner,self.scope,call_id=call['id']));self.assertIsNone(self.receipt()['result']);self.assertEqual(self.f.remote_writes,0)
    def test_kill_before_business_send_recovers_not_sent_without_consuming_approval_or_replaying(self):
        process,_,approval=self.start();call=self.receipt();self.kill(process);plan=self.recovery.preview(self.owner,self.scope,call_id=call['id']);self.assertEqual(plan['recovered_outcome'],'not_sent')
        args=dict(call_id=call['id'],plan_digest=plan['plan_digest'],reason='Verified local executor release',operation_id='recover-once')
        result=self.recovery.apply(self.owner,self.scope,**args);self.assertEqual(result,self.recovery.apply(self.owner,self.scope,**args));self.assertEqual(result['result']['outcome'],'not_sent');self.assertEqual(result['receipt_provenance'],'executor_recovery');self.assertFalse(self.api.approval_get(self.agent,self.scope,approval_id=approval)['used'])
        self.f.assert_error(self.f.routed(self.f.write_name,{},'child-call',approval),'GATEWAY_CALL_UNCERTAIN');self.assertEqual(self.f.remote_writes,0)
    def test_kill_after_actual_tls_write_records_unknown_and_permits_manual_review_only(self):
        entered=threading.Event();release=threading.Event();original=self.f.f.on_call
        def slow(params):
            result=original(params);entered.set();release.wait(8);return result
        self.f.f.on_call=slow;self.addCleanup(release.set)
        process,_,approval=self.start(False)
        try:
            self.assertTrue(entered.wait(5));call=self.receipt();self.assertTrue(call['may_have_been_sent']);self.assert_code('GATEWAY_EXECUTOR_ACTIVE',lambda:self.recovery.preview(self.owner,self.scope,call_id=call['id']));self.kill(process)
            result=self.recover(call,wait_for_kernel=True);self.assertEqual(result['result']['outcome'],'unknown');self.assertEqual(result['receipt_provenance'],'executor_recovery');self.assertEqual(self.f.remote_writes,1)
            source=self.store.record_source(self.owner,self.scope,system='manual-upstream-log',external_id='synthetic-child-write',content='Fictional operator inspected upstream business evidence.',operation_id=self.f.op())
            plan=self.api.reconciliation_preview(self.owner,self.scope,call_id=call['id'],decision='effect_confirmed',source_id=source['source_id'],source_revision=source['revision']);self.assertEqual(plan['native_receipt']['outcome'],'unknown')
            self.f.assert_error(self.f.routed(self.f.write_name,{},'child-call',approval),'GATEWAY_CALL_UNCERTAIN');self.assertEqual(self.f.remote_writes,1)
        finally:release.set()
    def test_missing_replaced_or_symlinked_guard_never_becomes_ownership_proof(self):
        process,_,_=self.start();call=self.receipt();self.kill(process);path=self.host.root/call['id'];original=path.read_bytes();path.unlink()
        self.assert_code('GATEWAY_EXECUTOR_IDENTITY',lambda:self.recovery.preview(self.owner,self.scope,call_id=call['id']));self.assertFalse(path.exists())
        path.write_bytes(b'x'*32);path.chmod(0o600);self.assert_code('GATEWAY_EXECUTOR_IDENTITY',lambda:self.recovery.preview(self.owner,self.scope,call_id=call['id']));path.unlink();target=self.host.root/'unrelated';target.write_bytes(original);target.chmod(0o600);path.symlink_to(target)
        self.assert_code('GATEWAY_EXECUTOR_IDENTITY',lambda:self.recovery.preview(self.owner,self.scope,call_id=call['id']));self.assertIsNone(self.receipt()['result']);self.assertEqual(self.f.remote_writes,0)
    def test_database_copy_cannot_recover_original_executor_or_create_new_guards(self):
        process,_,_=self.start();call=self.receipt();self.kill(process);path=self.store.path.parent/'copied.db';db=sqlite3.connect(path);self.store.db.backup(db);db.close();copy=PlatformStore(path)
        try:
            guards=GatewayExecutors(copy);api=GatewayRecovery(copy,guards);self.assert_code('GATEWAY_EXECUTOR_IDENTITY',lambda:api.preview(self.owner,self.scope,call_id=call['id']));self.assertFalse(guards.root.exists())
        finally:copy.close()
    def test_changed_host_and_hardlinked_guard_are_rejected_without_receipt_mutation(self):
        process,_,_=self.start();call=self.receipt();self.kill(process);read=Path.read_text
        def changed(path,*args,**kwargs):return 'f'*32 if str(path)=='/etc/machine-id' else read(path,*args,**kwargs)
        with patch.object(Path,'read_text',changed):self.assert_code('GATEWAY_EXECUTOR_IDENTITY',lambda:self.recovery.preview(self.owner,self.scope,call_id=call['id']))
        os.link(self.host.root/call['id'],self.host.root/'hardlink');self.assert_code('GATEWAY_EXECUTOR_IDENTITY',lambda:self.recovery.preview(self.owner,self.scope,call_id=call['id']));self.assertIsNone(self.receipt()['result'])
    def test_guard_replaced_during_discovery_prevents_business_send_and_records_not_sent(self):
        original=self.f.f.factory
        def factory(values,**kwargs):
            client=original(values,**kwargs);discover=client.discover
            def replaced():
                result=discover();call=self.receipt('in-process');(self.host.root/call['id']).unlink();return result
            client.discover=replaced;return client
        self.f.http.service.gateway_router._factory=factory;approval=self.f.approve({},'in-process');self.f.assert_error(self.f.routed(self.f.write_name,{},'in-process',approval),'GATEWAY_EXECUTOR_IDENTITY');self.assertEqual(self.f.remote_writes,0);self.assertEqual(self.receipt('in-process')['result']['outcome'],'not_sent')
    def test_nonadmin_scope_ceiling_stale_preview_and_completed_call_cannot_be_recovered(self):
        process,_,_=self.start();call=self.receipt();self.kill(process)
        self.assert_code('FORBIDDEN',lambda:self.recovery.preview(self.agent,self.scope,call_id=call['id']))
        args={'scope_id':self.scope,'call_id':call['id']};self.f.assert_error(self.f.rpc('gateway_call_recovery_preview',args),'FORBIDDEN')
        r=self.f.rpc('gateway_call_recovery_preview',args,token=self.f.admin_token);self.assertFalse(r['result']['isError']);plan=json.loads(r['result']['content'][0]['text'])
        self.assert_code('REVISION_CONFLICT',lambda:self.recovery.apply(self.owner,self.scope,call_id=call['id'],plan_digest='wrong',reason='Stale preview',operation_id=self.f.op()))
        r=self.f.rpc('gateway_call_recovery_apply',{**args,'plan_digest':plan['plan_digest'],'reason':'Exact orphan ownership evidence','operation_id':'rpc-recovery'},token=self.f.admin_token);self.assertFalse(r['result']['isError']);self.assertEqual(json.loads(r['result']['content'][0]['text'])['result']['outcome'],'not_sent')
        self.assert_code('GATEWAY_CALL_COMPLETED',lambda:self.recovery.preview(self.owner,self.scope,call_id=call['id']))
    def test_legacy_schema39_upgrade_never_invents_executor_guards(self):
        process,_,_=self.start();call=self.receipt();self.kill(process);path=self.store.path.parent/'legacy39.db';db=sqlite3.connect(path);self.store.db.backup(db);db.execute('DROP TABLE gateway_authorization_bindings');db.execute('DROP TABLE gateway_session_cleanups');db.execute('DROP TABLE gateway_call_executors');without_forgetting_schema(db);db.execute("DELETE FROM platform_meta WHERE key='migration_43_digest'");db.execute("DELETE FROM platform_meta WHERE key='migration_42_digest'");db.execute("DELETE FROM platform_meta WHERE key='migration_41_digest'");db.execute("DELETE FROM platform_meta WHERE key='migration_40_digest'");db.execute("UPDATE platform_meta SET value='39' WHERE key='schema_version'");db.commit();db.close();legacy=PlatformStore(path)
        try:
            api=GatewayRecovery(legacy,GatewayExecutors(legacy));self.assertFalse(GatewayRouting(legacy).call_status(self.agent,self.scope,call_id=call['id'])['executor_guarded']);self.assert_code('GATEWAY_RECOVERY_UNPROTECTED',lambda:api.preview(self.owner,self.scope,call_id=call['id']));self.assertEqual(legacy.db.execute('PRAGMA foreign_key_check').fetchall(),[])
        finally:legacy.close()
    def test_network_filesystem_is_rejected_before_intent_or_guard_creation(self):
        approval=self.f.approve({},'no-shared-filesystem')
        with patch.object(GatewayExecutors,'_filesystem_magic',return_value=0x6969):self.f.assert_error(self.f.routed(self.f.write_name,{},'no-shared-filesystem',approval),'GATEWAY_EXECUTOR_FILESYSTEM')
        self.assertFalse(self.host.root.exists());self.assertEqual(self.store.db.execute('SELECT count(*) FROM gateway_calls').fetchone()[0],0);self.assertEqual(self.f.remote_writes,0)
    def test_actual_kernel_filesystem_type_is_used_without_mountinfo_subvolume_guessing(self):
        self.assertIn(self.host._filesystem(),('ext','xfs','btrfs','tmpfs','overlay','f2fs'))
        read=Path.read_text
        def misleading(path,*args,**kwargs):return '1 0 999:999 / / rw - nfs synthetic:/share rw' if str(path)=='/proc/self/mountinfo' else read(path,*args,**kwargs)
        with patch.object(Path,'read_text',misleading):self.assertIn(self.host._filesystem(),('ext','xfs','btrfs','tmpfs','overlay','f2fs'))
        with patch.object(GatewayExecutors,'_filesystem_magic',return_value=0x65735546):self.assert_code('GATEWAY_EXECUTOR_FILESYSTEM',self.host._filesystem)
    def test_recovery_rechecks_lock_after_preview_and_never_clears_a_new_holder(self):
        process,_,_=self.start();call=self.receipt();self.kill(process);plan=self.recovery.preview(self.owner,self.scope,call_id=call['id']);owner=self.recovery._owner(call['id'])
        with self.host.lease(call['id'],expected=owner):self.assert_code('GATEWAY_EXECUTOR_ACTIVE',lambda:self.recovery.apply(self.owner,self.scope,call_id=call['id'],plan_digest=plan['plan_digest'],reason='Old free-lock preview',operation_id='busy-after-preview'))
        self.assertIsNone(self.receipt()['result']);self.assertEqual(self.recover(call)['result']['outcome'],'not_sent')
    def test_receipt_plan_changes_if_a_business_issue_marker_appears(self):
        process,_,_=self.start();call=self.receipt();self.kill(process);plan=self.recovery.preview(self.owner,self.scope,call_id=call['id'])
        self.store.db.execute('INSERT INTO gateway_call_attempts VALUES (?,?)',(call['id'],self.store.clock()))
        self.assert_code('REVISION_CONFLICT',lambda:self.recovery.apply(self.owner,self.scope,call_id=call['id'],plan_digest=plan['plan_digest'],reason='Cannot trust old not-sent preview',operation_id='stale-not-sent'))
        self.assertIsNone(self.receipt()['result']);self.assertEqual(self.recover(call)['result']['outcome'],'unknown')
    def test_terminal_call_retires_only_its_own_guard_and_preserves_another_live_call(self):
        process,_,_=self.start();pending=self.receipt();approval=self.f.approve({},'normal-call');response=self.f.routed(self.f.write_name,{},'normal-call',approval);self.assertFalse(response['result']['isError']);done=self.receipt('normal-call')
        self.assertFalse((self.host.root/done['id']).exists());self.assertTrue((self.host.root/pending['id']).exists());self.assertEqual(self.f.remote_writes,1)
        self.assert_code('GATEWAY_CALL_COMPLETED',lambda:self.recovery.preview(self.owner,self.scope,call_id=done['id']));self.assert_code('GATEWAY_EXECUTOR_ACTIVE',lambda:self.recovery.preview(self.owner,self.scope,call_id=pending['id']))
    def test_atomic_intent_failure_retires_uncommitted_guard_without_network(self):
        approval=self.f.approve({},'failed-owner');self.store.db.execute("CREATE TRIGGER reject_owner BEFORE INSERT ON gateway_call_executors BEGIN SELECT RAISE(ABORT,'synthetic owner transaction failure'); END")
        response=self.f.routed(self.f.write_name,{},'failed-owner',approval);self.assertEqual(response['error']['code'],-32603);self.assertEqual(self.store.db.execute('SELECT count(*) FROM gateway_calls').fetchone()[0],0);self.assertEqual(list(self.host.root.iterdir()),[]);self.assertEqual(self.f.remote_writes,0)
    def test_recovery_command_rollback_keeps_the_original_guard_for_a_later_attempt(self):
        process,_,_=self.start();call=self.receipt();self.kill(process);plan=self.recovery.preview(self.owner,self.scope,call_id=call['id'])
        self.store.db.execute("CREATE TRIGGER reject_recovery_command BEFORE INSERT ON operations WHEN NEW.operation_id='recover-rollback' BEGIN SELECT RAISE(ABORT,'synthetic command rollback'); END")
        with self.assertRaises(sqlite3.IntegrityError):self.recovery.apply(self.owner,self.scope,call_id=call['id'],plan_digest=plan['plan_digest'],reason='Must not delete uncommitted ownership',operation_id='recover-rollback')
        self.assertIsNone(self.receipt()['result']);self.assertTrue((self.host.root/call['id']).exists());self.assertEqual(self.recover(call)['result']['outcome'],'not_sent');self.assertFalse((self.host.root/call['id']).exists())
    def test_network_child_keeps_original_kernel_lock_after_parent_lease_scope_ends(self):
        from seraph_platform.gateway_wire import _InheritedDescriptor
        from seraph_platform.core import identifier,encode
        from seraph_platform.gateway_routing import arguments_digest
        key=identifier();policy=self.api._head(self.scope,'synthetic','inspect');context=multiprocessing.get_context('spawn');parent,child=context.Pipe()
        with self.host.lease(key,create=True) as lease:
            with self.store.transaction():
                self.store.db.execute('INSERT INTO gateway_calls VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)',(key,self.scope,self.agent.principal_id,'synthetic',policy['upstream_revision'],policy['plugin_revision'],'inspect',policy['revision'],policy['discovery_job_id'],arguments_digest({}),'inherited-only',None,self.store.clock()))
                self.store.db.execute('INSERT INTO gateway_call_executors VALUES (?,?,?)',(key,encode(lease.metadata),self.store.clock()))
            process=context.Process(target=hold_inherited_guard,args=(_InheritedDescriptor(lease.fd),child));process.start();child.close();self.children.append((process,parent));self.assertTrue(parent.poll(5));self.assertEqual(parent.recv(),'holding-original-inode')
        self.assert_code('GATEWAY_EXECUTOR_ACTIVE',lambda:self.recovery.preview(self.owner,self.scope,call_id=key));self.assertTrue((self.host.root/key).exists());parent.send('close');process.join(3);self.assertFalse(process.is_alive());self.assertEqual(self.recover({'id':key})['result']['outcome'],'not_sent')
    def test_guard_records_are_immutable_and_receipt_insert_failure_can_be_recovered_safely(self):
        approval=self.f.approve({},'failed-receipt');self.store.db.execute("CREATE TRIGGER fail_receipt BEFORE INSERT ON gateway_call_results BEGIN SELECT RAISE(ABORT,'synthetic failure'); END")
        response=self.f.routed(self.f.write_name,{},'failed-receipt',approval);self.assertEqual(response['error']['code'],-32603);call=self.receipt('failed-receipt');self.assertTrue(call['may_have_been_sent']);self.assertIsNone(call['result']);self.assertEqual(self.f.remote_writes,1)
        with self.assertRaises(sqlite3.IntegrityError):self.store.db.execute('DELETE FROM gateway_call_executors')
        plan=self.recovery.preview(self.owner,self.scope,call_id=call['id'])
        with self.assertRaises(sqlite3.IntegrityError):self.recovery.apply(self.owner,self.scope,call_id=call['id'],plan_digest=plan['plan_digest'],reason='Synthetic insert failure',operation_id='recover-failure')
        self.assertIsNone(self.receipt('failed-receipt')['result']);self.store.db.execute('DROP TRIGGER fail_receipt');self.assertEqual(self.recover(call)['result']['outcome'],'unknown');self.assertEqual(self.f.remote_writes,1)

if __name__=='__main__':unittest.main()
