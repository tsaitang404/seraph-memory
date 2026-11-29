"""Persistent local acceptance tests. No legacy DB, provider, HTTP or remote calls."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from seraph_platform import PlatformStore, PlatformError, Session, JobQueue


class Clock:
    def __init__(self): self.now = 1000.0
    def __call__(self): return self.now


class PlatformCase(unittest.TestCase):
    def setUp(self):
        artifacts = ROOT / 'artifacts' / 'platform-core-tests'
        artifacts.mkdir(parents=True, exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=artifacts)
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / 'platform.db'
        self.clock = Clock()
        self.store = self.open_store()
        initial = self.store.bootstrap('Acceptance workspace', 'Local owner')
        self.admin = Session(initial['principal_id'])
        self.scope = self.store.create_scope(self.admin, 'shared')
        self.private = self.store.create_scope(self.admin, 'private')
        self.agent = Session(self.store.provision_principal(self.admin, 'Agent'))
        self.worker = Session(self.store.provision_principal(self.admin, 'Worker'))
        self.other_worker = Session(self.store.provision_principal(self.admin, 'Other worker'))
        for principal in (self.agent, self.worker, self.other_worker):
            self.store.set_grants(self.admin, principal.principal_id, self.scope, ['read', 'write', 'work'])
        self.queue = JobQueue(self.store)
        self.counter = 0

    def open_store(self):
        store = PlatformStore(self.path, clock=self.clock)
        self.addCleanup(store.close)
        return store

    def op(self):
        self.counter += 1
        return f'operation-{self.counter}'

    def source(self, **kw):
        opts = dict(system='fixture', external_id='source-1', content='Example source', operation_id=self.op())
        opts.update(kw)
        return self.store.record_source(self.admin, self.scope, **opts)

    def entity(self, **kw):
        opts = dict(namespace='fixture.v1', external_key='host-1', type_key='host', name='Host', operation_id=self.op())
        opts.update(kw)
        return self.store.create_entity(self.admin, self.scope, **opts)

    def assertion(self, body=None, **kw):
        source = self.source()
        opts = dict(body={'text':'A retained observation'} if body is None else body, source_id=source['source_id'], source_revision=source['revision'], operation_id=self.op())
        opts.update(kw)
        return self.store.create_assertion(self.admin, self.scope, **opts)

    def code(self, code, action):
        with self.assertRaises(PlatformError) as error: action()
        self.assertEqual(error.exception.code, code)

    def counts(self):
        return {t:self.store.db.execute(f'SELECT COUNT(*) FROM {t}').fetchone()[0] for t in ('sources','source_revisions','entities','entity_revisions','assertions','assertion_revisions','operations','outbox','jobs','outbox_deliveries')}

    def job(self, **kw):
        args = dict(kind='test.v1', dedupe_key=self.op(), payload={'safe':'reference'})
        args.update(kw)
        return self.queue.enqueue(self.admin, self.scope, **args)


class CoreAcceptance(PlatformCase):
    def test_reopen_and_real_subprocess_reads_persisted_sources(self):
        source = self.source(content='持久化完整原文')
        second = self.open_store()
        self.assertEqual(second.get_source(self.admin,self.scope,source['source_id'],1)['content'], '持久化完整原文')
        code = "from seraph_platform import PlatformStore, Session; import sys; s=PlatformStore(sys.argv[1]); print(s.get_source(Session(sys.argv[2]),sys.argv[3],sys.argv[4],1)['content']); s.close()"
        result = subprocess.run([sys.executable,'-c',code,str(self.path),self.admin.principal_id,self.scope,source['source_id']],cwd=ROOT,capture_output=True,text=True,check=True)
        self.assertEqual(result.stdout.strip(), '持久化完整原文')
        self.assertEqual(self.store.db.execute('PRAGMA foreign_key_check').fetchall(), [])
        self.assertEqual(self.store.db.execute('PRAGMA integrity_check').fetchone()[0], 'ok')

    def test_legacy_database_rejected_without_migration(self):
        legacy = self.path.with_name('legacy.db')
        db = sqlite3.connect(legacy); db.execute('CREATE TABLE facts(content TEXT)'); db.execute("INSERT INTO facts VALUES ('retained')"); db.commit(); db.close()
        before = legacy.read_bytes()
        self.code('DATABASE_INCOMPATIBLE',lambda:PlatformStore(legacy))
        self.assertEqual(legacy.read_bytes(), before)

    def test_newer_schema_rejected(self):
        with self.store.transaction(): self.store.db.execute("UPDATE platform_meta SET value='999' WHERE key='schema_version'")
        self.code('SCHEMA_VERSION',lambda:PlatformStore(self.path))

    def test_bootstrap_one_time(self):
        self.code('ALREADY_INITIALIZED',lambda:self.store.bootstrap('Duplicate','Duplicate'))

    def test_operation_replay_and_mismatched_reuse(self):
        result = self.source(operation_id='once')
        counts = self.counts()
        self.assertEqual(result,self.source(operation_id='once'))
        self.assertEqual(counts,self.counts())
        self.code('OPERATION_REUSED',lambda:self.source(operation_id='once',content='different'))
        self.assertEqual(counts,self.counts())

    def test_replay_rechecks_revoked_scope(self):
        opts=dict(system='fixture',external_id='mine',content='x',operation_id='agent-write')
        self.store.record_source(self.agent,self.scope,**opts)
        self.store.set_grants(self.admin,self.agent.principal_id,self.scope,[])
        self.code('NOT_FOUND',lambda:self.store.record_source(self.agent,self.scope,**opts))

    def test_scope_isolation_including_cross_scope_references(self):
        secret=self.store.record_source(self.admin,self.private,system='fixture',external_id='private',content='private fixture',operation_id=self.op())
        self.code('NOT_FOUND',lambda:self.store.get_source(self.agent,self.private,secret['source_id'],1))
        self.code('NOT_FOUND',lambda:self.store.create_assertion(self.agent,self.scope,body={'text':'x'},source_id=secret['source_id'],source_revision=1,operation_id=self.op()))
        hidden=self.store.create_entity(self.admin,self.private,namespace='fixture',external_key='hidden',type_key='host',name='Hidden',operation_id=self.op())
        body={'text':'x','subject_id':hidden['entity_id'],'predicate':'enabled','object_value':{'type':'boolean','value':True}}
        self.code('NOT_FOUND',lambda:self.assertion(body))

    def test_read_only_and_accept_permission(self):
        item=self.assertion()
        self.store.set_grants(self.admin,self.agent.principal_id,self.scope,['read'])
        self.assertEqual(self.store.get_assertion(self.agent,self.scope,item['assertion_id'])['revision'],1)
        self.code('NOT_FOUND',lambda:self.store.record_source(self.agent,self.scope,system='x',external_id='x',content='x',operation_id=self.op()))
        self.code('NOT_FOUND',lambda:self.store.accept(self.agent,self.scope,item['assertion_id'],assertion_revision=1,expected_assertion_revision=1,expected_acceptance_revision=0,reason='not permitted',operation_id=self.op()))

    def test_source_versions_exact_dedupe_and_external_revision_conflict(self):
        first=self.source(external_revision='upstream-v1')
        self.assertEqual(first,self.source(external_revision='upstream-v1'))
        second=self.source(content='second',external_revision='upstream-v2',expected_revision=1)
        self.assertEqual(second['revision'],2)
        self.assertEqual(first,self.source(external_revision='upstream-v1'))
        self.code('SOURCE_VERSION_CONFLICT',lambda:self.source(content='forged',external_revision='upstream-v1'))
        self.code('REVISION_CONFLICT',lambda:self.source(content='new',expected_revision=1))
        self.assertEqual(self.store.get_source(self.admin,self.scope,first['source_id'],1)['content'],'Example source')

    def test_entity_stable_key_revision_and_type_collision(self):
        first=self.entity()
        self.assertEqual(first,self.entity(name='Different alias'))
        self.code('IDENTITY_AMBIGUOUS',lambda:self.entity(type_key='domain'))
        updated=self.store.revise_entity(self.admin,self.scope,first['entity_id'],name='New display name',description='Retained history',expected_revision=1,reason='actual rename',operation_id=self.op())
        self.assertEqual(updated['revision'],2)
        self.assertEqual(self.store.get_entity(self.admin,self.scope,first['entity_id'],1)['name'],'Host')
        self.code('REVISION_CONFLICT',lambda:self.store.revise_entity(self.admin,self.scope,first['entity_id'],name='stale',description='',expected_revision=1,reason='stale',operation_id=self.op()))

    def test_same_name_different_external_key_not_merged(self):
        self.assertNotEqual(self.entity()['entity_id'],self.entity(external_key='host-2')['entity_id'])

    def test_l2_revision_cannot_overwrite_l3_accepted_revision(self):
        item=self.assertion()
        key=item['assertion_id']
        self.store.accept(self.admin,self.scope,key,assertion_revision=1,expected_assertion_revision=1,expected_acceptance_revision=0,reason='manual acceptance fixture',operation_id=self.op())
        source=self.source(content='New observation',expected_revision=1)
        self.store.revise_assertion(self.admin,self.scope,key,body={'text':'New candidate observation'},source_id=source['source_id'],source_revision=2,expected_revision=1,reason='candidate update',operation_id=self.op())
        self.assertEqual(self.store.get_assertion(self.admin,self.scope,key)['body']['text'],'New candidate observation')
        self.assertEqual(self.store.get_accepted(self.admin,self.scope,key)['body']['text'],'A retained observation')
        self.code('REVISION_CONFLICT',lambda:self.store.accept(self.admin,self.scope,key,assertion_revision=2,expected_assertion_revision=1,expected_acceptance_revision=1,reason='stale',operation_id=self.op()))
        self.store.accept(self.admin,self.scope,key,assertion_revision=2,expected_assertion_revision=2,expected_acceptance_revision=1,reason='new version accepted',operation_id=self.op())
        self.assertEqual(self.store.get_accepted(self.admin,self.scope,key)['revision'],2)
        self.store.accept(self.admin,self.scope,key,assertion_revision=2,expected_assertion_revision=2,expected_acceptance_revision=2,reason='contradicted',status='disputed',operation_id=self.op())
        self.code('NOT_FOUND',lambda:self.store.get_accepted(self.admin,self.scope,key))
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM acceptance_history').fetchone()[0],3)

    def test_identity_history_does_not_attach_old_claim_to_new_revision(self):
        old=self.assertion({'text':'Old assertion'})
        s=self.source()
        self.store.revise_assertion(self.admin,self.scope,old['assertion_id'],body={'text':'Corrected assertion'},source_id=s['source_id'],source_revision=1,expected_revision=1,reason='correction',operation_id=self.op())
        self.code('IDENTITY_AMBIGUOUS',lambda:self.assertion({'text':'Old assertion'}))
        other=self.assertion({'text':'Different assertion'})
        self.code('IDENTITY_AMBIGUOUS',lambda:self.store.revise_assertion(self.admin,self.scope,old['assertion_id'],body={'text':'Different assertion'},source_id=s['source_id'],source_revision=1,expected_revision=2,reason='should not collide',operation_id=self.op()))
        self.assertNotEqual(old['assertion_id'],other['assertion_id'])

    def test_typed_properties_and_temporal_intervals(self):
        entity=self.entity()['entity_id']
        base=dict(text='Port setting',subject_id=entity,predicate='port')
        a=self.assertion({**base,'object_value':{'type':'number','value':443}})
        b=self.assertion({**base,'object_value':{'type':'string','value':'443'}})
        self.assertNotEqual(a['assertion_id'],b['assertion_id'])
        self.code('INPUT_INVALID',lambda:self.assertion({**base,'object_value':{'type':'number','value':True}}))
        self.code('INPUT_INVALID',lambda:self.assertion({**base,'object_value':{'type':'number','value':443},'valid_from':'2026-11-30T00:00:00Z','valid_until':'2026-11-29T00:00:00Z'}))
        self.code('INPUT_INVALID',lambda:self.assertion({'text':'x','extra_permission':'admin'}))

    def test_foreign_keys_and_revisions_immutable_in_database(self):
        source=self.source()
        for query,params in [
            ('UPDATE source_revisions SET content=? WHERE source_id=?',('tampered',source['source_id'])),
            ('DELETE FROM source_revisions WHERE source_id=?',(source['source_id'],)),
            ("INSERT INTO entity_keys VALUES (?,?,?,?)",(self.scope,'namespace','missing','nonexistent')),
        ]:
            with self.assertRaises(sqlite3.IntegrityError):
                with self.store.transaction(): self.store.db.execute(query,params)
        self.assertEqual(self.store.get_source(self.admin,self.scope,source['source_id'],1)['content'],'Example source')

    def test_mid_command_failure_rolls_back_business_operation_and_outbox(self):
        before=self.counts()
        original=self.store._event
        def crash(*args):
            original(*args)
            raise RuntimeError('injected after outbox insert')
        with patch.object(self.store,'_event',side_effect=crash):
            with self.assertRaises(RuntimeError): self.source(operation_id='atomic')
        self.assertEqual(self.counts(),before)
        self.source(operation_id='atomic')
        self.assertEqual(self.counts()['sources'],before['sources']+1)

    def test_nested_unit_of_work_rolls_back_all_commands(self):
        before=self.counts()
        with self.assertRaises(RuntimeError):
            with self.store.transaction():
                self.source()
                self.entity()
                self.job()
                raise RuntimeError('abort whole unit')
        self.assertEqual(before,self.counts())

    def test_outbox_pagination(self):
        for i in range(5):self.source(external_id=f'source-{i}')
        first=self.store.events(self.admin,self.scope,limit=2)
        second=self.store.events(self.admin,self.scope,after=first['cursor'],limit=2)
        self.assertTrue(first['has_more'])
        self.assertTrue(set(r['event_id'] for r in first['items']).isdisjoint(r['event_id'] for r in second['items']))
        self.assertEqual(self.store.events(self.admin,self.private)['items'],[])

    def test_concurrent_same_source_entity_assertion_single_identity(self):
        stores=[self.open_store() for _ in range(8)]
        barrier=threading.Barrier(8)
        def submit(pair):
            i,s=pair;barrier.wait()
            source=s.record_source(self.admin,self.scope,system='concurrent',external_id='same',content='same raw text',operation_id=f's-{i}')
            entity=s.create_entity(self.admin,self.scope,namespace='concurrent',external_key='same',type_key='host',name='Host',operation_id=f'e-{i}')
            assertion=s.create_assertion(self.admin,self.scope,body={'text':'Concurrent statement'},source_id=source['source_id'],source_revision=1,operation_id=f'a-{i}')
            return source['source_id'],entity['entity_id'],assertion['assertion_id']
        with ThreadPoolExecutor(max_workers=8) as pool: results=list(pool.map(submit,enumerate(stores)))
        self.assertEqual(len(set(results)),1)
        self.assertEqual(self.counts()['sources'],1)
        self.assertEqual(self.counts()['entities'],1)
        self.assertEqual(self.counts()['assertions'],1)

    def test_concurrent_revision_compare_and_swap_one_winner(self):
        source=self.source()
        stores=[self.open_store(),self.open_store()]
        barrier=threading.Barrier(2)
        def update(pair):
            i,s=pair;barrier.wait()
            try:return s.record_source(self.admin,self.scope,system='fixture',external_id='source-1',content=f'revision-{i}',expected_revision=1,operation_id=f'edit-{i}')
            except PlatformError as e:return e.code
        with ThreadPoolExecutor(max_workers=2) as pool:results=list(pool.map(update,enumerate(stores)))
        self.assertEqual(sum(isinstance(r,dict) for r in results),1)
        self.assertIn('REVISION_CONFLICT',results)
        self.assertEqual(self.store.get_source(self.admin,self.scope,source['source_id'],2)['revision'],2)

    def test_actual_process_exit_does_not_commit_partial_transaction(self):
        code="""from seraph_platform import PlatformStore, Session
import os,sys
s=PlatformStore(sys.argv[1])
with s.transaction():
 s.record_source(Session(sys.argv[2]),sys.argv[3],system='crash',external_id='crash',content='not committed',operation_id='crash')
 os._exit(17)
"""
        before=self.counts()
        run=subprocess.run([sys.executable,'-c',code,str(self.path),self.admin.principal_id,self.scope],cwd=ROOT,capture_output=True,text=True)
        self.assertEqual(run.returncode,17)
        self.assertEqual(self.counts(),before)
        self.assertEqual(self.store.db.execute('PRAGMA integrity_check').fetchone()[0],'ok')

    def test_new_database_permissions_and_migration_checksum(self):
        self.assertEqual(self.path.stat().st_mode & 0o777,0o600)
        with self.store.transaction():self.store.db.execute("UPDATE platform_meta SET value='incorrect' WHERE key='schema_digest'")
        self.code('SCHEMA_VERSION',lambda:PlatformStore(self.path))

    def test_concurrent_initialization_is_single_atomic_schema(self):
        for attempt in range(5):
            path=self.path.with_name(f'first-open-{attempt}.db')
            barrier=threading.Barrier(4)
            def initialize(_):
                barrier.wait()
                s=PlatformStore(path)
                try:
                    return (s.db.execute("SELECT value FROM platform_meta WHERE key='schema_version'").fetchone()[0],
                            s.db.execute('PRAGMA journal_mode').fetchone()[0])
                finally:s.close()
            with ThreadPoolExecutor(max_workers=4) as pool:results=list(pool.map(initialize,range(4)))
            self.assertEqual(results,[(PlatformStore.SCHEMA_VERSION,'wal')]*4)

    def test_reobserving_unchanged_content_preserves_new_observation_time(self):
        first=self.source(observed_at='2026-11-29T00:00:00Z')
        second=self.source(expected_revision=1,observed_at='2026-11-29T01:00:00Z')
        self.assertEqual(second['revision'],2)
        self.assertEqual(self.store.get_source(self.admin,self.scope,first['source_id'],1)['observed_at'],'2026-11-29T00:00:00Z')

    def test_qualifiers_and_polarity_are_part_of_text_identity(self):
        one=self.assertion({'text':'A retained observation','polarity':'positive'})
        two=self.assertion({'text':'A retained observation','polarity':'negative'})
        self.assertNotEqual(one['assertion_id'],two['assertion_id'])

    def test_deferred_revision_pointer_constraint_rolls_back_at_commit(self):
        item=self.assertion();before=self.counts()
        with self.assertRaises(sqlite3.IntegrityError):
            with self.store.transaction():self.store.db.execute('UPDATE assertions SET current_revision=999 WHERE id=?',(item['assertion_id'],))
        self.assertEqual(self.store.get_assertion(self.admin,self.scope,item['assertion_id'])['revision'],1)
        self.assertEqual(self.counts(),before)

    def test_migration_failure_leaves_no_partial_tables(self):
        path=self.path.with_name('migration-failure.db')
        sql=(ROOT/'seraph_platform/schema.sql').read_text()
        with patch.object(Path,'read_text',return_value=sql+'CREATE TABLE broken ('):
            self.code('SCHEMA_VERSION',lambda:PlatformStore(path))
        db=sqlite3.connect(path)
        try:self.assertEqual(db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall(),[])
        finally:db.close()
        recovered=PlatformStore(path)
        recovered.close()


class QueueAcceptance(PlatformCase):
    def test_enqueue_dedup_and_payload_conflict(self):
        first=self.job(dedupe_key='stable')
        self.assertEqual(first['id'],self.job(dedupe_key='stable')['id'])
        self.code('JOB_KEY_REUSED',lambda:self.job(dedupe_key='stable',payload={'other':'input'}))
        self.assertEqual(self.counts()['jobs'],1)

    def test_due_time_kind_filter_and_worker_permissions(self):
        self.job(kind='later',run_after=1100)
        ready=self.job(kind='now')
        self.code('NOT_FOUND',lambda:self.queue.claim(self.agent,self.private))
        self.assertIsNone(self.queue.claim(self.worker,self.scope,kinds=['later']))
        claimed=self.queue.claim(self.worker,self.scope,kinds=['now'])
        self.assertEqual(claimed['id'],ready['id'])
        self.assertEqual(claimed['attempts'],1)
        self.assertEqual(claimed['fencing_token'],1)

    def test_completion_replay_no_double_effect(self):
        job=self.job();leased=self.queue.claim(self.worker,self.scope)
        calls=[]
        def effect():calls.append(1);return {'committed':True}
        first=self.queue.complete(self.worker,self.scope,job['id'],leased['fencing_token'],result={'proposal':'v1'},effect=effect)
        second=self.queue.complete(self.worker,self.scope,job['id'],leased['fencing_token'],result={'proposal':'v1'},effect=effect)
        self.assertEqual(first,second)
        self.assertEqual(calls,[1])
        self.code('COMPLETION_REUSED',lambda:self.queue.complete(self.worker,self.scope,job['id'],1,result={'proposal':'v2'}))

    def test_restart_lease_recovery_rejects_old_worker(self):
        job=self.job();old=self.queue.claim(self.worker,self.scope,lease_seconds=10)
        self.clock.now=1011
        reopened=JobQueue(self.open_store())
        new=reopened.claim(self.other_worker,self.scope,lease_seconds=10)
        self.assertEqual(old['id'],new['id'])
        self.assertEqual(new['fencing_token'],2)
        self.code('STALE_LEASE',lambda:self.queue.complete(self.worker,self.scope,job['id'],1,result='late'))
        completed=reopened.complete(self.other_worker,self.scope,job['id'],2,result='new')
        self.assertEqual(completed['result'],'new')

    def test_expired_lease_cannot_heartbeat_or_complete_before_reclaim(self):
        job=self.job();self.queue.claim(self.worker,self.scope,lease_seconds=1);self.clock.now+=1
        self.code('STALE_LEASE',lambda:self.queue.heartbeat(self.worker,self.scope,job['id'],1))
        self.code('STALE_LEASE',lambda:self.queue.complete(self.worker,self.scope,job['id'],1))

    def test_heartbeat_extends_current_lease(self):
        job=self.job();self.queue.claim(self.worker,self.scope,lease_seconds=10);self.clock.now+=9
        self.queue.heartbeat(self.worker,self.scope,job['id'],1,lease_seconds=10)
        self.clock.now+=2
        self.assertIsNone(self.queue.claim(self.other_worker,self.scope))
        self.assertEqual(self.queue.complete(self.worker,self.scope,job['id'],1,result='done')['state'],'succeeded')

    def test_retry_backoff_and_attempt_budget(self):
        job=self.job(max_attempts=2);self.queue.claim(self.worker,self.scope)
        failed=self.queue.retry(self.worker,self.scope,job['id'],1,error_code='MODEL_TIMEOUT')
        self.assertEqual(failed['state'],'retry_wait')
        self.assertEqual(failed['run_after'],1005)
        self.assertIsNone(self.queue.claim(self.other_worker,self.scope))
        self.clock.now=1005
        second=self.queue.claim(self.other_worker,self.scope)
        self.assertEqual(second['fencing_token'],2)
        final=self.queue.retry(self.other_worker,self.scope,job['id'],2,error_code='MODEL_TIMEOUT')
        self.assertEqual(final['state'],'failed')
        self.clock.now+=10000
        self.assertIsNone(self.queue.claim(self.worker,self.scope))

    def test_exhausted_crash_lease_becomes_failed(self):
        job=self.job(max_attempts=1);self.queue.claim(self.worker,self.scope,lease_seconds=1)
        self.clock.now+=2
        self.assertIsNone(self.queue.claim(self.other_worker,self.scope))
        self.assertEqual(self.queue.get(self.admin,self.scope,job['id'])['state'],'failed')

    def test_version_changes_block_late_effect(self):
        source=self.source()
        job=self.job(input_versions=[{'type':'source','id':source['source_id'],'revision':1}])
        self.queue.claim(self.worker,self.scope)
        self.source(content='new source',expected_revision=1)
        called=[]
        result=self.queue.complete(self.worker,self.scope,job['id'],1,effect=lambda:called.append(1))
        self.assertEqual(result['state'],'superseded')
        self.assertEqual(called,[])

    def test_stale_job_never_claimed_and_cross_scope_input_rejected(self):
        source=self.source();self.source(content='new',expected_revision=1)
        stale=self.job(input_versions=[{'type':'source','id':source['source_id'],'revision':1}])
        self.assertEqual(stale['state'],'superseded')
        self.assertIsNone(self.queue.claim(self.worker,self.scope))
        secret=self.store.record_source(self.admin,self.private,system='fixture',external_id='secret',content='fixture',operation_id=self.op())
        self.code('NOT_FOUND',lambda:self.job(input_versions=[{'type':'source','id':secret['source_id'],'revision':1}]))

    def test_completion_effect_and_outbox_are_atomic(self):
        job=self.job();self.queue.claim(self.worker,self.scope)
        before=self.counts()
        def effect():
            self.source(external_id='effect',operation_id='effect-operation')
            raise RuntimeError('effect failed after domain write')
        with self.assertRaises(RuntimeError):self.queue.complete(self.worker,self.scope,job['id'],1,result={'stable':'input'},effect=effect)
        self.assertEqual(before,self.counts())
        self.assertEqual(self.queue.get(self.admin,self.scope,job['id'])['state'],'running')
        self.queue.complete(self.worker,self.scope,job['id'],1,result={'stable':'input'},effect=lambda:self.source(external_id='effect',operation_id='effect-operation'))
        self.assertEqual(self.counts()['sources'],before['sources']+1)
        self.assertEqual(self.queue.get(self.admin,self.scope,job['id'])['state'],'succeeded')

    def test_outbox_dispatch_retry_and_transactional_delivery(self):
        self.source()
        first=self.queue.dispatch(self.worker,self.scope,consumer='extract.v1',event_types=['source.recorded'])
        self.assertEqual(len(first),1)
        self.assertEqual(self.queue.dispatch(self.other_worker,self.scope,consumer='extract.v1',event_types=['source.recorded']),[])
        self.assertEqual(self.counts()['outbox_deliveries'],1)
        before=self.counts()
        original=self.queue._enqueue
        def broken(*args,**kwargs):original(*args,**kwargs);raise RuntimeError('dispatch interrupted')
        with patch.object(self.queue,'_enqueue',side_effect=broken):
            with self.assertRaises(RuntimeError):self.queue.dispatch(self.worker,self.scope,consumer='other.v1',event_types=['source.recorded'])
        self.assertEqual(before,self.counts())

    def test_cancel_invalidates_running_worker(self):
        job=self.job();self.queue.claim(self.worker,self.scope)
        self.queue.cancel(self.admin,self.scope,job['id'])
        self.code('STALE_LEASE',lambda:self.queue.complete(self.worker,self.scope,job['id'],1))
        self.assertIsNone(self.queue.claim(self.other_worker,self.scope))

    def test_concurrent_claim_only_one_worker_wins(self):
        job=self.job();stores=[self.open_store() for _ in range(8)];barrier=threading.Barrier(8)
        def claim(s):barrier.wait();return JobQueue(s).claim(self.worker,self.scope)
        with ThreadPoolExecutor(max_workers=8) as pool:results=list(pool.map(claim,stores))
        self.assertEqual(sum(r is not None for r in results),1)
        self.assertEqual(next(r['id'] for r in results if r),job['id'])

    def test_revoked_worker_cannot_commit(self):
        job=self.job();self.queue.claim(self.worker,self.scope)
        self.store.set_grants(self.admin,self.worker.principal_id,self.scope,['read'])
        self.code('NOT_FOUND',lambda:self.queue.complete(self.worker,self.scope,job['id'],1,result='not allowed'))

    def test_retry_receipt_is_idempotent_but_different_retry_rejected(self):
        job=self.job();self.queue.claim(self.worker,self.scope)
        result=self.queue.retry(self.worker,self.scope,job['id'],1,error_code='TRANSIENT')
        self.clock.now+=1
        self.assertEqual(self.queue.retry(self.worker,self.scope,job['id'],1,error_code='TRANSIENT'),result)
        self.code('RETRY_REUSED',lambda:self.queue.retry(self.worker,self.scope,job['id'],1,error_code='DIFFERENT'))

    def test_explicit_schedule_dedup_independent_of_clock(self):
        job=self.job(dedupe_key='scheduled',run_after=1100)
        self.clock.now=1100
        self.assertEqual(self.job(dedupe_key='scheduled',run_after=1100)['id'],job['id'])

    def test_worker_process_crash_recovers_only_after_lease_expires(self):
        job=self.job()
        code="""from seraph_platform import PlatformStore,Session,JobQueue
import os,sys
s=PlatformStore(sys.argv[1],clock=lambda:1000.0)
j=JobQueue(s).claim(Session(sys.argv[2]),sys.argv[3],lease_seconds=10)
assert j
os._exit(18)
"""
        run=subprocess.run([sys.executable,'-c',code,str(self.path),self.worker.principal_id,self.scope],cwd=ROOT,capture_output=True,text=True)
        self.assertEqual(run.returncode,18)
        self.assertEqual(self.queue.get(self.admin,self.scope,job['id'])['state'],'running')
        self.assertIsNone(self.queue.claim(self.other_worker,self.scope))
        self.clock.now=1011
        reclaimed=self.queue.claim(self.other_worker,self.scope)
        self.assertEqual(reclaimed['fencing_token'],2)
        self.assertEqual(self.queue.complete(self.other_worker,self.scope,job['id'],2,result='recovered')['state'],'succeeded')

    def test_l3_event_remains_current_when_only_l2_candidate_advances(self):
        item=self.assertion();key=item['assertion_id']
        self.store.accept(self.admin,self.scope,key,assertion_revision=1,expected_assertion_revision=1,expected_acceptance_revision=0,reason='accepted fixture',operation_id=self.op())
        source=self.source()
        self.store.revise_assertion(self.admin,self.scope,key,body={'text':'New unaccepted candidate'},source_id=source['source_id'],source_revision=1,expected_revision=1,reason='candidate only',operation_id=self.op())
        delivered=self.queue.dispatch(self.worker,self.scope,consumer='sync-l3.v1',event_types=['acceptance.changed'])
        self.assertEqual(len(delivered),1)
        self.assertEqual(delivered[0]['state'],'queued')
        leased=self.queue.claim(self.worker,self.scope)
        self.assertEqual(leased['input_versions'],[{'type':'acceptance','id':key,'revision':1}])
        result=self.queue.complete(self.worker,self.scope,leased['id'],leased['fencing_token'],result='L3 v1 remains valid')
        self.assertEqual(result['state'],'succeeded')

    def test_lease_expiry_during_effect_rolls_back_domain_and_completion(self):
        job=self.job();self.queue.claim(self.worker,self.scope,lease_seconds=2)
        before=self.counts()
        def late():
            self.source(external_id='late-effect')
            self.clock.now+=3
            return 'too late'
        self.code('STALE_LEASE',lambda:self.queue.complete(self.worker,self.scope,job['id'],1,effect=late))
        self.assertEqual(self.counts(),before)
        recovered=self.queue.claim(self.other_worker,self.scope)
        self.assertEqual(recovered['fencing_token'],2)


if __name__ == '__main__':unittest.main()
