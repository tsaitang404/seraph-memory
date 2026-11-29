"""Persistent scope barriers, stale callbacks and finite task recovery."""
import json
import sqlite3
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from seraph_platform import PlatformStore,PlatformError
from seraph_platform.maintenance import ScopeMaintenance
from seraph_platform.importer import OfflineImporter
import test_platform_core as fixtures
import test_trilium_delivery as remote_fixtures


class MaintenanceTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.PlatformCase();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.store,self.session,self.scope=self.f.store,self.f.admin,self.f.scope
        self.maintenance=ScopeMaintenance(self.store)
    def configure(self,**changes):
        args=dict(frozen=True,expected_revision=0,reason='Explicit local maintenance fixture',operation_id='freeze')
        args.update(changes)
        return self.maintenance.configure(self.session,self.scope,**args)
    def code(self,code,callback):
        with self.assertRaises(PlatformError) as exc:callback()
        self.assertEqual(exc.exception.code,code)

    def test_reads_remain_available_all_normal_writes_and_replays_are_frozen(self):
        source=self.f.source();self.configure()
        self.assertEqual(self.store.get_source(self.f.agent,self.scope,source['source_id'],1)['content'],'Example source')
        self.code('SCOPE_FROZEN',lambda:self.f.source(external_id='later'))
        self.code('SCOPE_FROZEN',lambda:self.f.queue.enqueue(self.session,self.scope,kind='fixture',dedupe_key='new',payload={}))
        self.code('SCOPE_FROZEN',lambda:self.f.queue.claim(self.f.worker,self.scope))
        self.store.record_source(self.session,self.f.private,system='fixture',external_id='private',content='Still isolated',operation_id='other-scope')
        self.assertTrue(self.maintenance.get(self.f.agent,self.scope)['frozen'])

    def test_persistent_revision_reopen_and_stale_configuration(self):
        frozen=self.configure();self.assertTrue(frozen['frozen']);self.assertTrue(frozen['fresh_read_required'])
        self.assertEqual(frozen,self.configure())
        self.assertGreater(frozen['outbox_watermark'],0)
        reopened=PlatformStore(self.f.path,clock=self.store.clock)
        try:
            self.assertTrue(ScopeMaintenance(reopened).get(self.f.agent,self.scope)['frozen'])
            self.code('SCOPE_FROZEN',lambda:reopened.record_source(self.session,self.scope,system='fixture',external_id='bad',content='No',operation_id='bad'))
        finally:reopened.close()
        self.code('REVISION_CONFLICT',lambda:self.configure(frozen=False,operation_id='stale-resume'))
        self.configure(frozen=False,expected_revision=1,operation_id='resume')
        self.assertFalse(self.maintenance.get(self.f.agent,self.scope)['frozen'])
        # Old receipt remains a snapshot and must not be mistaken for live state.
        self.assertEqual(self.configure(),frozen)
        self.assertFalse(self.maintenance.get(self.f.agent,self.scope)['frozen'])

    def test_fenced_job_cannot_commit_after_freeze_and_resume(self):
        job=self.f.queue.enqueue(self.session,self.scope,kind='fixture',dedupe_key='task',payload={})
        claimed=self.f.queue.claim(self.f.worker,self.scope)
        frozen=self.configure();self.assertEqual(frozen['interrupted_jobs'],1)
        self.configure(frozen=False,expected_revision=1,operation_id='resume')
        self.code('STALE_LEASE',lambda:self.f.queue.complete(self.f.worker,self.scope,job['id'],claimed['fencing_token'],result={'old':True}))
        recovered=self.f.queue.claim(self.f.other_worker,self.scope)
        self.assertEqual(recovered['id'],job['id']);self.assertGreater(recovered['fencing_token'],claimed['fencing_token'])
        self.assertEqual((recovered['attempts'],recovered['max_attempts']),(2,3))
        completed=self.f.queue.complete(self.f.other_worker,self.scope,job['id'],recovered['fencing_token'],result={'fresh':True})
        self.assertEqual(completed['state'],'succeeded')

    def test_exhausted_interruption_never_grants_additional_attempts(self):
        job=self.f.queue.enqueue(self.session,self.scope,kind='fixture',dedupe_key='last-attempt',payload={},max_attempts=1)
        self.f.queue.claim(self.f.worker,self.scope)
        self.assertEqual(self.configure()['exhausted_interrupted_jobs'],1)
        self.configure(frozen=False,expected_revision=1,operation_id='resume')
        self.assertIsNone(self.f.queue.claim(self.f.worker,self.scope))
        final=self.f.queue.get(self.session,self.scope,job['id'])
        self.assertEqual((final['state'],final['attempts'],final['max_attempts']),('failed',1,1))
        self.assertEqual(final['error_code'],'LEASE_EXHAUSTED')

    def test_freeze_waits_for_existing_transaction_and_then_blocks_later_writes(self):
        other=PlatformStore(self.f.path,clock=self.store.clock);self.addCleanup(other.close)
        started=threading.Event();release=threading.Event();freeze_started=threading.Event()
        def writer():
            with self.store.transaction():
                self.f.source(operation_id='before-barrier')
                started.set()
                if not release.wait(3):raise RuntimeError('Fixture writer not released')
        def freeze():
            freeze_started.set()
            return ScopeMaintenance(other).configure(self.session,self.scope,frozen=True,expected_revision=0,reason='Concurrent barrier',operation_id='concurrent-freeze')
        with ThreadPoolExecutor(max_workers=2) as pool:
            write=pool.submit(writer);self.assertTrue(started.wait(2))
            freezing=pool.submit(freeze);self.assertTrue(freeze_started.wait(2));release.set()
            write.result(timeout=5);result=freezing.result(timeout=5)
        source_event=self.store.db.execute("SELECT sequence FROM outbox WHERE operation_id='before-barrier'").fetchone()[0]
        self.assertLess(source_event,result['outbox_watermark'])
        self.code('SCOPE_FROZEN',lambda:self.f.source(operation_id='after-barrier'))

    def test_freeze_is_atomic_if_state_insert_fails(self):
        job=self.f.queue.enqueue(self.session,self.scope,kind='fixture',dedupe_key='task',payload={})
        claimed=self.f.queue.claim(self.f.worker,self.scope)
        self.store.db.execute("CREATE TRIGGER fail_maintenance BEFORE INSERT ON scope_maintenance_revisions BEGIN SELECT RAISE(ABORT,'Synthetic state interruption'); END")
        with self.assertRaises(sqlite3.IntegrityError):self.configure()
        self.assertFalse(self.maintenance.get(self.f.agent,self.scope)['frozen'])
        self.assertEqual(self.f.queue.get(self.session,self.scope,job['id'])['fencing_token'],claimed['fencing_token'])
        self.assertFalse(self.store.db.execute("SELECT 1 FROM outbox WHERE event_type='scope.maintenance_changed'").fetchone())
        self.store.db.execute('DROP TRIGGER fail_maintenance')
        self.assertTrue(self.configure()['frozen'])

    def test_admin_authorization_and_immutable_history(self):
        self.code('FORBIDDEN',lambda:self.maintenance.configure(self.f.agent,self.scope,frozen=True,expected_revision=0,reason='Not authorized',operation_id='denied'))
        self.configure()
        with self.assertRaises(sqlite3.IntegrityError):
            with self.store.transaction():self.store.db.execute('DELETE FROM scope_maintenance_revisions')
        self.store.db.execute('UPDATE principals SET admin=0 WHERE id=?',(self.session.principal_id,))
        self.code('FORBIDDEN',self.configure)

    def test_freeze_does_not_turn_untouched_import_into_changed_domain_data(self):
        scope=self.store.create_scope(self.session,'Import barrier fixture')
        batch=OfflineImporter(self.store).import_data(self.session,scope,instance_id='freeze-import',data={'entities':[],'facts':[{'fact_id':1,'content':'Retained'}]})['batch_id']
        self.maintenance.configure(self.session,scope,frozen=True,expected_revision=0,reason='Inspect import',operation_id='import-freeze')
        self.assertTrue(OfflineImporter(self.store).reconcile(self.session,batch)['unchanged'])
        self.code('SCOPE_FROZEN',lambda:OfflineImporter(self.store).rollback(self.session,batch))
        self.maintenance.configure(self.session,scope,frozen=False,expected_revision=1,reason='Approved local rollback',operation_id='import-resume')
        self.assertEqual(OfflineImporter(self.store).rollback(self.session,batch)['state'],'rolled_back')

    def test_source_write_receipt_cannot_bypass_the_frozen_state(self):
        args=dict(system='fixture',external_id='stable',content='Original',operation_id='original')
        result=self.store.record_source(self.session,self.scope,**args)
        self.configure()
        self.code('SCOPE_FROZEN',lambda:self.store.record_source(self.session,self.scope,**args))
        self.configure(frozen=False,expected_revision=1,operation_id='resume')
        self.assertEqual(self.store.record_source(self.session,self.scope,**args),result)


class RemoteBarrierTests(unittest.TestCase):
    def setUp(self):
        self.f=remote_fixtures.DeliveryTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.store,self.session,self.scope=self.f.store,self.f.session,self.f.scope
    def freeze(self):return ScopeMaintenance(self.store).configure(self.session,self.scope,frozen=True,expected_revision=0,reason='Remote drain check',operation_id='freeze')

    def test_unknown_and_expected_present_attempts_block_barrier_without_network(self):
        self.store.db.execute('INSERT INTO trilium_push_attempts VALUES (?,?,?,?,?,?)',('attempt',self.scope,self.f.intent,self.session.principal_id,'fixture-attempt',self.store.clock()))
        for state in (None,'expected_present'):
            if state:self.store.db.execute('INSERT INTO trilium_push_observations VALUES (?,?,?,?,?,?,?,?)',('attempt',1,self.scope,state,'{}',None,self.session.principal_id,self.store.clock()))
            with self.assertRaises(PlatformError) as exc:self.freeze()
            self.assertEqual(exc.exception.code,'SCOPE_REMOTE_NOT_QUIET')
            self.assertFalse(ScopeMaintenance(self.store).get(self.session,self.scope)['frozen'])
        self.assertEqual(self.f.remote.calls,[])

    def test_active_external_push_lease_blocks_even_with_confirmed_history(self):
        from seraph_platform.queue import JobQueue
        self.f.send()
        queue=JobQueue(self.store)
        queued=queue.enqueue(self.session,self.scope,kind='trilium.push/1',dedupe_key='active-push',payload={})
        job=queue.claim(self.session,self.scope,kinds=['trilium.push/1'])
        with self.assertRaises(PlatformError) as exc:self.freeze()
        self.assertEqual(exc.exception.code,'SCOPE_REMOTE_NOT_QUIET')
        queue.complete(self.session,self.scope,queued['id'],job['fencing_token'],result={'drained':True})
        self.assertTrue(self.freeze()['frozen'])

    def test_confirmed_remote_attempt_allows_freeze_but_further_send_is_denied(self):
        self.assertEqual(self.f.send()['state'],'confirmed')
        self.assertTrue(self.freeze()['frozen']);before=len(self.f.remote.calls)
        with self.assertRaises(PlatformError) as exc:self.f.send(operation='after-freeze')
        self.assertEqual(exc.exception.code,'SCOPE_FROZEN');self.assertEqual(len(self.f.remote.calls),before)


class ModelBarrierTests(unittest.TestCase):
    def setUp(self):
        import test_extraction as extraction_fixtures
        self.f=extraction_fixtures.ExtractionTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.other=PlatformStore(self.f.store.path,clock=self.f.store.clock);self.addCleanup(self.other.close)
        self.maintenance=ScopeMaintenance(self.other)

    def test_model_result_cannot_cross_a_freeze_and_resume_epoch(self):
        self.f.enqueue()
        def hook():
            self.maintenance.configure(self.f.admin,self.f.scope,frozen=True,expected_revision=0,reason='Freeze during model call',operation_id='freeze')
            self.maintenance.configure(self.f.admin,self.f.scope,frozen=False,expected_revision=1,reason='Resume with fenced generations',operation_id='resume')
        self.f.transport.hook=hook
        with self.assertRaises(PlatformError) as exc:self.f.process()
        self.assertEqual(exc.exception.code,'STALE_LEASE')
        self.assertEqual(self.f.store.db.execute('SELECT COUNT(*) FROM extraction_claims').fetchone()[0],0)
        self.f.transport.hook=None
        self.assertEqual(self.f.process()['state'],'succeeded')
        self.assertEqual(self.f.store.db.execute('SELECT COUNT(*) FROM extraction_claims').fetchone()[0],1)
        self.assertEqual(self.f.transport.calls,2)

    def test_model_result_while_frozen_cannot_commit(self):
        self.f.enqueue()
        self.f.transport.hook=lambda:self.maintenance.configure(self.f.admin,self.f.scope,frozen=True,expected_revision=0,
            reason='Pause model result',operation_id='freeze')
        with self.assertRaises(PlatformError) as exc:self.f.process()
        self.assertEqual(exc.exception.code,'SCOPE_FROZEN')
        self.assertEqual(self.f.store.db.execute('SELECT COUNT(*) FROM extraction_claims').fetchone()[0],0)
        self.assertTrue(self.maintenance.get(self.f.agent,self.f.scope)['frozen'])


class MaintenanceInterfaceTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.PlatformCase();self.f.setUp();self.addCleanup(self.f.doCleanups)

    def test_authenticated_http_scope_ceiling_admin_check_and_frozen_reads(self):
        import hashlib
        from seraph_platform.service import ToolService,Credential,local_server
        from seraph_platform.client import PlatformClient,ClientError
        token='synthetic-maintenance-owner-1234567890';agent_token='synthetic-maintenance-agent-1234567890'
        service=ToolService(self.f.store,[
            Credential(hashlib.sha256(token.encode()).hexdigest(),self.f.admin.principal_id,frozenset({self.f.scope}),self.f.store.clock()+3600),
            Credential(hashlib.sha256(agent_token.encode()).hexdigest(),self.f.agent.principal_id,frozenset({self.f.scope}),self.f.store.clock()+3600)])
        server=local_server(service);thread=threading.Thread(target=server.serve_forever,kwargs={'poll_interval':.01},daemon=True);thread.start()
        def close():server.shutdown();thread.join(5);server.server_close()
        self.addCleanup(close)
        endpoint=f'http://127.0.0.1:{server.server_port}'
        owner=PlatformClient(endpoint,self.f.scope,'secret://fixture',lambda _:token)
        agent=PlatformClient(endpoint,self.f.scope,'secret://fixture',lambda _:agent_token)
        descriptor=next(tool for tool in owner.tools()['tools'] if tool['name']=='scope_maintenance_configure')
        self.assertEqual(descriptor['inputSchema']['properties']['frozen']['type'],'boolean')
        args=dict(frozen=True,expected_revision=0,reason='Authenticated local fixture',operation_id='freeze')
        with self.assertRaises(ClientError):agent.call('scope_maintenance_configure',args)
        self.assertTrue(owner.call('scope_maintenance_configure',args)['frozen'])
        self.assertTrue(agent.call('scope_maintenance_get',{})['frozen'])
        with self.assertRaises(ClientError):agent.call('source_record',dict(system='fixture',external_id='bad',content='No write',operation_id='bad'))
        private=PlatformClient(endpoint,self.f.private,'secret://fixture',lambda _:token)
        with self.assertRaises(ClientError):private.call('scope_maintenance_get',{})

    def test_cli_persists_barrier_and_requires_current_revision_to_resume(self):
        import subprocess,sys
        command=[sys.executable,'-m','seraph_platform','maintenance-set','--database',str(self.f.path),
            '--principal',self.f.admin.principal_id,'--scope',self.f.scope,'--reason','Local CLI fixture']
        frozen=subprocess.run(command+['--state','frozen','--expected-revision','0','--operation-id','cli-freeze'],capture_output=True,text=True)
        self.assertEqual(frozen.returncode,0,frozen.stderr);self.assertTrue(json.loads(frozen.stdout)['frozen'])
        stale=subprocess.run(command+['--state','active','--expected-revision','0','--operation-id','stale-resume'],capture_output=True,text=True)
        self.assertEqual(stale.returncode,2);self.assertEqual(json.loads(stale.stderr)['code'],'REVISION_CONFLICT')
        resumed=subprocess.run(command+['--state','active','--expected-revision','1','--operation-id','cli-resume'],capture_output=True,text=True)
        self.assertEqual(resumed.returncode,0,resumed.stderr);self.assertFalse(json.loads(resumed.stdout)['frozen'])
