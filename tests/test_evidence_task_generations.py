"""Evidence changes fence current leases and schedule one new exact-context task."""
from test_schema_fixture import assert_current_schema
from contextlib import closing,nullcontext
from pathlib import Path
import json,sqlite3,unittest
from unittest.mock import patch
import test_extraction as fixtures
from seraph_platform import PlatformStore,PlatformError
from seraph_platform.evidence_contributions import EvidenceContributions
from seraph_platform.evidence_withdrawals import EvidenceWithdrawals
from seraph_platform.evidence_tasks import epoch,inputs_current
from seraph_platform.queue import JobQueue
from seraph_platform.review import KnowledgeReview
from seraph_platform.worker import PipelineWorker
from test_schema_fixture import without_evidence_tasks_schema,pre_v101_extraction_fixture


class Embedding:
    def __init__(self):self.calls=0;self.fail=False;self.hook=None
    def embedding(self,values,*,texts):
        self.calls+=1
        if self.hook:self.hook()
        if self.fail:raise PlatformError('MODEL_SCHEMA_INVALID','Synthetic permanent failure')
        return [[1.,0.] for _ in texts]


class EvidenceTaskTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.ExtractionTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        f=self.f
        historical=self._testMethodName in ('test_core59_index_migration_preserves_data_and_missing_index_is_not_silently_repaired','test_partial_core60_migration_rolls_back_index_and_metadata')
        with pre_v101_extraction_fixture() if historical else nullcontext():
            f.enqueue();done=f.process()
        self.key=done['result']['ingested'][0]['assertion_id']
        self.body=f.store.get_assertion(f.admin,f.scope,self.key)['body'];self.transport=Embedding();self.worker=PipelineWorker(f.store,transport=self.transport);self.queue=JobQueue(f.store)
    def jobs(self,kind):
        return [self.queue._decode(r) for r in self.f.store.db.execute('SELECT * FROM jobs WHERE kind=? ORDER BY rowid',(kind,))]
    def extra(self,op='extra',body=None):
        f=self.f;source=f.store.record_source(f.admin,f.scope,system='fixture',external_id=op,content='Synthetic independent support '+op,operation_id=op+'-source')
        f.store.create_assertion(f.admin,f.scope,body=body or self.body,source_id=source['source_id'],source_revision=1,operation_id=op+'-evidence')
        return source
    def pending(self):
        f=self.f;return KnowledgeReview(f.store).feedback(f.admin,f.scope,self.key,assertion_revision=1,kind='uncertain',reason='Synthetic pending check',operation_id='pending')
    def test_failed_embedding_recovers_after_new_support_without_resetting_old_attempt(self):
        f=self.f;self.worker.dispatch(f.agent,f.scope);self.transport.fail=True
        self.assertEqual(self.worker.vectors.run_one(f.agent,f.scope)['state'],'failed');old=self.jobs('knowledge.embed')[0]
        self.extra();self.worker.dispatch(f.agent,f.scope);self.transport.fail=False
        new=self.jobs('knowledge.embed')[-1];self.assertNotEqual(old['id'],new['id']);self.assertGreater(new['payload']['evidence_epoch'],old['payload']['evidence_epoch'])
        self.assertEqual(self.worker.vectors.run_one(f.agent,f.scope)['state'],'succeeded')
        self.assertEqual(self.queue.get(f.admin,f.scope,old['id']),old);self.assertEqual(self.transport.calls,2)
        self.assertEqual(f.store.db.execute('SELECT count(*) FROM assertion_vectors').fetchone()[0],1)
        for _ in range(2):self.worker.dispatch(f.agent,f.scope)
        self.assertEqual(len(self.jobs('knowledge.embed')),2);self.assertEqual(self.worker.vectors.run_one(f.agent,f.scope),{'state':'idle'})
    def test_duplicate_contribution_to_active_edge_does_not_reschedule_or_increase_sources(self):
        f=self.f;self.worker.dispatch(f.agent,f.scope);before=self.jobs('knowledge.embed')
        f.store.create_assertion(f.admin,f.scope,body=self.body,source_id=f.source['source_id'],source_revision=1,operation_id='duplicate-support')
        self.worker.dispatch(f.agent,f.scope);self.assertEqual(self.jobs('knowledge.embed'),before)
        self.assertEqual(len(f.store.get_assertion(f.admin,f.scope,self.key)['evidence']),1)
    def test_evidence_change_fences_running_verify_and_requeues_same_review_once(self):
        f=self.f;pending=self.pending();old=self.queue.claim(f.agent,f.scope,job_id=pending['verification_job_id'])
        self.extra();new=self.jobs('knowledge.verify')[-1];retained=self.queue.get(f.admin,f.scope,old['id'])
        self.assertEqual(retained['state'],'superseded');self.assertGreater(retained['fencing_token'],old['fencing_token'])
        self.assertNotEqual(new['id'],old['id']);self.assertEqual(new['payload']['review_revision'],old['payload']['review_revision'])
        self.assertGreater(new['payload']['evidence_epoch'],old['payload']['evidence_epoch'])
        effect=[]
        with self.assertRaises(PlatformError):self.queue.complete(f.agent,f.scope,old['id'],old['fencing_token'],effect=lambda:effect.append(True))
        self.assertEqual(effect,[])
        f.store.create_assertion(f.admin,f.scope,body=self.body,source_id=f.source['source_id'],source_revision=1,operation_id='same-edge')
        self.assertEqual(len(self.jobs('knowledge.verify')),2)
    def test_completed_pending_check_is_preserved_and_new_evidence_gets_fresh_task(self):
        f=self.f;pending=self.pending();job=self.queue.claim(f.agent,f.scope,job_id=pending['verification_job_id'])
        old=self.queue.complete(f.agent,f.scope,job['id'],job['fencing_token'],result={'synthetic':'incomplete inspection'})
        self.extra();jobs=self.jobs('knowledge.verify');self.assertEqual(len(jobs),2)
        self.assertEqual(self.queue.get(f.admin,f.scope,old['id']),old);self.assertEqual(jobs[-1]['state'],'queued')
        self.assertEqual(KnowledgeReview(f.store).get(f.admin,f.scope,self.key)['status'],'needs_review')
    def test_withdrawal_during_embedding_never_commits_stale_vector(self):
        f=self.f;self.worker.dispatch(f.agent,f.scope)
        c=EvidenceContributions(f.store).get(f.admin,f.scope,self.key,assertion_revision=1)['items'][0]['contribution_id']
        api=EvidenceWithdrawals(f.store);plan=api.preview(f.admin,f.scope,contribution_id=c)
        self.transport.hook=lambda:api.apply(f.admin,f.scope,contribution_id=c,preview_digest=plan['preview_digest'],reason='Synthetic changed support',operation_id='withdraw-in-flight',confirm_withdraw=True)
        with self.assertRaises(PlatformError) as error:self.worker.vectors.run_one(f.agent,f.scope)
        self.assertEqual(error.exception.code,'STALE_LEASE');self.assertEqual(self.jobs('knowledge.embed')[0]['state'],'superseded')
        self.assertEqual(f.store.db.execute('SELECT count(*) FROM assertion_vectors').fetchone()[0],0)
        verify=self.jobs('knowledge.verify')[-1]
        self.assertEqual(verify['payload']['evidence_epoch'],epoch(f.store,f.scope,self.key,1));self.assertTrue(self.queue._input_current(f.scope,verify['kind'],verify['payload'],verify['input_versions']))
    def test_current_L2_evidence_does_not_fence_accepted_historical_L3_embedding(self):
        f=self.f;f.store.accept(f.admin,f.scope,self.key,assertion_revision=1,expected_assertion_revision=1,expected_acceptance_revision=0,reason='Synthetic accepted version',operation_id='accepted')
        newer={'text':'Independent changed knowledge'}
        f.store.revise_assertion(f.admin,f.scope,self.key,body=newer,source_id=f.source['source_id'],source_revision=1,expected_revision=1,reason='Synthetic L2 revision',operation_id='newer')
        with f.store.transaction():
            historical=self.worker._embed(f.scope,self.key,1,1);current=self.worker._embed(f.scope,self.key,1)
        old=self.queue.claim(f.agent,f.scope,job_id=historical['id']);self.extra('revision-two',f.store.get_assertion(f.admin,f.scope,self.key)['body'])
        self.assertEqual(self.queue.get(f.admin,f.scope,old['id'])['state'],'running')
        self.assertEqual(self.queue.get(f.admin,f.scope,current['id'])['state'],'superseded')
        with f.store.transaction():self.assertEqual(self.worker._embed(f.scope,self.key,1,1)['id'],old['id'])
    def test_event_failure_rolls_back_evidence_epoch_fence_queue_and_receipt(self):
        f=self.f;pending=self.pending();old=self.queue.claim(f.agent,f.scope,job_id=pending['verification_job_id'])
        source=f.store.record_source(f.admin,f.scope,system='fixture',external_id='rollback',content='Synthetic rollback',operation_id='rollback-source')
        before=epoch(f.store,f.scope,self.key,1)
        with patch('seraph_platform.evidence_tasks.verify_pending',side_effect=RuntimeError('Synthetic late queue failure')):
            with self.assertRaises(RuntimeError):f.store.create_assertion(f.admin,f.scope,body=self.body,source_id=source['source_id'],source_revision=1,operation_id='rollback-evidence')
        self.assertEqual(self.queue.get(f.admin,f.scope,old['id']),old);self.assertEqual(epoch(f.store,f.scope,self.key,1),before)
        self.assertEqual(len(self.jobs('knowledge.verify')),1);self.assertFalse(f.store.db.execute("SELECT 1 FROM operations WHERE operation_id='rollback-evidence'").fetchone())
        self.assertEqual(len(f.store.get_assertion(f.admin,f.scope,self.key)['evidence']),1)
    def test_reverification_queue_does_not_require_model_configuration_or_provider_call(self):
        f=self.f;self.pending()
        with f.store.transaction():f.store.db.execute('DELETE FROM model_configuration_heads')
        self.extra();self.assertEqual(len(self.jobs('knowledge.verify')),2);self.assertEqual(f.transport.calls,1);self.assertEqual(self.transport.calls,0)
        self.assertEqual(self.worker.dispatch(f.agent,f.scope)['reason'],'MODEL_UNCONFIGURED')
    def test_invalid_or_stale_epoch_is_not_admitted_as_current(self):
        f=self.f;value=epoch(f.store,f.scope,self.key,1)
        for invalid in (True,-1,2**63,'0',value+100):
            payload={'assertion_id':self.key,'assertion_revision':1,'evidence_epoch':invalid}
            self.assertFalse(inputs_current(f.store,f.scope,'knowledge.verify',payload))
        self.assertFalse(inputs_current(f.store,f.scope,'knowledge.embed',{'assertion_id':self.key,'assertion_revision':0,'expected_assertion_revision':1,'evidence_epoch':value}))
    def test_epoch_lookup_uses_revision_index_and_keeps_scopes_and_revisions_separate(self):
        f=self.f;self.assertGreater(epoch(f.store,f.scope,self.key,1),0)
        self.assertEqual(epoch(f.store,'unrelated',self.key,1),0);self.assertEqual(epoch(f.store,f.scope,self.key,2),0)
        plan=[r['detail'] for r in f.store.db.execute("""EXPLAIN QUERY PLAN SELECT max(sequence) FROM outbox WHERE scope_id=? AND aggregate_id=? AND aggregate_revision=?
            AND aggregate_type='assertion' AND event_type IN ('evidence.attached','evidence.contribution_withdrawn')""",(f.scope,self.key,1))]
        self.assertTrue(any('evidence_task_epoch' in s and 'aggregate_revision=?' in s for s in plan),plan)
    def test_reactivated_physical_edge_schedules_new_cached_embedding_without_model_call(self):
        f=self.f;self.worker.dispatch(f.agent,f.scope);self.worker.vectors.run_one(f.agent,f.scope)
        self.assertEqual(self.transport.calls,1)
        c=EvidenceContributions(f.store).get(f.admin,f.scope,self.key,assertion_revision=1)['items'][0]['contribution_id']
        api=EvidenceWithdrawals(f.store);plan=api.preview(f.admin,f.scope,contribution_id=c)
        api.apply(f.admin,f.scope,contribution_id=c,preview_digest=plan['preview_digest'],reason='Synthetic pause',operation_id='pause',confirm_withdraw=True)
        f.store.create_assertion(f.admin,f.scope,body=self.body,source_id=f.source['source_id'],source_revision=1,operation_id='reactivate')
        self.worker.dispatch(f.agent,f.scope);self.assertEqual(self.worker.vectors.run_one(f.agent,f.scope)['state'],'succeeded')
        self.assertEqual(len(self.jobs('knowledge.embed')),2);self.assertEqual(self.transport.calls,1)
        self.assertEqual(f.store.db.execute('SELECT count(*) FROM assertion_evidence').fetchone()[0],1)
        self.assertEqual(KnowledgeReview(f.store).get(f.admin,f.scope,self.key)['status'],'needs_review')

    def test_withdrawal_late_failure_restores_old_lease_epoch_and_queue(self):
        f=self.f;f.store.accept(f.admin,f.scope,self.key,assertion_revision=1,expected_assertion_revision=1,expected_acceptance_revision=0,reason='Synthetic acceptance',operation_id='accepted')
        pending=self.pending();old=self.queue.claim(f.agent,f.scope,job_id=pending['verification_job_id'])
        c=EvidenceContributions(f.store).get(f.admin,f.scope,self.key,assertion_revision=1)['items'][0]['contribution_id']
        api=EvidenceWithdrawals(f.store);plan=api.preview(f.admin,f.scope,contribution_id=c);before=epoch(f.store,f.scope,self.key,1)
        def fail(*a,**kw):
            self.assertEqual(len(self.jobs('knowledge.verify')),2)
            self.assertEqual(self.queue.get(f.admin,f.scope,old['id'])['state'],'superseded')
            raise RuntimeError('Synthetic late dispute failure')
        args=dict(contribution_id=c,preview_digest=plan['preview_digest'],reason='Synthetic late rollback',operation_id='late-rollback',confirm_withdraw=True)
        with patch.object(f.store,'accept',side_effect=fail):
            with self.assertRaises(RuntimeError):api.apply(f.admin,f.scope,**args)
        self.assertEqual(self.queue.get(f.admin,f.scope,old['id']),old);self.assertEqual(epoch(f.store,f.scope,self.key,1),before)
        self.assertEqual(len(self.jobs('knowledge.verify')),1);self.assertEqual(f.store.db.execute('SELECT count(*) FROM evidence_contribution_withdrawals').fetchone()[0],0)
        self.assertTrue(api.apply(f.admin,f.scope,**args)['withdrawn'])

    def test_evidence_event_outside_transaction_does_not_leave_a_partial_epoch(self):
        f=self.f;before=f.store.db.execute('SELECT count(*) FROM outbox').fetchone()[0]
        with self.assertRaises(RuntimeError):f.store._event(f.scope,'assertion',self.key,1,'evidence.attached','invalid-call')
        self.assertEqual(f.store.db.execute('SELECT count(*) FROM outbox').fetchone()[0],before)

    def test_partial_core60_migration_rolls_back_index_and_metadata(self):
        f=self.f;path=f.store.path.parent/'failed60.db'
        with closing(sqlite3.connect(path)) as db:
            f.store.db.backup(db);without_evidence_tasks_schema(db);db.execute("UPDATE platform_meta SET value='59' WHERE key='schema_version'");db.commit()
        def snapshot():
            with closing(sqlite3.connect(path)) as db:return list(db.execute('SELECT type,name,sql FROM sqlite_master ORDER BY type,name')),list(db.execute('SELECT * FROM platform_meta ORDER BY key'))
        before=snapshot();read=Path.read_text
        def broken(p,*a,**kw):return read(p,*a,**kw)+'\nCREATE TABLE unfinished(' if p.name=='migration_v60.sql' else read(p,*a,**kw)
        with patch.object(Path,'read_text',broken):
            with self.assertRaises(PlatformError):PlatformStore(path)
        self.assertEqual(snapshot(),before)

    def test_bound_terminal_evidence_change_can_reconcile_pending_report_without_resubmission(self):
        from seraph_platform.verification_consumer import VerificationConsumer
        from seraph_platform.verification import Verification
        from seraph_platform.client import ClientError
        f=self.f;pending=self.pending();job=self.queue.claim(f.agent,f.scope,job_id=pending['verification_job_id']);self.extra()
        calls=[]
        class Client:
            def call(inner,name,args):
                calls.append(name);self.assertEqual(name,'verification_evidence_status')
                return Verification(f.store).evidence_status(f.agent,f.scope,args['job_id'])
        consumer=VerificationConsumer(Client(),lambda *a:None)
        consumer._pending={'job_id':job['id'],'fencing_token':job['fencing_token'],'outcome':'uncertain','confidence':.1,
            'evidence':[{'source_id':f.source['source_id'],'source_revision':1}],'reason':'Synthetic pending report','apply_assessment':False}
        self.assertEqual(consumer.reconcile_evidence_change()['state'],'superseded')
        self.assertEqual(consumer.pending_status(),{'state':'no_pending_report'});self.assertEqual(calls,['verification_evidence_status'])
        self.assertEqual(f.store.db.execute("SELECT count(*) FROM jobs WHERE kind='knowledge.adjudicate'").fetchone()[0],0)

    def test_evidence_reconciliation_does_not_guess_from_incomplete_or_successful_proof(self):
        from seraph_platform.verification_consumer import VerificationConsumer
        from seraph_platform.verification import Verification
        f=self.f;pending=self.pending();job=self.queue.claim(f.agent,f.scope,job_id=pending['verification_job_id']);self.extra()
        status=Verification(f.store).evidence_status(f.agent,f.scope,job['id']);proof={**status['job'],'evidence_binding':status['evidence_binding']}
        changes=[lambda p:{**p,'id':'other'},lambda p:{**p,'state':'succeeded'},lambda p:{**p,'result':{}},lambda p:{**p,'kind':'knowledge.adjudicate'},
            lambda p:{**p,'fencing_token':True},lambda p:{**p,'lease_until':10},lambda p:{**p,'evidence_binding':None},
            lambda p:{**p,'evidence_binding':{**p['evidence_binding'],'current_epoch':p['evidence_binding']['bound_epoch']}},
            lambda p:{**p,'payload':{**p['payload'],'evidence_epoch':False}}]
        for change in changes:
            class Client:
                def call(inner,name,args):
                    altered=change(proof)
                    return {'schema':'seraph.verification-evidence-status/1','read_only':True,'job':{k:v for k,v in altered.items() if k!='evidence_binding'},'evidence_binding':altered.get('evidence_binding')}
            consumer=VerificationConsumer(Client(),lambda *a:None);consumer._pending={'job_id':job['id'],'fencing_token':job['fencing_token']}
            self.assertEqual(consumer.reconcile_evidence_change()['state'],'unconfirmed')
            self.assertEqual(consumer.pending_status()['state'],'report_retry_required')

    def test_active_task_fence_uses_assertion_index_with_unrelated_work_present(self):
        f=self.f;pending=self.pending();job=self.queue.claim(f.agent,f.scope,job_id=pending['verification_job_id'])
        with f.store.transaction():
            for i in range(500):self.queue._enqueue(f.scope,kind='knowledge.verify',dedupe_key=f'unrelated-{i}',payload={'assertion_id':f'unrelated-{i}','assertion_revision':1},input_versions=[])
        statements=[];f.store.db.set_trace_callback(statements.append)
        try:self.extra('indexed-fence')
        finally:f.store.db.set_trace_callback(None)
        update=next(s for s in statements if "UPDATE jobs SET state='superseded',fencing_token=fencing_token+1" in s)
        plan=[r['detail'] for r in f.store.db.execute('EXPLAIN QUERY PLAN '+update)]
        self.assertTrue(any('evidence_task_targets' in s and '<expr>=?' in s for s in plan),plan)
        self.assertEqual(f.store.db.execute("SELECT count(*) FROM jobs WHERE dedupe_key LIKE 'unrelated-%' AND state='queued'").fetchone()[0],500)
        self.assertEqual(self.queue.get(f.admin,f.scope,job['id'])['state'],'superseded')

    def test_old_opaque_payloads_return_unbound_read_only_status_without_guessing(self):
        from seraph_platform.verification import Verification
        f=self.f;api=Verification(f.store)
        from seraph_platform.evidence_confirmation import inputs_current
        for i,payload in enumerate((None,42,'evidence_epoch',[])):
            self.assertTrue(inputs_current(f.store,f.scope,payload))  # Not a confirmation-bound task.
            job=self.queue.enqueue(f.admin,f.scope,kind='knowledge.verify',dedupe_key=f'opaque-{i}',payload=payload)
            before=f.store.db.total_changes;status=api.evidence_status(f.admin,f.scope,job['id'])
            self.assertTrue(status['read_only']);self.assertIsNone(status['evidence_binding']);self.assertEqual(status['job']['payload'],payload)
            self.assertEqual(f.store.db.total_changes,before)

    def test_core59_index_migration_preserves_data_and_missing_index_is_not_silently_repaired(self):
        f=self.f;path=f.store.path.parent/'old59.db'
        with closing(sqlite3.connect(path)) as db:
            f.store.db.backup(db);without_evidence_tasks_schema(db);db.execute("UPDATE platform_meta SET value='59' WHERE key='schema_version'");db.commit()
            tables=[r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' AND name!='platform_meta'")]
            before={n:sorted(repr(tuple(r)) for r in db.execute('SELECT * FROM "'+n+'"')) for n in tables}
        inode=path.stat().st_ino
        with closing(PlatformStore(path)) as upgraded:
            assert_current_schema(self,upgraded);self.assertEqual(path.stat().st_ino,inode)
            self.assertEqual({n:sorted(repr(tuple(r)) for r in upgraded.db.execute('SELECT * FROM "'+n+'"')) for n in tables},before)
            self.assertEqual(upgraded.db.execute('PRAGMA foreign_key_check').fetchall(),[])
        with closing(sqlite3.connect(path)) as db:db.execute('DROP INDEX evidence_task_epoch');db.commit()
        with self.assertRaises(PlatformError) as error:PlatformStore(path)
        self.assertEqual(error.exception.code,'SCHEMA_VERSION')
