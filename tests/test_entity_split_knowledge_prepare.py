"""Atomic local knowledge preparation; no alias release or fake historical jobs."""
import unittest
from unittest.mock import patch
from seraph_platform import PlatformError
from seraph_platform.core import encode
from seraph_platform.entity_split_knowledge_prepare import SplitKnowledgePreparation
from seraph_platform.trust import EvidenceTrust
from seraph_platform.review import KnowledgeReview
from seraph_platform.queue import JobQueue
import test_entity_split_history as fixtures


class SplitKnowledgePreparationTests(unittest.TestCase):
    def setUp(self):
        self.h=fixtures.SplitHistoryTests();self.h.setUp();self.addCleanup(self.h.doCleanups)
        self.f=self.h.f;self.api=SplitKnowledgePreparation(self.f.store);self.refs={}

    def arguments(self, action='require_reverification'):
        raw=self.h.preview();history=raw['historical_impact']
        choices=[dict(assertion_id=r['assertion_id'],assertion_revision=r['revision'],expected_body_fingerprint=r['body_fingerprint'],
            expected_acceptance_revision=r['acceptance_head_revision'] or 0,action=action)
            for r in history['revisions'] if r['canonical_interpretation_changes']]
        return dict(self.h.args(),decisions=self.h.choices(),knowledge_dispositions=choices,**self.refs)

    def approve(self):
        raw=self.h.preview()
        source=self.f.store.record_source(self.f.admin,self.f.scope,system='synthetic.identity',external_id='review',
            content=encode(raw['identity_review']['review_template']),operation_id='decision-source')
        EvidenceTrust(self.f.store).source_attest(self.f.admin,self.f.scope,source['source_id'],source_revision=1,
            expected_attestation_revision=0,status='verified',origin_family='synthetic-independent',origin_ref='synthetic://partition',
            reason='Synthetic independent partition review',operation_id='decision-attestation')
        self.refs=dict(decision_source_id=source['source_id'],decision_source_revision=1)

    def plan(self, action='require_reverification'):
        return self.api.preview(self.f.admin,self.f.scope,**self.arguments(action))

    def apply(self, plan=None, action='require_reverification', operation='prepare', **extra):
        args=self.arguments(action);plan=plan or self.api.preview(self.f.admin,self.f.scope,**args)
        return self.api._prepare_local(self.f.admin,self.f.scope,arguments=args,plan_digest=plan['plan_digest'],
            reason='Synthetic reviewed knowledge preparation',operation_id=operation,confirm_prepare=True,**extra)

    def snapshot(self):
        tables=['assertion_interpretations','assertion_revisions','review_revisions','review_heads','acceptances','acceptance_history',
            'knowledge_feedback','jobs','operations','outbox','entity_redirect_heads','entity_redirect_revisions','entity_keys']
        return {t:[tuple(r) for r in self.f.store.db.execute('SELECT * FROM '+t+' ORDER BY rowid')] for t in tables}

    def task(self, aid, version, kind='knowledge.verify'):
        return JobQueue(self.f.store).enqueue(self.f.admin,self.f.scope,kind=kind,dedupe_key='fixture:'+aid+':'+str(version)+':'+kind,
            payload=dict(assertion_id=aid,assertion_revision=version),input_versions=[])

    def test_preserve_captures_all_meaning_without_changing_acceptance_or_review(self):
        self.approve();before=self.snapshot();plan=self.plan('preserve_current_interpretation')
        self.assertTrue(plan['internal_preparation_available']);self.assertFalse(plan['execution_available'])
        result=self.apply(plan,'preserve_current_interpretation');after=self.snapshot()
        self.assertEqual(len(result['anchors']),2);self.assertEqual(result['holds'],[])
        self.assertEqual(result['paused_acceptances'],[])
        for table in ('assertion_revisions','review_revisions','acceptances','entity_keys','entity_redirect_heads'):
            self.assertEqual(before[table],after[table])
        self.assertFalse(result['alias_release_authorized']);self.assertFalse(result['full_split_complete'])

    def test_old_l3_disputed_current_draft_unchanged_and_only_current_requests_executable(self):
        self.approve();aid=self.h.claim['assertion_id'];current=KnowledgeReview(self.f.store).get(self.f.admin,self.f.scope,aid)
        result=self.apply();review=KnowledgeReview(self.f.store)
        self.assertEqual(review.get(self.f.admin,self.f.scope,aid)['status'],current['status'])
        self.assertEqual(review.get(self.f.admin,self.f.scope,aid,assertion_revision=1)['status'],'needs_review')
        acceptance=self.f.store.db.execute('SELECT * FROM acceptances WHERE assertion_id=?',(aid,)).fetchone()
        self.assertEqual(acceptance['accepted_revision'],1);self.assertEqual(acceptance['status'],'disputed')
        self.assertEqual(acceptance['revision'],2)
        old=next(h for h in result['holds'] if h['assertion_id']==aid)
        self.assertIsNone(old['verification_job_id']);self.assertTrue(old['historical_reconciliation_required'])
        live=next(h for h in result['holds'] if h['assertion_id']==self.h.incoming['assertion_id'])
        job=JobQueue(self.f.store).get(self.f.admin,self.f.scope,live['verification_job_id'])
        self.assertTrue(JobQueue(self.f.store)._input_current(self.f.scope,job['kind'],job['payload'],job['input_versions']))
        self.assertTrue(result['all_verification_requests_have_task_protocol']);self.assertEqual(len(result['pending_historical_reconciliation']),1)
        self.assertIsNotNone(result['pending_historical_reconciliation'][0]['reconciliation_job_id'])

    def test_leased_old_job_is_fenced_independent_current_job_not_modified(self):
        aid=self.h.claim['assertion_id'];old=self.task(aid,1);other=self.task(aid,2,'knowledge.embed')
        lease=JobQueue(self.f.store).claim(self.f.admin,self.f.scope,kinds=['knowledge.verify'],job_id=old['id'])
        self.approve();self.apply()
        after=JobQueue(self.f.store).get(self.f.admin,self.f.scope,old['id'])
        self.assertEqual(after['state'],'superseded');self.assertGreater(after['fencing_token'],lease['fencing_token'])
        self.assertIsNone(after['lease_until']);self.assertEqual(JobQueue(self.f.store).get(self.f.admin,self.f.scope,other['id']),other)

    def test_exact_retry_returns_historical_receipt_without_duplicate_work(self):
        self.approve();args=self.arguments();plan=self.api.preview(self.f.admin,self.f.scope,**args)
        call=lambda:self.api._prepare_local(self.f.admin,self.f.scope,arguments=args,plan_digest=plan['plan_digest'],reason='Exact retry',operation_id='stable',confirm_prepare=True)
        first=call();before=self.snapshot();self.assertEqual(call(),first);self.assertEqual(self.snapshot(),before)
        self.assertTrue(first['receipt_is_historical'])

    def test_late_hold_failure_rolls_back_anchors_tasks_and_receipts(self):
        self.approve();plan=self.plan();before=self.snapshot();native=self.api._hold;calls=[]
        def broken(*a,**kw):
            calls.append(1)
            if len(calls)==2:raise RuntimeError('Synthetic later hold failure')
            return native(*a,**kw)
        with patch.object(self.api,'_hold',broken),self.assertRaises(RuntimeError):self.apply(plan)
        self.assertEqual(self.snapshot(),before)

    def test_late_acceptance_failure_rolls_back_every_prior_effect(self):
        self.approve();plan=self.plan();before=self.snapshot()
        with patch.object(self.f.store,'accept',side_effect=RuntimeError('Synthetic acceptance failure')),self.assertRaises(RuntimeError):self.apply(plan)
        self.assertEqual(self.snapshot(),before)

    def test_current_review_change_invalidates_preparation_digest(self):
        self.approve();plan=self.plan()
        KnowledgeReview(self.f.store).feedback(self.f.admin,self.f.scope,self.h.incoming['assertion_id'],assertion_revision=1,
            kind='uncertain',reason='Synthetic new feedback',operation_id='new-feedback')
        before=self.snapshot()
        with self.assertRaises(PlatformError) as error:self.apply(plan)
        self.assertEqual(error.exception.code,'REVISION_CONFLICT');self.assertEqual(self.snapshot(),before)

    def test_no_independent_review_or_confirmation_never_writes(self):
        plan=self.plan();self.assertIn('SPLIT_IDENTITY_DECISION_REVIEW_REQUIRED',plan['blockers']);before=self.snapshot()
        with self.assertRaises(PlatformError):self.apply(plan)
        self.assertEqual(self.snapshot(),before)
        with self.assertRaises(PlatformError):
            self.api._prepare_local(self.f.admin,self.f.scope,arguments=self.arguments(),plan_digest=plan['plan_digest'],reason='No confirmation',operation_id='unconfirmed')
        self.assertEqual(self.snapshot(),before)

    def test_job_claim_after_preview_requires_new_plan(self):
        old=self.task(self.h.claim['assertion_id'],1);self.approve();plan=self.plan()
        JobQueue(self.f.store).claim(self.f.admin,self.f.scope,kinds=['knowledge.verify'],job_id=old['id'])
        before=self.snapshot()
        with self.assertRaises(PlatformError) as error:self.apply(plan)
        self.assertEqual(error.exception.code,'REVISION_CONFLICT');self.assertEqual(before,self.snapshot())

    def test_mixed_dispositions_do_not_pause_preserved_old_l3(self):
        self.approve();args=self.arguments()
        for p in args['knowledge_dispositions']:
            if p['assertion_id']==self.h.claim['assertion_id']:p['action']='preserve_current_interpretation'
        plan=self.api.preview(self.f.admin,self.f.scope,**args)
        result=self.api._prepare_local(self.f.admin,self.f.scope,arguments=args,plan_digest=plan['plan_digest'],reason='Mixed explicit choices',operation_id='mixed',confirm_prepare=True)
        self.assertEqual(result['paused_acceptances'],[]);self.assertEqual(result['pending_historical_reconciliation'],[])
        self.assertTrue(result['all_verification_requests_have_task_protocol'])
        self.assertEqual(self.f.store.db.execute('SELECT status FROM acceptances WHERE assertion_id=?',(self.h.claim['assertion_id'],)).fetchone()[0],'accepted')

    def test_same_assertion_historical_holds_precede_current_job_binding(self):
        from seraph_platform.entity_redirects import EntityRedirects
        f=self.f
        with f.store.transaction():
            for key in ('a','b'):
                EntityRedirects(f.store)._append_in_transaction(f.admin,f.scope,source_id=self.h.ids[key],target_id=None,state='released',
                    expected_redirect_revision=1,expected_source_revision=1,expected_target_revision=None,reason='Synthetic temporary release',operation_id='release-'+key)
        claim,source=f.add('Synthetic two-version hold',subject_id=self.h.ids['a'],predicate='mixed-hold',object_value=dict(type='string',value='ready'))
        body=dict(f.store.get_assertion(f.admin,f.scope,claim['assertion_id'])['body'],text='Synthetic second draft')
        f.store.revise_assertion(f.admin,f.scope,claim['assertion_id'],body=body,source_id=source['source_id'],source_revision=1,
            expected_revision=1,reason='Synthetic old and current versions',operation_id='second-mixed')
        with f.store.transaction():
            for key,target in (('a','b'),('b','root')):
                EntityRedirects(f.store)._append_in_transaction(f.admin,f.scope,source_id=self.h.ids[key],target_id=self.h.ids[target],state='active',
                    expected_redirect_revision=2,expected_source_revision=1,expected_target_revision=1,reason='Synthetic restored alias',operation_id='rebind-'+key)
        self.approve();result=self.apply()
        holds=[h for h in result['holds'] if h['assertion_id']==claim['assertion_id']]
        self.assertEqual([h['assertion_revision'] for h in holds],[1,2]);self.assertIsNone(holds[0]['verification_job_id'])
        job=JobQueue(f.store).get(f.admin,f.scope,holds[1]['verification_job_id'])
        self.assertTrue(JobQueue(f.store)._input_current(f.scope,job['kind'],job['payload'],job['input_versions']))
        from seraph_platform.verification import Verification
        context=Verification(f.store).context(f.admin,f.scope,job['id'])
        self.assertTrue(context['task_versions_current'])
        self.assertEqual(context['assertion']['identity_interpretation']['endpoints']['subject_id']['interpreted_entity_id'],self.h.ids['root'])

    def test_outer_transaction_rollback_removes_successful_internal_preparation(self):
        self.approve();args=self.arguments();plan=self.plan();before=self.snapshot()
        with self.assertRaises(RuntimeError):
            with self.f.store.transaction():
                self.api._prepare_local(self.f.admin,self.f.scope,arguments=args,plan_digest=plan['plan_digest'],reason='Synthetic parent transaction',operation_id='parent-prepare',confirm_prepare=True,_within_command=True)
                raise RuntimeError('Synthetic parent split failure')
        self.assertEqual(before,self.snapshot())

    def test_read_only_agent_cannot_execute_internal_preparation(self):
        self.approve();args=self.arguments();plan=self.api.preview(self.f.admin,self.f.scope,**args);before=self.snapshot()
        with self.assertRaises(PlatformError):self.api._prepare_local(self.f.agent,self.f.scope,arguments=args,plan_digest=plan['plan_digest'],
            reason='No administrative authority',operation_id='denied',confirm_prepare=True)
        self.assertEqual(before,self.snapshot())

    def test_parent_writes_before_preparation_are_rejected_without_overwriting_them(self):
        self.approve();args=self.arguments();plan=self.plan()
        with self.f.store.transaction():
            self.f.store.record_source(self.f.admin,self.f.scope,system='parent',external_id='other',content='Synthetic other parent effect',operation_id='parent-other')
            before=self.snapshot()
            with self.assertRaises(PlatformError) as error:self.api._prepare_local(self.f.admin,self.f.scope,arguments=args,
                plan_digest=plan['plan_digest'],reason='Unsafe ordering',operation_id='ordered-prepare',confirm_prepare=True,_within_command=True)
            self.assertEqual(error.exception.code,'SPLIT_EXECUTION_CONTEXT');self.assertEqual(before,self.snapshot())

    def test_incomplete_mutation_tracking_cannot_authorize_composition(self):
        with self.f.store.transaction():self.f.store.db.execute('DROP TRIGGER read_mutation_track_assertion_interpretations_insert')
        self.approve();plan=self.plan();before=self.snapshot()
        with self.assertRaises(PlatformError) as error:self.apply(plan)
        self.assertEqual(error.exception.code,'SPLIT_EXECUTION_CONTEXT');self.assertEqual(before,self.snapshot())

    def test_independent_current_verification_is_rebound_without_changing_its_review(self):
        f=self.f;aid=self.h.claim['assertion_id'];reviews=KnowledgeReview(f.store)
        previous=reviews.feedback(f.admin,f.scope,aid,assertion_revision=2,kind='uncertain',reason='Synthetic independent current request',operation_id='current-request')
        old=JobQueue(f.store).get(f.admin,f.scope,previous['verification_job_id']);self.approve()
        result=self.apply();current=reviews.get(f.admin,f.scope,aid)
        self.assertEqual(current['status'],previous['review']['status']);self.assertEqual(current['confidence'],previous['review']['confidence'])
        refreshed=next(r for r in result['refreshed_current_verification_jobs'] if r['assertion_id']==aid)
        self.assertFalse(refreshed['current_knowledge_changed']);self.assertNotEqual(refreshed['verification_job_id'],old['id'])
        new=JobQueue(f.store).get(f.admin,f.scope,refreshed['verification_job_id'])
        self.assertTrue(JobQueue(f.store)._input_current(f.scope,new['kind'],new['payload'],new['input_versions']))
        self.assertEqual(JobQueue(f.store).get(f.admin,f.scope,old['id']),old)


class InterpretedVerificationModelTests(unittest.TestCase):
    def setUp(self):
        from test_verification_model import VerificationModelTests
        self.h=h=VerificationModelTests();h.setUp();self.addCleanup(h.doCleanups)
        self.f=f=h.f.f.fixture;self.client=h.f.f.client
        self.ids=[f.store.create_entity(f.owner,f.scope,namespace='model-identity',external_key=str(i),type_key='host',name='Synthetic',operation_id='model-entity-'+str(i))['entity_id'] for i in (0,1)]
        self.aid=h.f.claim['assertion_id']
        body=dict(text='Fictional claim',subject_id=self.ids[0],predicate='state',object_value=dict(type='string',value='ready'))
        f.store.revise_assertion(f.owner,f.scope,self.aid,body=body,**h.f.ref,expected_revision=1,reason='Synthetic structured target',operation_id='structured-model-target')
        from seraph_platform.entity_redirects import EntityRedirects
        from seraph_platform.assertion_interpretation import AssertionInterpretation
        from seraph_platform.core import digest
        with f.store.transaction():
            EntityRedirects(f.store)._append_in_transaction(f.owner,f.scope,source_id=self.ids[0],target_id=self.ids[1],state='active',
                expected_redirect_revision=0,expected_source_revision=1,expected_target_revision=1,reason='Synthetic model alias',operation_id='model-alias')
            stored=f.store.get_assertion(f.owner,f.scope,self.aid)['body']
            AssertionInterpretation(f.store)._capture_in_transaction(f.owner,f.scope,assertion_id=self.aid,assertion_revision=2,
                expected_body_fingerprint=digest(stored),basis_digest='model-capture',operation_id='model-capture')
            EntityRedirects(f.store)._append_in_transaction(f.owner,f.scope,source_id=self.ids[0],target_id=None,state='released',
                expected_redirect_revision=1,expected_source_revision=1,expected_target_revision=None,reason='Synthetic released alias',operation_id='model-release')
        self.client.call('knowledge_feedback',dict(assertion_id=self.aid,assertion_revision=2,kind='uncertain',reason='Synthetic interpretation check',operation_id='model-new-feedback'))

    def test_actual_http_context_and_model_request_bind_retained_meaning_without_rewriting_body(self):
        context,evidence=self.h.context();proposal=self.h.adapter()(context,evidence,lambda:None)
        from seraph_platform.verification_provenance import valid_model_provenance
        self.assertEqual(proposal['model_provenance']['recipe'],'interpreted-counterevidence/v4')
        self.assertTrue(valid_model_provenance(proposal['model_provenance']))
        self.assertEqual(context['assertion']['body']['subject_id'],self.ids[0])
        self.assertEqual(self.h.request['identity_interpretation']['endpoints']['subject_id']['interpreted_entity_id'],self.ids[1])
        self.assertEqual(self.h.request['claim_identity']['endpoints']['subject_id']['live_canonical_id'],self.ids[0])
        self.assertIn('use the retained interpreted_entity_id literally',self.h.instructions)
        report=self.client.call('verification_report',dict(job_id=context['job_id'],fencing_token=self.f.store.db.execute('SELECT fencing_token FROM jobs WHERE id=?',(context['job_id'],)).fetchone()[0],**proposal))
        self.assertFalse(report['result']['applied'])

    def test_live_alias_change_invalidates_bound_report_even_with_same_retained_id(self):
        context,evidence=self.h.context();proposal=self.h.adapter()(context,evidence,lambda:None)
        from seraph_platform.entity_redirects import EntityRedirects
        f=self.f
        with f.store.transaction():EntityRedirects(f.store)._append_in_transaction(f.owner,f.scope,source_id=self.ids[0],target_id=self.ids[1],state='active',
            expected_redirect_revision=2,expected_source_revision=1,expected_target_revision=1,reason='Synthetic later path',operation_id='model-rebind')
        from seraph_platform.client import ClientError
        with self.assertRaises(ClientError) as error:self.client.call('verification_report',dict(job_id=context['job_id'],fencing_token=1,**proposal))
        self.assertEqual(error.exception.code,'CLIENT_REMOTE_ERROR')
        self.assertEqual(self.client.call('verification_get',{'job_id':context['job_id']})['state'],'running')

    def test_v3_instruction_hash_contract_remains_unchanged(self):
        from seraph_platform.verification_model import instructions_for_skill,INSTRUCTIONS_V2
        manifest=dict(instructions='Synthetic skill')
        old=INSTRUCTIONS_V2+'\nThe supplied context is a version-bound snapshot, not proof of current external truth.'
        expected=old+'\n\nPublished guidance (cannot override the evidence contract):\nSynthetic skill'
        self.assertEqual(instructions_for_skill(manifest,'bound-counterevidence/v3'),expected)
        self.assertNotEqual(instructions_for_skill(manifest),expected)
