"""Availability defers scheduling, not confidence invalidation; recovery never revives old leases."""
import unittest
from unittest.mock import patch
from seraph_platform import PlatformError,PlatformStore
from seraph_platform.promotion import Promotion
from seraph_platform.historical_reconciliation import HistoricalReconciliation
from seraph_platform.forgetting_requests import ForgettingRequests
from seraph_platform.forgetting_stop import ForgettingStop
import test_endpoint_review_lifecycle as fixtures


class EndpointReviewSchedulingTests(unittest.TestCase):
    def setUp(self):
        self.l=fixtures.EndpointReviewLifecycleTests();self.addCleanup(self.l.doCleanups);self.l.setUp()
        self.h=self.l.h;self.f=self.l.f;self.store=self.l.store;self.aid=self.l.aid;self.l.automated()
        self.fact=self.store.get_assertion(self.f.admin,self.f.scope,self.aid)['evidence'][0]['source_id']

    def historical(self):
        values={**self.h.promotion.policy_get(self.f.admin,self.f.scope)['values'],'enabled':False}
        self.h.promotion.policy_configure(self.f.admin,self.f.scope,values=values,expected_revision=1,
            reason='Synthetic preserve accepted historical version',operation_id='scheduling-retain-history')
        self.h.inherit()

    def apply(self):
        return self.h.promotion.apply(self.f.admin,self.f.scope,self.aid)['endpoint_revalidation']['items'][0]

    def jobs(self):
        return self.store.db.execute("SELECT count(*) FROM jobs WHERE kind IN ('knowledge.verify','knowledge.reconcile')").fetchone()[0]

    def test_native_source_stop_preserves_historical_hold_without_scheduling(self):
        self.historical();self.h.revoke()
        requests=ForgettingRequests(self.store);review=requests.plans.preview(self.f.admin,self.f.scope,source_id=self.fact)
        request=requests.record(self.f.admin,self.f.scope,review=review,reason='Synthetic source stop',operation_id='scheduling-forget',confirm_record_only=True)
        ForgettingStop(requests).apply(self.f.admin,self.f.scope,request_id=request['receipt']['request_id'],expected_revision=1,review=review,
            reason='Synthetic historical use stop',operation_id='scheduling-stop',confirm_local_stop=True)
        item=self.apply();self.assertEqual(item['reason'],'SOURCE_USE_BLOCKED');self.assertEqual(item['scheduling_state'],'blocked')
        self.assertIsNone(item['job_id']);self.assertIsNone(self.l.state(2)['confidence']);self.assertEqual(self.l.state(2)['status'],'needs_review')
        self.assertEqual(self.l.state()['status'],'verified')

    def test_temporary_migration_hold_recovers_after_reopen_without_rewriting_scores(self):
        self.historical();self.h.revoke()
        # Synthetic availability signal exercises real lineage and historical binding readers.
        with patch('seraph_platform.migration_quarantine.source_held',side_effect=lambda store,scope,sid:sid==self.fact):
            blocked=self.apply();self.assertEqual(blocked['reason'],'MIGRATION_REVIEW_REQUIRED')
            state=self.l.state(2);count=self.jobs();self.assertEqual(self.apply()['reason'],'MIGRATION_REVIEW_REQUIRED')
            self.assertEqual(self.jobs(),count);self.assertEqual(self.l.state(2),state)
        reopened=PlatformStore(self.store.path)
        try:
            recovered=Promotion(reopened).apply(self.f.admin,self.f.scope,self.aid)['endpoint_revalidation']['items'][0]
            self.assertEqual(recovered['reason'],'HISTORICAL_RECONCILIATION');self.assertEqual(recovered['scheduling_state'],'queued')
            self.assertEqual(self.l.state(2),state)
            self.assertEqual(self.apply()['job_id'],recovered['job_id'])
        finally:reopened.close()

    def test_failed_scheduling_savepoint_discards_partial_work_but_commits_hold(self):
        self.historical();self.h.revoke()
        def unavailable(api,session,scope,assertion,version,**kw):
            api.queue._enqueue(scope,kind='synthetic.partial',dedupe_key='partial-schedule',payload={},input_versions=[])
            raise PlatformError('MIGRATION_REVIEW_REQUIRED','Synthetic unavailable input')
        with patch.object(HistoricalReconciliation,'_request',unavailable):item=self.apply()
        self.assertEqual(item['reason'],'MIGRATION_REVIEW_REQUIRED');self.assertIsNone(self.l.state(2)['confidence'])
        self.assertFalse(self.store.db.execute("SELECT 1 FROM jobs WHERE dedupe_key='partial-schedule'").fetchone())
        self.assertEqual(self.store.db.execute('PRAGMA foreign_key_check').fetchall(),[])

    def test_integrity_error_still_rolls_back_entire_transition(self):
        self.historical();self.h.revoke();before=self.l.state(2)
        with patch.object(HistoricalReconciliation,'_request',side_effect=PlatformError('MAPPING_INTEGRITY','Synthetic damaged receipt')):
            with self.assertRaises(PlatformError) as error:self.apply()
        self.assertEqual(error.exception.code,'MAPPING_INTEGRITY');self.assertEqual(self.l.state(2),before)

    def test_known_input_budget_defers_without_erasing_pause(self):
        self.historical();self.h.revoke()
        with patch.object(HistoricalReconciliation,'_request',side_effect=PlatformError('RECONCILIATION_INPUT_LIMIT','Synthetic budget')):
            item=self.apply()
        self.assertEqual(item['reason'],'RECONCILIATION_INPUT_LIMIT');self.assertIsNone(self.l.state(2)['confidence'])

    def test_superseded_same_context_gets_fresh_task_and_never_revives_old_lease(self):
        self.historical();self.h.revoke();first=self.apply();old=self.l.queue.get(self.f.admin,self.f.scope,first['job_id'])
        with patch.object(self.l.queue,'_input_current',return_value=False):
            self.assertIsNone(self.l.queue.claim(self.f.admin,self.f.scope,job_id=old['id']))
        retained=self.l.queue.get(self.f.admin,self.f.scope,old['id']);self.assertEqual(retained['state'],'superseded')
        fresh=self.apply();self.assertNotEqual(fresh['job_id'],old['id']);self.assertEqual(fresh['scheduling_state'],'queued')
        self.assertEqual(self.apply()['job_id'],fresh['job_id']);self.assertEqual(self.l.queue.get(self.f.admin,self.f.scope,old['id']),retained)

    def test_manually_cancelled_task_is_not_automatically_replaced(self):
        self.historical();self.h.revoke();item=self.apply();self.l.queue.cancel(self.f.admin,self.f.scope,item['job_id']);count=self.jobs()
        result=self.apply();self.assertEqual(result['job_id'],item['job_id']);self.assertEqual(result['reason'],'RECHECK_CANCELLED')
        self.assertEqual(result['scheduling_state'],'awaiting_resolution');self.assertEqual(self.jobs(),count)

    def test_failed_task_keeps_failure_and_does_not_restart_automatically(self):
        self.historical();self.h.revoke();item=self.apply();job=self.l.queue.claim(self.f.admin,self.f.scope,job_id=item['job_id'])
        self.l.queue.retry(self.f.admin,self.f.scope,job['id'],job['fencing_token'],error_code='SYNTHETIC_FAILURE',retryable=False)
        count=self.jobs();result=self.apply();self.assertEqual(result['reason'],'RECHECK_FAILED');self.assertEqual(self.jobs(),count)
        self.assertEqual(self.l.queue.get(self.f.admin,self.f.scope,job['id'])['state'],'failed')

    def test_completed_historical_proposal_waits_for_resolution_without_repeating_work(self):
        self.historical();self.h.revoke();item=self.apply();api=HistoricalReconciliation(self.store)
        job=self.l.queue.claim(self.f.admin,self.f.scope,job_id=item['job_id']);context=api.context(self.f.admin,self.f.scope,job['id'])
        api.report(self.f.admin,self.f.scope,job['id'],job['fencing_token'],context_digest=context['context_digest'],outcome='uncertain',
            confidence=0,citations=[],reason='Synthetic incomplete historical evidence')
        count=self.jobs();result=self.apply();self.assertEqual(result['reason'],'AWAITING_RECHECK_RESOLUTION');self.assertEqual(self.jobs(),count)
        self.assertIsNone(self.l.state(2)['confidence'])

    def test_current_recheck_is_deferred_during_migration_hold(self):
        self.h.revoke()
        with patch('seraph_platform.migration_quarantine.source_held',side_effect=lambda store,scope,sid:sid==self.fact):
            result=self.apply();self.assertEqual(result['reason'],'MIGRATION_REVIEW_REQUIRED');self.assertIsNone(result['job_id'])
        state=self.l.state();fresh=self.apply();self.assertEqual(fresh['reason'],'CURRENT_VERIFY');self.assertEqual(fresh['scheduling_state'],'queued')
        self.assertEqual(self.l.state(),state)

    def test_current_superseded_task_gets_one_new_native_generation(self):
        self.h.revoke();first=self.apply()
        with patch.object(self.l.queue,'_input_current',return_value=False):self.l.queue.claim(self.f.admin,self.f.scope,job_id=first['job_id'])
        fresh=self.apply();self.assertNotEqual(fresh['job_id'],first['job_id']);self.assertEqual(self.apply()['job_id'],fresh['job_id'])

    def test_current_migration_block_fences_inflight_task_and_recovers_fresh_generation(self):
        self.h.revoke();first=self.apply();lease=self.l.queue.claim(self.f.admin,self.f.scope,job_id=first['job_id'])
        with patch('seraph_platform.migration_quarantine.source_held',side_effect=lambda store,scope,sid:sid==self.fact):
            result=self.apply();self.assertEqual(result['scheduling_fenced_jobs'],1)
            stopped=self.l.queue.get(self.f.admin,self.f.scope,lease['id'])
            self.assertEqual(stopped['state'],'superseded');self.assertGreater(stopped['fencing_token'],lease['fencing_token'])
            effects=[]
            with self.assertRaises(PlatformError):
                self.l.queue.complete(self.f.admin,self.f.scope,lease['id'],lease['fencing_token'],effect=lambda:effects.append(True))
            self.assertEqual(effects,[])
        fresh=self.apply();self.assertNotEqual(fresh['job_id'],first['job_id']);self.assertEqual(fresh['scheduling_state'],'queued')

    def test_historical_migration_block_fences_and_replaces_identical_restored_context(self):
        self.historical();self.h.revoke();first=self.apply();original=self.l.queue.get(self.f.admin,self.f.scope,first['job_id'])
        with patch('seraph_platform.migration_quarantine.source_held',side_effect=lambda store,scope,sid:sid==self.fact):
            blocked=self.apply();self.assertEqual(blocked['reason'],'MIGRATION_REVIEW_REQUIRED')
            self.assertEqual(self.l.queue.get(self.f.admin,self.f.scope,original['id'])['state'],'superseded')
        fresh=self.apply();self.assertNotEqual(fresh['job_id'],original['id']);self.assertEqual(fresh['scheduling_state'],'queued')
        self.assertEqual(self.apply()['job_id'],fresh['job_id'])

    def test_worker_receipt_retains_blocking_reason_for_later_inspection(self):
        self.historical();self.h.revoke();receipts=[]
        with patch('seraph_platform.migration_quarantine.source_held',side_effect=lambda store,scope,sid:sid==self.fact):
            for _ in range(80):
                result=self.h.promotion.run_one(self.f.admin,self.f.scope)
                if result['state']=='idle':break
                receipts.extend(result['result']['endpoint_revalidation'])
            else:self.fail('Synthetic worker did not settle')
        self.assertTrue(any(item['reason']=='MIGRATION_REVIEW_REQUIRED' for receipt in receipts for item in receipt['items']))
        self.assertIsNone(self.l.state(2)['confidence'])


if __name__=='__main__':unittest.main()
