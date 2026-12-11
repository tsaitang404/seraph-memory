"""Atomic local preparation compensation, not arbitrary alias-split undo."""
import unittest
from unittest.mock import patch
from seraph_platform import PlatformError
from seraph_platform.review import KnowledgeReview
from seraph_platform.split_preparation_checkpoint import PreparationCompensation
from seraph_platform.queue import JobQueue
import test_entity_split_knowledge_prepare as fixtures


class PreparationCompensationTests(unittest.TestCase):
    def setUp(self):
        self.h=fixtures.SplitKnowledgePreparationTests();self.h.setUp();self.addCleanup(self.h.doCleanups)
        self.f=self.h.f;self.api=PreparationCompensation(self.f.store)

    def prepare(self,**kwargs):
        self.h.approve();return self.h.apply(**kwargs)

    def preview(self):return self.api.preview(self.f.admin,self.f.scope,original_operation_id='prepare')

    def apply(self,plan=None,operation='compensate',**extra):
        plan=plan or self.preview()
        return self.api._compensate_local(self.f.admin,self.f.scope,original_operation_id='prepare',plan_digest=plan['plan_digest'],
            reason='Synthetic preparation compensation',operation_id=operation,confirm_compensation=True,**extra)

    def test_compensation_restores_unknown_reviews_and_original_l3_with_append_only_audit(self):
        before=self.h.snapshot();receipt=self.prepare();prepared=self.h.snapshot()
        result=self.apply();after=self.h.snapshot()
        self.assertFalse(result['full_split_compensated']);self.assertTrue(result['retained_interpretations_preserved'])
        self.assertFalse(result['old_leases_reactivated']);self.assertFalse(result['aliases_changed'])
        for table in ('assertion_revisions','entity_keys','entity_redirect_heads','entity_redirect_revisions'):
            self.assertEqual(before[table],after[table])
        self.assertEqual(prepared['assertion_interpretations'],after['assertion_interpretations'])
        for hold in receipt['holds']:
            state=KnowledgeReview(self.f.store).get(self.f.admin,self.f.scope,hold['assertion_id'],assertion_revision=hold['assertion_revision'])
            self.assertEqual(state['status'],'unassessed');self.assertIsNone(state['confidence'])
        old=self.f.store.get_accepted(self.f.admin,self.f.scope,self.h.h.claim['assertion_id'])
        self.assertEqual(old['revision'],1);self.assertEqual(self.f.store.get_assertion(self.f.admin,self.f.scope,old['assertion_id'])['revision'],2)
        self.assertEqual(after['review_revisions'][:len(prepared['review_revisions'])],prepared['review_revisions'])
        self.assertFalse(self.f.store.db.execute('PRAGMA foreign_key_check').fetchall())

    def test_exact_retry_is_archived_receipt_and_new_operation_cannot_undo_twice(self):
        self.prepare();plan=self.preview();one=self.apply(plan);after=self.h.snapshot()
        self.assertEqual(self.apply(plan),one);self.assertEqual(after,self.h.snapshot())
        with self.assertRaises(PlatformError):self.apply(operation='compensate-again')
        self.assertFalse(self.preview()['execution_available'])

    def test_later_unrelated_same_scope_business_event_blocks_restoration(self):
        self.prepare();plan=self.preview()
        self.f.store.record_source(self.f.admin,self.f.scope,system='synthetic',external_id='later',content='New scoped evidence',operation_id='new-scoped-evidence')
        before=self.h.snapshot();fresh=self.preview()
        self.assertIn('scope_event_sequence',fresh['changed_sections']);self.assertFalse(fresh['execution_available'])
        with self.assertRaises(PlatformError):self.apply(plan)
        self.assertEqual(before,self.h.snapshot())

    def test_late_failure_rolls_back_reviews_acceptance_tasks_and_child_receipt(self):
        self.prepare();before=self.h.snapshot();event=self.f.store._event
        def injected(*args,**kwargs):
            if args[4]=='identity.split_knowledge_compensated':raise RuntimeError('Synthetic late compensation failure')
            return event(*args,**kwargs)
        with patch.object(self.f.store,'_event',side_effect=injected):
            with self.assertRaises(RuntimeError):self.apply()
        self.assertEqual(before,self.h.snapshot());self.assertTrue(self.apply()['receipt_is_historical'])

    def test_known_previous_review_restored_without_copying_a_new_report_score(self):
        review=KnowledgeReview(self.f.store);key=self.h.h.incoming['assertion_id']
        with self.f.store.transaction():review._write(self.f.admin,self.f.scope,key,1,'rejected',.15,'Old synthetic review',[],'before-review')
        self.prepare();self.apply();after=review.get(self.f.admin,self.f.scope,key)
        self.assertEqual((after['status'],after['confidence']),('rejected',.15))

    def test_pending_current_work_gets_new_generation_and_original_lease_stays_fenced(self):
        key=self.h.h.incoming['assertion_id'];review=KnowledgeReview(self.f.store)
        pending=review.feedback(self.f.admin,self.f.scope,key,assertion_revision=1,kind='uncertain',reason='Previous pending review',operation_id='previous-pending')
        queue=JobQueue(self.f.store);old=queue.claim(self.f.admin,self.f.scope,job_id=pending['verification_job_id'])
        self.prepare();result=self.apply();jobs=[j for j in result['replacement_jobs'] if j['kind']=='knowledge.verify']
        self.assertTrue(jobs);self.assertNotIn(old['id'],[j['job_id'] for j in jobs])
        row=queue.get(self.f.admin,self.f.scope,old['id']);self.assertEqual(row['state'],'superseded');self.assertGreater(row['fencing_token'],old['fencing_token'])
        for job in jobs:
            row=queue.get(self.f.admin,self.f.scope,job['job_id'])
            self.assertTrue(queue._input_current(self.f.scope,row['kind'],row['payload'],row['input_versions']))

    def test_preserve_only_compensation_keeps_immutable_interpretations_and_no_fact_changes(self):
        self.prepare(action='preserve_current_interpretation');before=self.h.snapshot();result=self.apply();after=self.h.snapshot()
        self.assertEqual(result['restored_reviews'],[]);self.assertEqual(result['restored_acceptances'],[])
        for table in ('assertion_interpretations','review_revisions','review_heads','acceptances','acceptance_history','jobs'):
            self.assertEqual(before[table],after[table])

    def test_unreviewed_manual_task_shape_blocks_instead_of_silently_losing_work(self):
        self.h.task(self.h.h.incoming['assertion_id'],1,kind='knowledge.embed');self.prepare()
        self.assertIn('PREPARATION_TASK_REVIEW_REQUIRED',self.preview()['blockers'])
        before=self.h.snapshot()
        with self.assertRaises(PlatformError):self.apply()
        self.assertEqual(before,self.h.snapshot())

    def test_native_embedding_work_is_requeued_with_new_identity_and_live_inputs(self):
        from seraph_platform.models import ModelConfiguration
        from seraph_platform.worker import PipelineWorker
        from test_model_transport import configuration
        ModelConfiguration(self.f.store).configure(self.f.admin,self.f.scope,values=configuration(),expected_revision=0,
            reason='Synthetic model interface only',operation_id='configure-model')
        key=self.h.h.incoming['assertion_id']
        with self.f.store.transaction():old=PipelineWorker(self.f.store)._embed(self.f.scope,key,1)
        self.assertEqual(len(old['payload']['endpoint_review_digest']),64)
        queue=JobQueue(self.f.store);lease=queue.claim(self.f.admin,self.f.scope,job_id=old['id'])
        self.prepare();result=self.apply();replacement=next(j for j in result['replacement_jobs'] if j['kind']=='knowledge.embed')
        self.assertNotEqual(replacement['job_id'],old['id'])
        new=queue.get(self.f.admin,self.f.scope,replacement['job_id']);self.assertEqual(new['state'],'queued')
        self.assertEqual(len(new['payload']['endpoint_review_digest']),64)
        self.assertTrue(queue._input_current(self.f.scope,new['kind'],new['payload'],new['input_versions']))
        retained=queue.get(self.f.admin,self.f.scope,old['id']);self.assertEqual(retained['state'],'superseded')
        self.assertGreater(retained['fencing_token'],lease['fencing_token'])

    def test_previous_historical_pending_review_gets_a_fresh_reconciliation_request(self):
        key=self.h.h.claim['assertion_id'];review=KnowledgeReview(self.f.store)
        with self.f.store.transaction():review._write(self.f.admin,self.f.scope,key,1,'needs_review',None,'Previous pending history',[],'previous-history')
        self.f.store.accept(self.f.admin,self.f.scope,key,assertion_revision=1,expected_assertion_revision=2,
            expected_acceptance_revision=1,status='disputed',reason='Previous historical pause',operation_id='previous-pause')
        prepared=self.prepare();result=self.apply();replacement=next(j for j in result['replacement_jobs'] if j['kind']=='knowledge.reconcile')
        previous=prepared['pending_historical_reconciliation'][0]['reconciliation_job_id']
        self.assertNotEqual(previous,replacement['job_id']);queue=JobQueue(self.f.store)
        new=queue.get(self.f.admin,self.f.scope,replacement['job_id'])
        self.assertEqual(new['state'],'queued');self.assertTrue(queue._input_current(self.f.scope,new['kind'],new['payload'],new['input_versions']))

    def test_unconfirmed_or_nonadmin_command_cannot_change_preparation(self):
        self.prepare();plan=self.preview();before=self.h.snapshot()
        args=dict(original_operation_id='prepare',plan_digest=plan['plan_digest'],reason='Synthetic denied',operation_id='denied')
        with self.assertRaises(PlatformError):self.api._compensate_local(self.f.admin,self.f.scope,**args)
        with self.assertRaises(PlatformError):self.api._compensate_local(self.f.agent,self.f.scope,**args,confirm_compensation=True)
        self.assertEqual(before,self.h.snapshot())

    def test_another_scope_event_does_not_invalidate_local_protection(self):
        self.prepare()
        other=self.f.store.create_scope(self.f.admin,'independent-synthetic-space')
        self.f.store.record_source(self.f.admin,other,system='synthetic',external_id='other-space',content='Independent scope data',operation_id='other-space-source')
        self.assertTrue(self.preview()['execution_available']);self.assertTrue(self.apply()['preparation_compensated'])

    def test_preoccupied_acceptance_child_receipt_is_not_adopted(self):
        from seraph_platform.core import digest
        self.prepare();prefix='split-preparation-undo:'+digest([self.f.admin.principal_id,'compensate'])
        key=self.h.h.claim['assertion_id'];child=prefix+':accept:'+key
        self.f.store._command(self.f.admin,self.f.scope,'accept',child,'synthetic.occupied',{},lambda:dict(occupied=True))
        before=self.h.snapshot()
        with self.assertRaises(PlatformError) as error:self.apply()
        self.assertEqual(error.exception.code,'SPLIT_OPERATION_REUSED');self.assertEqual(before,self.h.snapshot())

    def test_legacy_checkpoint_can_be_inspected_but_never_executed(self):
        import seraph_platform.split_preparation_checkpoint as module
        from seraph_platform.core import digest
        capture=module.capture
        def legacy(*args,**kwargs):
            value=capture(*args,**kwargs);value.pop('fingerprint')
            for field in ('scope_event_sequence','schema_cookie','native_tracking_intact','receipt_ledger_intact'):value.pop(field)
            value['schema']='seraph.split-preparation-checkpoint/1'
            return dict(**value,fingerprint=digest(value))
        with patch.object(module,'capture',side_effect=legacy):self.prepare()
        plan=self.preview();self.assertIn('PREPARATION_PROTECTION_CONTEXT_REQUIRED',plan['blockers'])
        before=self.h.snapshot()
        with self.assertRaises(PlatformError):self.apply(plan)
        self.assertEqual(before,self.h.snapshot())

    def test_schema_change_blocks_even_without_a_business_outbox_event(self):
        self.prepare();plan=self.preview()
        with self.f.store.transaction():self.f.store.db.execute('CREATE TABLE synthetic_later_extension(scope_id TEXT,value TEXT)')
        fresh=self.preview();self.assertIn('schema_cookie',fresh['changed_sections'])
        self.assertIn('SPLIT_NATIVE_MUTATION_TRACKING_REQUIRED',fresh['blockers'])
        before=self.h.snapshot()
        with self.assertRaises(PlatformError):self.apply(plan)
        self.assertEqual(before,self.h.snapshot())

    def test_previously_pending_accepted_version_requires_resolution_not_blind_restoration(self):
        key=self.h.h.claim['assertion_id']
        with self.f.store.transaction():KnowledgeReview(self.f.store)._write(self.f.admin,self.f.scope,key,1,
            'needs_review',None,'Synthetic pending prior acceptance',[],'previous-pending-accepted')
        self.prepare();plan=self.preview()
        self.assertIn('PREPARATION_ACCEPTANCE_REVIEW_REQUIRED',plan['blockers'])
        before=self.h.snapshot()
        with self.assertRaises(PlatformError):self.apply(plan)
        self.assertEqual(before,self.h.snapshot())

    def test_unaffected_accepted_historical_embedding_is_preserved(self):
        from seraph_platform.models import ModelConfiguration
        from seraph_platform.worker import PipelineWorker
        from seraph_platform.assertion_interpretation import AssertionInterpretation
        from test_model_transport import configuration
        store=self.f.store;key=self.h.h.claim['assertion_id']
        with store.transaction():
            api=AssertionInterpretation(store);body=api._body(self.f.scope,key,1)
            from seraph_platform.core import digest
            api._capture_in_transaction(self.f.admin,self.f.scope,assertion_id=key,assertion_revision=1,
                expected_body_fingerprint=digest(body),basis_digest='a'*64,operation_id='pin-unaffected-history')
        current=store.get_assertion(self.f.admin,self.f.scope,key)
        store.revise_assertion(self.f.admin,self.f.scope,key,body={**current['body'],'subject_id':self.h.h.ids['a']},
            source_id=self.h.h.evidence['source_id'],source_revision=1,expected_revision=2,reason='Synthetic draft still using alias',operation_id='alias-draft')
        ModelConfiguration(store).configure(self.f.admin,self.f.scope,values=configuration(),expected_revision=0,
            reason='Synthetic model interface only',operation_id='configure-historical-model')
        with store.transaction():old=PipelineWorker(store)._embed(self.f.scope,key,1,target=1)
        self.prepare();plan=self.preview();self.assertTrue(plan['execution_available'],plan['blockers'])
        self.apply(plan)
        self.assertEqual(JobQueue(store).get(self.f.admin,self.f.scope,old['id']),old)

    def test_weakened_receipt_ledger_is_refused_before_preparation(self):
        self.h.approve()
        with self.f.store.transaction():self.f.store.db.execute('DROP TRIGGER immutable_outbox_delete')
        plan=self.h.plan();self.assertIn('PREPARATION_RECEIPT_LEDGER_REQUIRED',plan['blockers'])
        before=self.h.snapshot()
        with self.assertRaises(PlatformError):self.h.apply(plan)
        self.assertEqual(before,self.h.snapshot())

    def future_request(self,own_namespace):
        from seraph_platform.core import digest
        from seraph_platform.evidence_tasks import enqueue
        key=self.h.h.incoming['assertion_id']
        pending=KnowledgeReview(self.f.store).feedback(self.f.admin,self.f.scope,key,assertion_revision=1,
            kind='uncertain',reason='Previous pending review',operation_id='original-pending')
        version=pending['review']['review_revision']+2
        prefix='split-preparation-undo:'+digest([self.f.admin.principal_id,'compensate'])
        dedupe=prefix+':verify:'+key+':'+str(version) if own_namespace else f'verify:{key}:{version}'
        with self.f.store.transaction():
            future=enqueue(self.f.store,self.f.scope,kind='knowledge.verify',dedupe_key=dedupe,
                payload=dict(assertion_id=key,assertion_revision=1,review_revision=version),
                input_versions=[dict(type='assertion',id=key,revision=1),dict(type='review',id=key,revision=version)])
        self.assertEqual(future['state'],'superseded');return future

    def test_old_default_future_receipt_cannot_replace_new_compensation_work(self):
        old=self.future_request(False);self.prepare();result=self.apply()
        jobs=[JobQueue(self.f.store).get(self.f.admin,self.f.scope,r['job_id']) for r in result['replacement_jobs']]
        self.assertTrue(jobs);self.assertNotIn(old['id'],[j['id'] for j in jobs]);self.assertTrue(all(j['state']=='queued' for j in jobs))

    def test_preoccupied_compensation_task_namespace_rolls_back_and_new_operation_can_retry(self):
        self.future_request(True);self.prepare();before=self.h.snapshot()
        with self.assertRaises(PlatformError) as error:self.apply()
        self.assertEqual(error.exception.code,'SPLIT_OPERATION_REUSED');self.assertEqual(before,self.h.snapshot())
        result=self.apply(operation='reviewed-new-compensation')
        self.assertTrue(result['preparation_compensated']);self.assertTrue(result['replacement_jobs'])

    def test_previously_withdrawn_pending_knowledge_is_not_requeued_or_reaccepted(self):
        key=self.h.h.incoming['assertion_id'];store=self.f.store
        KnowledgeReview(store).feedback(self.f.admin,self.f.scope,key,assertion_revision=1,kind='uncertain',reason='Previous pending review',operation_id='prior-pending')
        original=store.accept(self.f.admin,self.f.scope,key,assertion_revision=1,expected_assertion_revision=1,
            expected_acceptance_revision=0,status='retracted',reason='Previous withdrawal',operation_id='prior-withdrawal')
        self.prepare();result=self.apply();self.assertIn(key,result['withdrawn_assertions_not_requeued'])
        row=store.db.execute('SELECT status,revision FROM acceptances WHERE scope_id=? AND assertion_id=?',(self.f.scope,key)).fetchone()
        self.assertEqual((row[0],row[1]),('retracted',original['acceptance_revision']))
        self.assertFalse(store.db.execute("SELECT 1 FROM jobs WHERE scope_id=? AND json_extract(payload_json,'$.assertion_id')=? AND state IN ('queued','running','retry_wait')",(self.f.scope,key)).fetchone())
