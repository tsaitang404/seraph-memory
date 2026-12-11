"""Task-derived confidence expires into one exact-context inspection, never manual score takeover."""
import unittest
from unittest.mock import patch
from seraph_platform import PlatformError
from seraph_platform.core import encode
from seraph_platform.review import KnowledgeReview
from seraph_platform.verification import Verification
from seraph_platform.automation import AutomationPolicy
from seraph_platform.automatic_review_binding import inspect
from seraph_platform.queue import JobQueue
import test_endpoint_review_dependencies as fixtures


class EndpointReviewLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.h=fixtures.EndpointReviewDependencyTests();self.addCleanup(self.h.doCleanups);self.h.setUp()
        self.f=self.h.f;self.store=self.h.store;self.aid=self.h.aid;self.api=KnowledgeReview(self.store)
        self.verification=Verification(self.store);self.queue=JobQueue(self.store)

    def automated(self):
        pending=self.api.feedback(self.f.admin,self.f.scope,self.aid,assertion_revision=2,kind='uncertain',
            reason='Synthetic independent check',operation_id='lifecycle-pending')
        job=self.queue.claim(self.f.admin,self.f.scope,job_id=pending['verification_job_id'])
        refs=self.store.get_assertion(self.f.admin,self.f.scope,self.aid)['evidence']
        result=self.verification.report(self.f.admin,self.f.scope,job['id'],job['fencing_token'],outcome='verified',confidence=1,
            evidence=refs,reason='Synthetic task-derived assessment',apply_assessment=True)
        self.assertEqual(result['state'],'succeeded');return result

    def state(self,version=None):
        return self.api.get(self.f.admin,self.f.scope,self.aid,assertion_revision=version)

    def test_native_completed_task_proves_assessment_without_trusting_names(self):
        job=self.automated();row=self.store.db.execute('SELECT * FROM review_revisions WHERE assertion_id=? ORDER BY revision DESC LIMIT 1',(self.aid,)).fetchone()
        with self.store.transaction(read_only=True):proof=inspect(self.store,self.f.scope,row)
        self.assertEqual(proof['job_id'],job['id']);self.assertEqual(proof['review_revision'],self.state()['review_revision'])

    def test_revoked_approval_clears_automatic_score_and_enqueues_one_current_check(self):
        job=self.automated();original=self.state();self.h.revoke();result=self.h.promotion.apply(self.f.admin,self.f.scope,self.aid)
        state=self.state();self.assertEqual(state['status'],'needs_review');self.assertIsNone(state['confidence'])
        item=result['endpoint_revalidation']['items'][0];self.assertEqual(item['reason'],'CURRENT_VERIFY')
        check=self.queue.get(self.f.admin,self.f.scope,item['job_id']);self.assertEqual(check['state'],'queued')
        self.assertNotEqual(check['id'],job['id']);self.assertEqual(check['payload']['review_revision'],state['review_revision'])
        history=self.store.db.execute('SELECT confidence FROM review_revisions WHERE assertion_id=? AND revision=?',(self.aid,original['review_revision'])).fetchone()
        self.assertEqual(history[0],1);self.assertEqual(result['report']['review_revision'],state['review_revision'])
        again=self.h.promotion.apply(self.f.admin,self.f.scope,self.aid)
        self.assertEqual(again['endpoint_revalidation']['items'][0]['job_id'],check['id']);self.assertEqual(self.state(),state)

    def test_direct_manual_assessment_is_retained(self):
        original=self.state();self.h.revoke();result=self.h.promotion.apply(self.f.admin,self.f.scope,self.aid)
        self.assertNotIn('endpoint_revalidation',result);self.assertEqual(self.state(),original)

    def test_later_manual_assessment_overrides_automatic_attribution(self):
        self.automated();refs=self.store.get_assertion(self.f.admin,self.f.scope,self.aid)['evidence']
        self.api.assess(self.f.admin,self.f.scope,self.aid,assertion_revision=2,expected_review_revision=self.state()['review_revision'],
            status='verified',confidence=.99,evidence=refs,reason='Synthetic explicit manual confirmation',operation_id='manual-after-task')
        original=self.state();self.h.revoke();self.h.promotion.apply(self.f.admin,self.f.scope,self.aid)
        self.assertEqual(self.state(),original)

    def test_disabled_automatic_verification_still_clears_invalid_automatic_score(self):
        self.automated();AutomationPolicy(self.store).configure(self.f.admin,self.f.scope,values=dict(auto_verify=False,verify_below=.65),
            expected_revision=0,reason='Synthetic disabled scheduling',operation_id='disable-lifecycle-verification')
        self.h.revoke();item=self.h.promotion.apply(self.f.admin,self.f.scope,self.aid)['endpoint_revalidation']['items'][0]
        self.assertIsNone(self.state()['confidence']);self.assertIsNone(item['job_id']);self.assertEqual(item['reason'],'AUTOMATION_DISABLED')

    def test_inactive_state_changes_get_new_task_without_appending_another_hold(self):
        self.automated();self.h.revoke();first=self.h.promotion.apply(self.f.admin,self.f.scope,self.aid)['endpoint_revalidation']['items'][0]
        state=self.state()
        self.h.trust.source_attest(self.f.admin,self.f.scope,self.h.review['source_id'],source_revision=1,expected_attestation_revision=2,
            status='retracted',origin_family='manual-endpoint-review',origin_ref='synthetic://endpoint-review',
            reason='Synthetic further approval change',operation_id='lifecycle-second-inactive')
        second=self.h.promotion.apply(self.f.admin,self.f.scope,self.aid)['endpoint_revalidation']['items'][0]
        self.assertNotEqual(first['job_id'],second['job_id']);self.assertEqual(self.state(),state)
        self.assertIsNone(self.queue.claim(self.f.admin,self.f.scope,job_id=first['job_id']))

    def test_manual_l3_acceptance_is_retained_while_automatic_l2_score_is_paused(self):
        self.automated();old=self.store.db.execute('SELECT revision FROM acceptances WHERE assertion_id=?',(self.aid,)).fetchone()[0]
        self.store.accept(self.f.admin,self.f.scope,self.aid,assertion_revision=2,expected_assertion_revision=2,expected_acceptance_revision=old,
            reason='Synthetic manual L3 confirmation',operation_id='manual-l3-after-task')
        accepted=tuple(self.store.db.execute('SELECT * FROM acceptances WHERE assertion_id=?',(self.aid,)).fetchone())
        self.h.revoke();self.h.promotion.apply(self.f.admin,self.f.scope,self.aid)
        self.assertEqual(tuple(self.store.db.execute('SELECT * FROM acceptances WHERE assertion_id=?',(self.aid,)).fetchone()),accepted)
        self.assertIsNone(self.state()['confidence'])

    def test_historical_automatic_score_pauses_without_touching_current_manual_l2(self):
        self.automated()
        values={**self.h.promotion.policy_get(self.f.admin,self.f.scope)['values'],'enabled':False}
        self.h.promotion.policy_configure(self.f.admin,self.f.scope,values=values,expected_revision=1,
            reason='Synthetic retain historical acceptance during new L2 work',operation_id='disable-new-promotion')
        self.h.inherit();current=self.state();self.h.revoke()
        result=self.h.promotion.apply(self.f.admin,self.f.scope,self.aid)
        self.assertEqual(self.state(),{**current,'review_revision':current['review_revision']+1})
        self.assertEqual(self.state()['status'],'verified');self.assertEqual(self.state()['confidence'],1)
        self.assertEqual(self.state(2)['status'],'needs_review');self.assertIsNone(self.state(2)['confidence'])
        item=result['endpoint_revalidation']['items'][0];self.assertEqual(item['reason'],'HISTORICAL_RECONCILIATION')
        job=self.queue.get(self.f.admin,self.f.scope,item['job_id']);self.assertEqual(job['kind'],'knowledge.reconcile')
        self.assertEqual(job['payload']['assertion_revision'],2)
        self.assertIsNotNone(self.queue.claim(self.f.admin,self.f.scope,job_id=job['id']))

    def test_historical_pause_during_current_task_commit_keeps_exact_assessment_attribution(self):
        self.automated();self.h.inherit()
        accepted=self.store.db.execute('SELECT revision FROM acceptances WHERE assertion_id=?',(self.aid,)).fetchone()[0]
        self.store.accept(self.f.admin,self.f.scope,self.aid,assertion_revision=2,expected_assertion_revision=3,
            expected_acceptance_revision=accepted,reason='Synthetic retain explicit historical L3',operation_id='historical-manual-acceptance')
        self.h.revoke()
        pending=self.api.feedback(self.f.admin,self.f.scope,self.aid,assertion_revision=3,kind='uncertain',
            reason='Synthetic current recheck',operation_id='current-three-pending')
        job=self.queue.claim(self.f.admin,self.f.scope,job_id=pending['verification_job_id'])
        refs=self.store.get_assertion(self.f.admin,self.f.scope,self.aid)['evidence']
        result=self.verification.report(self.f.admin,self.f.scope,job['id'],job['fencing_token'],outcome='verified',confidence=1,
            evidence=refs,reason='Synthetic current assessment with historical hold',apply_assessment=True)
        row=self.store.db.execute('SELECT * FROM review_revisions WHERE assertion_id=? AND operation_id=?',
            (self.aid,'verification:'+job['id']+':'+str(job['fencing_token']))).fetchone()
        self.assertGreater(result['result']['review']['review_revision'],row['revision'])
        with self.store.transaction(read_only=True):proof=inspect(self.store,self.f.scope,row)
        self.assertEqual(proof['review_revision'],row['revision']);self.assertEqual(self.state(2)['status'],'needs_review')
        self.h.promotion.apply(self.f.admin,self.f.scope,self.aid)
        self.assertEqual(self.state()['status'],'needs_review')

    def test_reenable_verification_schedules_existing_native_hold_without_rescoring(self):
        self.automated();policy=AutomationPolicy(self.store)
        policy.configure(self.f.admin,self.f.scope,values=dict(auto_verify=False,verify_below=.65),expected_revision=0,
            reason='Synthetic pause automatic checks',operation_id='pause-checks')
        self.h.revoke();first=self.h.promotion.apply(self.f.admin,self.f.scope,self.aid);state=self.state()
        self.assertIsNone(first['endpoint_revalidation']['items'][0]['job_id'])
        policy.configure(self.f.admin,self.f.scope,values=dict(auto_verify=True,verify_below=.65),expected_revision=1,
            reason='Synthetic enable automatic checks',operation_id='enable-checks')
        item=self.h.promotion.apply(self.f.admin,self.f.scope,self.aid)['endpoint_revalidation']['items'][0]
        self.assertIsNotNone(item['job_id']);self.assertEqual(self.state(),state)

    def test_late_queue_failure_rolls_back_score_hold_and_l3_pause(self):
        self.automated();self.h.revoke()
        before={t:[tuple(r) for r in self.store.db.execute('SELECT * FROM '+t)] for t in ('review_revisions','review_heads','jobs','acceptances','operations','outbox')}
        with patch('seraph_platform.evidence_tasks.verify_pending',side_effect=RuntimeError('Synthetic queue failure')):
            with self.assertRaises(RuntimeError):self.h.promotion.apply(self.f.admin,self.f.scope,self.aid)
        after={t:[tuple(r) for r in self.store.db.execute('SELECT * FROM '+t)] for t in before}
        self.assertEqual(after,before)

    def test_damaged_task_binding_fails_closed_and_does_not_clear_manual_history(self):
        self.automated();self.h.revoke()
        with self.store.transaction():
            guard=self.store.db.execute("SELECT sql FROM sqlite_master WHERE name='immutable_operations_update'").fetchone()[0]
            self.store.db.execute('DROP TRIGGER immutable_operations_update')
            self.store.db.execute("UPDATE operations SET result_json='{}' WHERE operation_id GLOB 'automatic-review-binding:*'")
            self.store.db.execute(guard)
        original=self.state()
        with self.assertRaises(PlatformError) as error:self.h.promotion.apply(self.f.admin,self.f.scope,self.aid)
        self.assertEqual(error.exception.code,'MAPPING_INTEGRITY');self.assertEqual(self.state(),original)

    def test_existing_source_worker_executes_pause_and_schedules_check(self):
        self.automated();self.h.revoke()
        for _ in range(80):
            if self.h.promotion.run_one(self.f.admin,self.f.scope)['state']=='idle':break
        else:self.fail('Synthetic lifecycle worker did not settle')
        self.assertEqual(self.state()['status'],'needs_review');self.assertIsNone(self.state()['confidence'])
        self.assertTrue(self.store.db.execute("SELECT 1 FROM jobs WHERE kind='knowledge.verify' AND state='queued'").fetchone())


if __name__=='__main__':unittest.main()
