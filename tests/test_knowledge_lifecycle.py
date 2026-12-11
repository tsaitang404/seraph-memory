"""Withdrawal is a transaction and a recall fence, not physical forgetting."""
import unittest
from unittest.mock import patch
import test_knowledge_views as fixtures
import test_vector_index as vectors
from seraph_platform import PlatformError
from seraph_platform.knowledge_lifecycle import KnowledgeLifecycle
from seraph_platform.queue import JobQueue
from seraph_platform.retrieval import Retrieval


class WithdrawalTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.KnowledgeViewsTests();self.f.setUp();self.addCleanup(self.f.tearDown)
        self.life=KnowledgeLifecycle(self.f.store)
    def preview(self):return self.life.preview(self.f.owner,self.f.scope,assertion_id=self.f.claim)
    def apply(self,plan=None,operation='withdraw'):
        p=plan or self.preview()
        return self.life.apply(self.f.owner,self.f.scope,assertion_id=self.f.claim,
            expected_assertion_revision=p['assertion_revision'],expected_acceptance_revision=p['acceptance_revision'],
            plan_digest=p['plan_digest'],reason='Evidence withdrawn after human review',operation_id=operation)
    def test_preview_is_read_only_and_has_no_body(self):
        before=self.f.store.db.total_changes;p=self.preview()
        self.assertEqual(self.f.store.db.total_changes,before)
        self.assertNotIn(self.f.body['text'],str(p));self.assertFalse(p['physical_deletion_performed'])
    def test_withdraws_both_layers_preserves_old_acceptance_and_history(self):
        f=self.f;f.accept();f.edit();p=self.preview();r=self.apply(p)
        self.assertTrue(r['current_state_is_retracted']);self.assertEqual(r['current']['accepted_revision'],1)
        self.assertEqual(r['current']['assertion_revision'],2)
        for layer in ('L2','L3'):
            self.assertEqual(Retrieval(f.store).search(f.owner,f.scope,query='Host',layer=layer)['total'],0)
        for candidates in (True,False):self.assertEqual(f.views.graph(f.owner,f.scope,include_candidates=candidates)['edges'],[])
        self.assertEqual(len(f.views.detail(f.owner,f.scope,assertion_id=f.claim)['acceptance_history']),2)
        self.assertEqual(f.store.get_assertion(f.owner,f.scope,f.claim,1)['body']['text'],f.body['text'])
        self.assertEqual(self.apply(p),r)
    def test_stale_preview_and_permissions(self):
        p=self.preview();self.f.accept()
        with self.assertRaises(PlatformError) as e:self.apply(p)
        self.assertEqual(e.exception.code,'REVISION_CONFLICT')
        with self.assertRaises(PlatformError):self.life.preview(self.f.agent,self.f.scope,assertion_id=self.f.claim)
    def test_held_migration_requires_existing_review(self):
        with patch('seraph_platform.knowledge_views.KnowledgeViews._held',return_value=True):
            with self.assertRaises(PlatformError) as e:self.preview()
        self.assertEqual(e.exception.code,'MIGRATION_REVIEW_REQUIRED')
    def test_jobs_are_fenced_without_cancelling_shared_source_work(self):
        f=self.f;q=JobQueue(f.store)
        from seraph_platform.models import ModelConfiguration
        from seraph_platform.extraction import Extraction
        from test_model_transport import configuration
        ModelConfiguration(f.store).configure(f.owner,f.scope,values=configuration(),expected_revision=0,
            reason='Synthetic shared-source task',operation_id='shared-source-model')
        job=q.enqueue(f.owner,f.scope,kind='knowledge.embed',dedupe_key='direct',payload={'assertion_id':f.claim})
        other=Extraction(f.store).enqueue(f.owner,f.scope,source_id=f.source['source_id'],source_revision=1,model_revision=1)
        self.assertEqual(q.get(f.owner,f.scope,other['id'])['state'],'queued')
        p=self.preview();r=self.apply(p)
        self.assertEqual(r['receipt']['derived_jobs_superseded'],1)
        self.assertEqual(q.get(f.owner,f.scope,job['id'])['state'],'superseded')
        self.assertEqual(q.get(f.owner,f.scope,other['id'])['state'],'queued')
        late=q.enqueue(f.owner,f.scope,kind='knowledge.embed',dedupe_key='late',payload={'assertion_id':f.claim})
        self.assertEqual(late['state'],'superseded')
    def test_running_job_loses_lease_and_cannot_apply_effect(self):
        f=self.f;q=JobQueue(f.store)
        job=q.enqueue(f.owner,f.scope,kind='knowledge.verify',dedupe_key='running',payload={'assertion_id':f.claim})
        lease=q.claim(f.owner,f.scope,job_id=job['id'])
        self.apply();effects=[]
        with self.assertRaises(PlatformError) as e:
            q.complete(f.owner,f.scope,job['id'],lease['fencing_token'],result={},effect=lambda:effects.append('unsafe'))
        self.assertEqual(e.exception.code,'STALE_LEASE');self.assertEqual(effects,[])
    def test_duplicate_new_operation_does_not_add_history(self):
        self.apply()
        with self.assertRaises(PlatformError) as e:self.apply(operation='duplicate')
        self.assertEqual(e.exception.code,'KNOWLEDGE_ALREADY_RETRACTED')
        self.assertEqual(self.f.store.db.execute('SELECT count(*) FROM acceptance_history').fetchone()[0],1)
    def test_invalid_operation_id_is_domain_error(self):
        with self.assertRaises(PlatformError):self.apply(operation=None)
    def test_failed_effect_rolls_back_entire_withdrawal(self):
        f=self.f;f.accept();p=self.preview()
        with patch('seraph_platform.knowledge_lifecycle.supersede_jobs',side_effect=RuntimeError('Synthetic failure')):
            with self.assertRaises(RuntimeError):self.apply(p)
        self.assertEqual(f.store.get_accepted(f.owner,f.scope,f.claim)['revision'],1)
        self.assertEqual(f.store.db.execute('SELECT count(*) FROM acceptance_history').fetchone()[0],1)
    def test_receipt_replay_reports_current_state_after_explicit_reacceptance(self):
        f=self.f;p=self.preview();self.apply(p)
        f.store.accept(f.owner,f.scope,f.claim,assertion_revision=1,expected_assertion_revision=1,
            expected_acceptance_revision=1,reason='Explicit new human review',operation_id='reaccept')
        r=self.apply(p);self.assertFalse(r['current_state_is_retracted'])
        self.assertEqual(r['receipt']['acceptance']['status'],'retracted')


class WithdrawalVectorTests(unittest.TestCase):
    def setUp(self):
        self.f=vectors.VectorTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
    def withdraw(self):
        f=self.f
        f.store.accept(f.admin,f.scope,f.dog['assertion_id'],assertion_revision=1,expected_assertion_revision=1,
            expected_acceptance_revision=0,status='retracted',reason='Synthetic withdrawal',operation_id='withdraw')
    def test_no_embedding_for_withdrawn_body(self):
        self.withdraw()
        with self.assertRaises(PlatformError) as e:self.f.build()
        self.assertEqual(e.exception.code,'KNOWLEDGE_RETRACTED');self.assertEqual(self.f.transport.calls,0)
    def test_in_flight_response_cannot_commit(self):
        self.f.transport.hook=self.withdraw
        with self.assertRaises(PlatformError):self.f.build()
        self.assertEqual(self.f.transport.calls,1)
        self.assertEqual(self.f.store.db.execute('SELECT count(*) FROM assertion_vectors').fetchone()[0],0)
