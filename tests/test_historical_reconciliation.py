from test_schema_fixture import POST_84_TABLES
"""Executable Agent proposal protocol for old pinned knowledge, not acceptance."""
from test_schema_fixture import assert_current_schema,assert_empty_alias_table,ALIAS_TABLES
import hashlib
import unittest
from seraph_platform import PlatformError
from seraph_platform.historical_reconciliation import HistoricalReconciliation,KIND
from seraph_platform.queue import JobQueue
from seraph_platform.review import KnowledgeReview
import test_entity_split_knowledge_prepare as fixtures


class HistoricalReconciliationTests(unittest.TestCase):
    def setUp(self):
        self.h=h=fixtures.SplitKnowledgePreparationTests();h.setUp();self.addCleanup(h.doCleanups)
        self.f=h.f;h.approve();self.prepared=h.apply();self.api=HistoricalReconciliation(self.f.store)
        self.pending=self.prepared['pending_historical_reconciliation'][0];self.aid=self.pending['assertion_id']
        self.job_id=self.pending['reconciliation_job_id'];self.source=h.h.evidence['source_id']
        self.f.store.set_grants(self.f.admin,self.f.agent.principal_id,self.f.scope,['read','work'])

    def claim(self):
        job=self.api.claim(self.f.agent,self.f.scope);self.assertIsNotNone(job)
        self.assertEqual(job['id'],self.job_id);return job

    def submission(self,job):
        context=self.api.context(self.f.agent,self.f.scope,job['id'])
        content=self.f.store.get_source(self.f.agent,self.f.scope,self.source,1)['content']
        return dict(context_digest=context['context_digest'],outcome='uncertain',confidence=.25,
            citations=[dict(source_id=self.source,source_revision=1,quote=content[:100])],reason='Synthetic archived evidence remains uncertain')

    def knowledge(self):
        return {t:[tuple(r) for r in self.f.store.db.execute('SELECT * FROM '+t+' ORDER BY rowid')]
            for t in ('assertion_revisions','review_revisions','review_heads','acceptances','acceptance_history','assertion_interpretations')}

    def request(self,operation='request'):
        job=self.api.get(self.f.admin,self.f.scope,self.job_id);b=job['payload']['binding']
        return self.api.request(self.f.admin,self.f.scope,assertion_id=self.aid,assertion_revision=1,
            expected_review_revision=b['selected_review_revision'],expected_acceptance_revision=b['acceptance']['revision'],operation_id=operation)

    def test_preparation_creates_claimable_historical_task_with_literal_interpretation(self):
        job=self.claim();context=self.api.context(self.f.agent,self.f.scope,job['id'])
        self.assertTrue(context['task_versions_current']);self.assertEqual(context['assertion']['revision'],1)
        self.assertEqual(context['assertion']['current_revision'],2);self.assertTrue(context['report_only'])
        self.assertEqual(context['assertion']['identity_interpretation']['endpoints']['subject_id']['interpreted_entity_id'],self.h.h.ids['root'])
        self.assertFalse(context['automatic_assessment_available'])

    def test_evidence_report_completes_only_proposal_and_exact_retry_is_stable(self):
        job=self.claim();args=self.submission(job);before=self.knowledge()
        result=self.api.report(self.f.agent,self.f.scope,job['id'],job['fencing_token'],**args)
        self.assertEqual(result['state'],'succeeded');self.assertTrue(result['result']['resolution_required'])
        self.assertFalse(result['result']['assessment_applied']);self.assertFalse(result['result']['acceptance_restored'])
        self.assertEqual(self.knowledge(),before)
        self.assertEqual(self.api.report(self.f.agent,self.f.scope,job['id'],job['fencing_token'],**args),result)
        self.assertEqual(self.knowledge(),before)

    def test_reusing_completion_with_other_submission_is_rejected(self):
        job=self.claim();args=self.submission(job)
        self.api.report(self.f.agent,self.f.scope,job['id'],job['fencing_token'],**args)
        with self.assertRaises(PlatformError) as error:self.api.report(self.f.agent,self.f.scope,job['id'],job['fencing_token'],**dict(args,reason='Another report'))
        self.assertEqual(error.exception.code,'COMPLETION_REUSED')

    def test_request_reuses_existing_generation_and_operation_receipt(self):
        one=self.request();two=self.request();three=self.request('another-operation')
        self.assertEqual(one,two);self.assertEqual(one['job_id'],self.job_id);self.assertEqual(three['job_id'],self.job_id)
        self.assertEqual(len(self.api.list(self.f.agent,self.f.scope)['items']),1)

    def test_history_list_filters_by_exact_assertion_before_pagination(self):
        result=self.api.list(self.f.agent,self.f.scope,assertion_id=self.aid,limit=1)
        self.assertEqual([v['job_id'] for v in result['items']],[self.job_id])
        self.assertEqual(self.api.list(self.f.agent,self.f.scope,assertion_id='unrelated')['items'],[])
        self.assertEqual(self.api.list(self.f.agent,self.f.scope,assertion_id=self.aid,after=self.job_id)['items'],[])

    def test_current_review_changes_do_not_stale_historical_selected_review(self):
        KnowledgeReview(self.f.store).feedback(self.f.admin,self.f.scope,self.aid,assertion_revision=2,
            kind='uncertain',reason='Independent current feedback',operation_id='current-extra-feedback')
        job=self.claim();self.assertTrue(self.api.context(self.f.agent,self.f.scope,job['id'])['task_versions_current'])

    def test_source_head_change_supersedes_old_generation_and_allows_explicit_refresh(self):
        job=self.claim();args=self.submission(job)
        self.f.store.record_source(self.f.admin,self.f.scope,system='test',external_id='1',content='Changed synthetic evidence',
            expected_revision=1,operation_id='source-change')
        self.assertFalse(self.api.context(self.f.agent,self.f.scope,job['id'])['task_versions_current'])
        result=self.api.report(self.f.agent,self.f.scope,job['id'],job['fencing_token'],**args)
        self.assertEqual(result['state'],'superseded');self.assertIsNone(result['result'])
        fresh=self.request('refresh');self.assertNotEqual(fresh['job_id'],job['id']);self.assertEqual(fresh['state'],'queued')

    def test_fabricated_quote_or_unattached_source_rolls_back_report(self):
        job=self.claim();args=self.submission(job);before=self.knowledge()
        for citation in (dict(source_id=self.source,source_revision=1,quote='not present in source'),
                         dict(source_id='unattached-source',source_revision=1,quote='nothing')):
            with self.assertRaises(PlatformError) as error:self.api.report(self.f.agent,self.f.scope,job['id'],job['fencing_token'],**dict(args,citations=[citation]))
            self.assertEqual(error.exception.code,'EVIDENCE_INVALID')
        self.assertEqual(self.api.get(self.f.agent,self.f.scope,job['id'])['state'],'running');self.assertEqual(self.knowledge(),before)

    def test_expired_or_foreign_worker_lease_cannot_report(self):
        job=self.claim();args=self.submission(job)
        with self.assertRaises(PlatformError) as error:self.api.report(self.f.admin,self.f.scope,job['id'],job['fencing_token'],**args)
        self.assertEqual(error.exception.code,'STALE_LEASE')
        now=self.f.store.clock();self.f.store.clock=lambda:now+61
        with self.assertRaises(PlatformError) as error:self.api.report(self.f.agent,self.f.scope,job['id'],job['fencing_token'],**args)
        self.assertEqual(error.exception.code,'STALE_LEASE')

    def test_scope_and_role_checks_precede_task_access(self):
        private=self.f.store.create_scope(self.f.admin,'Private task scope')
        with self.assertRaises(PlatformError):self.api.context(self.f.agent,private,self.job_id)
        self.f.store.set_grants(self.f.admin,self.f.agent.principal_id,self.f.scope,['read'])
        self.assertEqual(len(self.api.list(self.f.agent,self.f.scope)['items']),1)
        with self.assertRaises(PlatformError):self.api.claim(self.f.agent,self.f.scope)
        with self.assertRaises(PlatformError):self.api.request(self.f.agent,self.f.scope,assertion_id=self.aid,assertion_revision=1,
            expected_review_revision=self.pending['review_revision'],expected_acceptance_revision=2,operation_id='read-only-request')
        self.f.store.set_grants(self.f.admin,self.f.agent.principal_id,self.f.scope,['work'])
        with self.assertRaises(PlatformError):self.api.claim(self.f.agent,self.f.scope)
        self.assertEqual(self.api.get(self.f.admin,self.f.scope,self.job_id)['state'],'queued')

    def test_changed_historical_selected_review_invalidates_old_task(self):
        job=self.claim();args=self.submission(job)
        with self.f.store.transaction():KnowledgeReview(self.f.store)._write(self.f.admin,self.f.scope,self.aid,1,'needs_review',None,
            'Synthetic new historical review',[],'new-historical-review')
        self.assertFalse(self.api.context(self.f.agent,self.f.scope,job['id'])['task_versions_current'])
        result=self.api.report(self.f.agent,self.f.scope,job['id'],job['fencing_token'],**args)
        self.assertEqual(result['state'],'superseded')

    def test_generic_malformed_task_cannot_be_claimed_as_historical_work(self):
        bad=JobQueue(self.f.store).enqueue(self.f.admin,self.f.scope,kind=KIND,dedupe_key='bad-historical',payload={},input_versions=[])
        self.assertEqual(bad['state'],'superseded')
        item=next(i for i in self.api.list(self.f.agent,self.f.scope)['items'] if i['job_id']==bad['id'])
        self.assertFalse(item['task_payload_valid'])
        with self.assertRaises(PlatformError):self.api.context(self.f.agent,self.f.scope,bad['id'])

    def test_typed_score_revision_and_quote_limits_are_strict(self):
        job=self.claim();args=self.submission(job)
        for extra in (dict(confidence=True),dict(confidence=float('nan')),dict(citations=[]),
                dict(citations=[dict(source_id=self.source,source_revision=True,quote='x')]),
                dict(citations=[dict(source_id=self.source,source_revision=1,quote=' '*300+'x')])):
            with self.assertRaises(PlatformError):self.api.report(self.f.agent,self.f.scope,job['id'],job['fencing_token'],**dict(args,**extra))

    def test_new_protocol_is_discoverable_and_credential_ceiling_stays_enforced(self):
        from seraph_platform.service import ToolService,Credential
        credential=Credential(hashlib.sha256(b'synthetic-historical-token').hexdigest(),self.f.admin.principal_id,
            frozenset([self.f.scope]),self.f.store.clock()+60,permissions=frozenset(['read']))
        service=ToolService(self.f.store,[credential]);tools={t['name']:t for t in service.descriptors()}
        self.assertEqual(tools['historical_review_report']['inputSchema']['properties']['citations']['maxItems'],4)
        self.assertNotIn('apply_assessment',tools['historical_review_report']['inputSchema']['properties'])
        cap=service.call(credential,'memory_capabilities',dict(scope_id=self.f.scope))
        self.assertIn('historical_review_context',str(cap))
        self.assertTrue(service.call(credential,'historical_review_context',dict(scope_id=self.f.scope,job_id=self.job_id))['report_only'])
        with self.assertRaises(PlatformError):service.call(credential,'historical_review_claim',dict(scope_id=self.f.scope))

    def test_uncited_uncertain_zero_proposal_is_supported_without_truth_changes(self):
        job=self.claim();args=self.submission(job);before=self.knowledge()
        result=self.api.report(self.f.agent,self.f.scope,job['id'],job['fencing_token'],**dict(args,citations=[],confidence=0))
        self.assertEqual(result['state'],'succeeded');self.assertEqual(result['result']['submission']['citations'],[])
        self.assertTrue(result['result']['resolution_required']);self.assertEqual(before,self.knowledge())

    def test_uncited_verified_or_rejected_proposals_are_rejected(self):
        job=self.claim();args=self.submission(job)
        for outcome in ('verified','rejected'):
            with self.assertRaises(PlatformError) as error:self.api.report(self.f.agent,self.f.scope,job['id'],job['fencing_token'],
                **dict(args,citations=[],confidence=0,outcome=outcome))
            self.assertEqual(error.exception.code,'EVIDENCE_INVALID')

    def test_late_report_event_failure_rolls_back_completion(self):
        from unittest.mock import patch
        job=self.claim();args=self.submission(job);before=self.knowledge()
        with patch.object(self.f.store,'_event',side_effect=RuntimeError('Synthetic report event failure')):
            with self.assertRaises(RuntimeError):self.api.report(self.f.agent,self.f.scope,job['id'],job['fencing_token'],**args)
        self.assertEqual(self.api.get(self.f.agent,self.f.scope,job['id'])['state'],'running');self.assertEqual(before,self.knowledge())

    def test_local_source_stop_suppresses_archived_report_and_exact_retry(self):
        job=self.claim();args=self.submission(job)
        self.api.report(self.f.agent,self.f.scope,job['id'],job['fencing_token'],**args)
        from seraph_platform.forgetting_requests import ForgettingRequests
        from seraph_platform.forgetting_stop import ForgettingStop
        requests=ForgettingRequests(self.f.store);review=requests.plans.preview(self.f.admin,self.f.scope,source_id=self.source)
        request=requests.record(self.f.admin,self.f.scope,review=review,reason='Stop synthetic report source',operation_id='forget-history',confirm_record_only=True)
        ForgettingStop(requests).apply(self.f.admin,self.f.scope,request_id=request['receipt']['request_id'],expected_revision=1,review=review,
            reason='Synthetic source use stop',operation_id='stop-history',confirm_local_stop=True)
        after=self.api.get(self.f.agent,self.f.scope,job['id'])
        self.assertTrue(after['result']['content_suppressed']);self.assertNotIn(args['citations'][0]['quote'],str(after))
        retried=self.api.report(self.f.agent,self.f.scope,job['id'],job['fencing_token'],**args)
        self.assertTrue(retried['result']['content_suppressed']);self.assertNotIn(args['citations'][0]['quote'],str(retried))
        preview=self.api.resolution_preview(self.f.agent,self.f.scope,job['id'])
        self.assertIn('SOURCE_USE_BLOCKED',preview['blockers'])
        self.assertIsNone(preview['proposal_outcome']);self.assertIsNone(preview['report_digest'])
        self.assertNotIn(args['citations'][0]['quote'],str(preview))

    def test_resolution_preview_is_stable_read_only_and_never_authorizes_score(self):
        pending=self.api.resolution_preview(self.f.agent,self.f.scope,self.job_id)
        self.assertIn('REPORT_UNAVAILABLE',pending['blockers'])
        job=self.claim();args=dict(self.submission(job),outcome='verified',confidence=1)
        self.api.report(self.f.agent,self.f.scope,job['id'],job['fencing_token'],**args)
        before=self.knowledge()
        one=self.api.resolution_preview(self.f.agent,self.f.scope,job['id'])
        self.assertEqual(one,self.api.resolution_preview(self.f.agent,self.f.scope,job['id']))
        self.assertEqual(one['proposal_outcome'],'verified');self.assertTrue(one['task_versions_current'])
        self.assertFalse(one['execution_available']);self.assertFalse(one['acceptance_restored'])
        self.assertEqual(one['blockers'],['INDEPENDENT_RESOLUTION_REQUIRED'])
        self.assertEqual(before,self.knowledge())

    def test_resolution_preview_detects_historical_review_change(self):
        job=self.claim();args=self.submission(job)
        self.api.report(self.f.agent,self.f.scope,job['id'],job['fencing_token'],**args)
        before=self.api.resolution_preview(self.f.agent,self.f.scope,job['id'])
        with self.f.store.transaction():
            KnowledgeReview(self.f.store)._write(self.f.admin,self.f.scope,self.aid,1,'needs_review',None,
                'Synthetic additional historical review',[],'preview-history-change')
        after=self.api.resolution_preview(self.f.agent,self.f.scope,job['id'])
        self.assertIn('HISTORICAL_INPUTS_CHANGED',after['blockers'])
        self.assertNotEqual(before['preview_digest'],after['preview_digest'])

    def resolution(self):
        job=self.claim();self.api.report(self.f.agent,self.f.scope,job['id'],job['fencing_token'],**self.submission(job))
        preview=self.api.resolution_preview(self.f.admin,self.f.scope,job['id'])
        return dict(preview_digest=preview['preview_digest'],status='verified',confidence=.8,
            evidence=[dict(source_id=self.source,source_revision=1)],reason='Independent synthetic historical assessment',operation_id='resolve-history')

    def test_independent_resolution_updates_only_selected_history_and_replays(self):
        args=self.resolution();before=self.knowledge()
        review=KnowledgeReview(self.f.store)
        current_before=review.get(self.f.admin,self.f.scope,self.aid,assertion_revision=2)
        result=self.api.resolve(self.f.admin,self.f.scope,self.job_id,**args)
        self.assertTrue(result['assessment_applied']);self.assertFalse(result['acceptance_restored'])
        self.assertEqual(result['assertion_revision'],1)
        after=self.knowledge()
        for table in ('assertion_revisions','acceptances','acceptance_history','assertion_interpretations'):
            self.assertEqual(before[table],after[table])
        self.assertEqual(review.get(self.f.admin,self.f.scope,self.aid,assertion_revision=1)['status'],'verified')
        current_after=review.get(self.f.admin,self.f.scope,self.aid,assertion_revision=2)
        for key in ('status','confidence','selected_review_revision','current_assertion_revision'):
            self.assertEqual(current_before[key],current_after[key])
        self.assertEqual(self.api.resolve(self.f.admin,self.f.scope,self.job_id,**args),result)
        self.assertEqual(self.knowledge(),after)
        with self.assertRaises(PlatformError) as error:self.api.resolve(self.f.admin,self.f.scope,self.job_id,**dict(args,confidence=.9))
        self.assertEqual(error.exception.code,'OPERATION_REUSED')

    def test_reporter_cannot_resolve_even_with_accept_permission(self):
        args=self.resolution();self.f.store.set_grants(self.f.admin,self.f.agent.principal_id,self.f.scope,['read','write','work','accept'])
        before=self.knowledge()
        with self.assertRaises(PlatformError) as error:self.api.resolve(self.f.agent,self.f.scope,self.job_id,**args)
        self.assertEqual(error.exception.code,'INDEPENDENT_RESOLUTION_REQUIRED');self.assertEqual(self.knowledge(),before)

    def test_resolution_rejects_stale_preview_and_unattached_evidence(self):
        args=self.resolution();before=self.knowledge()
        for changed in (dict(preview_digest='0'*64),dict(evidence=[dict(source_id='unattached',source_revision=1)])):
            with self.assertRaises(PlatformError):self.api.resolve(self.f.admin,self.f.scope,self.job_id,**dict(args,**changed))
            self.assertEqual(self.knowledge(),before)

    def test_resolution_late_failure_rolls_back_review_and_receipt(self):
        from unittest.mock import patch
        args=self.resolution();before=self.knowledge();event=self.f.store._event
        def injected(*a,**kw):
            if a[4]=='historical.review_resolved':raise RuntimeError('Synthetic resolution failure')
            return event(*a,**kw)
        with patch.object(self.f.store,'_event',side_effect=injected):
            with self.assertRaises(RuntimeError):self.api.resolve(self.f.admin,self.f.scope,self.job_id,**args)
        self.assertEqual(self.knowledge(),before)
        self.assertTrue(self.api.resolve(self.f.admin,self.f.scope,self.job_id,**args)['assessment_applied'])

    def test_resolution_service_contract_and_credential_ceiling(self):
        from seraph_platform.service import ToolService,Credential
        args=self.resolution();before=self.knowledge()
        def credential(permissions):
            return Credential(hashlib.sha256(b'synthetic-resolution-token').hexdigest(),self.f.admin.principal_id,
                frozenset([self.f.scope]),self.f.store.clock()+60,permissions=frozenset(permissions))
        restricted=credential(['read','write']);service=ToolService(self.f.store,[restricted])
        schema=next(t for t in service.descriptors() if t['name']=='historical_review_resolve')['inputSchema']
        self.assertEqual(schema['properties']['status']['enum'],['verified','rejected'])
        self.assertEqual(schema['properties']['evidence']['maxItems'],98)
        with self.assertRaises(PlatformError):service.call(restricted,'historical_review_resolve',dict(scope_id=self.f.scope,job_id=self.job_id,**args))
        self.assertEqual(self.knowledge(),before)
        approved=credential(['read','write','accept']);service=ToolService(self.f.store,[approved])
        result=service.call(approved,'historical_review_resolve',dict(scope_id=self.f.scope,job_id=self.job_id,**args))
        self.assertTrue(result['assessment_applied']);self.assertFalse(result['acceptance_restored'])

    def restoration(self):
        self.api.resolve(self.f.admin,self.f.scope,self.job_id,**self.resolution())
        preview=self.api.acceptance_preview(self.f.admin,self.f.scope,self.job_id)
        self.assertTrue(preview['ready'],preview)
        return dict(preview_digest=preview['preview_digest'],reason='Explicit synthetic historical restoration',operation_id='restore-history')

    def test_restoration_requires_explicit_command_and_preserves_current_l2(self):
        args=self.restoration();before=self.knowledge()
        result=self.api.restore_acceptance(self.f.admin,self.f.scope,self.job_id,**args)
        self.assertTrue(result['acceptance_restored']);self.assertEqual(result['acceptance']['accepted_revision'],1)
        after=self.knowledge()
        for table in ('assertion_revisions','review_revisions','review_heads','assertion_interpretations'):
            self.assertEqual(before[table],after[table])
        self.assertEqual(self.f.store.get_accepted(self.f.admin,self.f.scope,self.aid)['revision'],1)
        self.assertEqual(self.api.restore_acceptance(self.f.admin,self.f.scope,self.job_id,**args),result)
        self.assertEqual(self.knowledge(),after)
        self.assertFalse(self.api.acceptance_preview(self.f.admin,self.f.scope,self.job_id)['ready'])

    def test_restoration_rejects_unresolved_report_and_reporter_identity(self):
        preview=self.api.acceptance_preview(self.f.admin,self.f.scope,self.job_id)
        self.assertFalse(preview['ready']);before=self.knowledge()
        with self.assertRaises(PlatformError):self.api.restore_acceptance(self.f.admin,self.f.scope,self.job_id,
            preview_digest=preview['preview_digest'],reason='Not yet resolved',operation_id='premature-restore')
        self.assertEqual(before,self.knowledge())
        args=self.restoration();self.f.store.set_grants(self.f.admin,self.f.agent.principal_id,self.f.scope,['read','write','work','accept'])
        with self.assertRaises(PlatformError) as error:self.api.restore_acceptance(self.f.agent,self.f.scope,self.job_id,**args)
        self.assertEqual(error.exception.code,'INDEPENDENT_RESOLUTION_REQUIRED')

    def test_restoration_detects_changed_review_and_rejects_old_preview(self):
        args=self.restoration()
        with self.f.store.transaction():
            KnowledgeReview(self.f.store)._write(self.f.admin,self.f.scope,self.aid,1,'rejected',0,
                'Synthetic contrary evidence',[],'reject-before-restore')
        before=self.knowledge();preview=self.api.acceptance_preview(self.f.admin,self.f.scope,self.job_id)
        self.assertFalse(preview['ready'])
        with self.assertRaises(PlatformError):self.api.restore_acceptance(self.f.admin,self.f.scope,self.job_id,**args)
        self.assertEqual(before,self.knowledge())

    def test_restoration_late_failure_rolls_back_native_acceptance_and_child_receipt(self):
        from unittest.mock import patch
        args=self.restoration();before=self.knowledge();event=self.f.store._event
        def injected(*a,**kw):
            if a[4]=='historical.acceptance_restored':raise RuntimeError('Synthetic restoration failure')
            return event(*a,**kw)
        with patch.object(self.f.store,'_event',side_effect=injected):
            with self.assertRaises(RuntimeError):self.api.restore_acceptance(self.f.admin,self.f.scope,self.job_id,**args)
        self.assertEqual(before,self.knowledge())
        self.assertFalse(self.f.store.db.execute('SELECT 1 FROM operations WHERE operation_id=?',(args['operation_id']+':accept',)).fetchone())
        self.assertTrue(self.api.restore_acceptance(self.f.admin,self.f.scope,self.job_id,**args)['acceptance_restored'])

    def test_restoration_binding_detects_source_change_even_with_a_fresh_preview(self):
        args=self.restoration()
        self.f.store.record_source(self.f.admin,self.f.scope,system='test',external_id='1',content='Synthetic changed resolution source',
            expected_revision=1,operation_id='change-after-resolution')
        preview=self.api.acceptance_preview(self.f.admin,self.f.scope,self.job_id)
        self.assertIn('RESOLUTION_INPUTS_CHANGED',preview['blockers']);self.assertFalse(preview['ready'])
        before=self.knowledge()
        with self.assertRaises(PlatformError):self.api.restore_acceptance(self.f.admin,self.f.scope,self.job_id,
            **dict(args,preview_digest=preview['preview_digest']))
        self.assertEqual(before,self.knowledge())

    def test_restoration_never_overwrites_acceptance_of_another_revision(self):
        args=self.restoration()
        acceptance=self.f.store.db.execute('SELECT revision FROM acceptances WHERE scope_id=? AND assertion_id=?',(self.f.scope,self.aid)).fetchone()[0]
        self.f.store.accept(self.f.admin,self.f.scope,self.aid,assertion_revision=2,expected_assertion_revision=2,
            expected_acceptance_revision=acceptance,status='disputed',reason='Separate candidate selection',operation_id='select-other-version')
        preview=self.api.acceptance_preview(self.f.admin,self.f.scope,self.job_id)
        self.assertIn('DISPUTED_HISTORICAL_ACCEPTANCE_REQUIRED',preview['blockers'])
        before=self.knowledge()
        with self.assertRaises(PlatformError):self.api.restore_acceptance(self.f.admin,self.f.scope,self.job_id,**args)
        self.assertEqual(before,self.knowledge())

    def test_restoration_rejects_preoccupied_child_operation(self):
        args=self.restoration()
        self.f.store._command(self.f.admin,self.f.scope,'accept',args['operation_id']+':accept','synthetic.placeholder',{},lambda:dict(occupied=True))
        before=self.knowledge()
        with self.assertRaises(PlatformError) as error:self.api.restore_acceptance(self.f.admin,self.f.scope,self.job_id,**args)
        self.assertEqual(error.exception.code,'OPERATION_REUSED');self.assertEqual(before,self.knowledge())

    def test_restoration_tool_contract_and_read_only_credential(self):
        from seraph_platform.service import ToolService,Credential
        args=self.restoration();before=self.knowledge()
        restricted=Credential(hashlib.sha256(b'synthetic-restoration-token').hexdigest(),self.f.admin.principal_id,
            frozenset([self.f.scope]),self.f.store.clock()+60,permissions=frozenset(['read']))
        service=ToolService(self.f.store,[restricted])
        preview=service.call(restricted,'historical_acceptance_preview',dict(scope_id=self.f.scope,job_id=self.job_id))
        self.assertTrue(preview['ready'])
        with self.assertRaises(PlatformError):service.call(restricted,'historical_acceptance_restore',dict(scope_id=self.f.scope,job_id=self.job_id,**args))
        self.assertEqual(before,self.knowledge())
        tools={t['name']:t for t in service.descriptors()}
        self.assertEqual(tools['historical_acceptance_restore']['inputSchema']['properties']['preview_digest']['pattern'],'^[0-9a-f]{64}$')

    def test_resolution_rejects_invalid_scores_and_duplicate_refs_without_mutation(self):
        args=self.resolution();before=self.knowledge()
        for changed in (dict(confidence=True),dict(confidence=float('inf')),dict(status='needs_review'),
                dict(evidence=[]),dict(evidence=args['evidence']*2)):
            with self.assertRaises(PlatformError):self.api.resolve(self.f.admin,self.f.scope,self.job_id,**dict(args,**changed))
            self.assertEqual(self.knowledge(),before)

    def test_authenticated_http_and_mcp_execute_historical_proposal_protocol(self):
        import http.client,json,secrets,threading
        from seraph_platform.service import ToolService,Credential,local_server
        token=secrets.token_urlsafe(32)
        credential=Credential(hashlib.sha256(token.encode()).hexdigest(),self.f.agent.principal_id,frozenset([self.f.scope]),
            self.f.store.clock()+60,permissions=frozenset(['read','work']))
        server=local_server(ToolService(self.f.store,[credential]));thread=threading.Thread(target=server.serve_forever,kwargs={'poll_interval':.01},daemon=True);thread.start()
        def send(path,body,auth=True):
            conn=http.client.HTTPConnection(*server.server_address,timeout=10)
            try:
                headers={'Content-Type':'application/json','Accept':'application/json, text/event-stream'}
                if auth:headers['Authorization']='Bearer '+token
                conn.request('POST',path,body=json.dumps(body),headers=headers);response=conn.getresponse()
                return response.status,json.loads(response.read())
            finally:conn.close()
        try:
            status,value=send('/v1/tools/call',dict(name='historical_review_claim',arguments=dict(scope_id=self.f.scope)))
            self.assertEqual(status,200);job=value['result'];self.assertEqual(job['id'],self.job_id)
            status,renewed=send('/v1/tools/call',dict(name='historical_review_heartbeat',arguments=dict(scope_id=self.f.scope,
                job_id=job['id'],fencing_token=job['fencing_token'],lease_seconds=120)))
            self.assertEqual(status,200);self.assertEqual(renewed['result']['fencing_token'],job['fencing_token'])
            self.assertGreater(renewed['result']['lease_until'],job['lease_until'])
            status,value=send('/mcp',dict(jsonrpc='2.0',id=1,method='tools/call',params=dict(name='historical_review_context',arguments=dict(scope_id=self.f.scope,job_id=job['id']))))
            self.assertEqual(status,200);self.assertFalse(value['result']['isError']);context=json.loads(value['result']['content'][0]['text'])
            self.assertTrue(context['task_versions_current']);args=dict(self.submission(job),context_digest=context['context_digest'])
            before=self.knowledge()
            status,value=send('/mcp',dict(jsonrpc='2.0',id=2,method='tools/call',params=dict(name='historical_review_report',arguments=dict(scope_id=self.f.scope,job_id=job['id'],fencing_token=job['fencing_token'],**args))))
            self.assertEqual(status,200);self.assertFalse(value['result']['isError'])
            report=json.loads(value['result']['content'][0]['text']);self.assertEqual(report['state'],'succeeded')
            self.assertTrue(report['result']['resolution_required']);self.assertEqual(self.knowledge(),before)
            status,value=send('/mcp',dict(jsonrpc='2.0',id=3,method='tools/call',params=dict(
                name='historical_review_resolution_preview',arguments=dict(scope_id=self.f.scope,job_id=job['id']))))
            self.assertEqual(status,200);self.assertFalse(value['result']['isError'])
            preview=json.loads(value['result']['content'][0]['text'])
            self.assertTrue(preview['task_versions_current']);self.assertFalse(preview['execution_available'])
            self.assertEqual(self.knowledge(),before)
            self.assertEqual(send('/v1/tools/call',dict(name='historical_review_get',arguments=dict(scope_id=self.f.scope,job_id=job['id'])),auth=False)[0],401)
            self.assertEqual(send('/v1/tools/call',dict(name='historical_review_resolution_preview',arguments=dict(scope_id=self.f.scope,job_id=job['id'])),auth=False)[0],401)
        finally:server.shutdown();thread.join(5);server.server_close()

    def test_stale_request_cas_does_not_create_another_task(self):
        before=[tuple(r) for r in self.f.store.db.execute('SELECT * FROM jobs ORDER BY id')]
        with self.assertRaises(PlatformError) as error:self.api.request(self.f.admin,self.f.scope,assertion_id=self.aid,assertion_revision=1,
            expected_review_revision=self.pending['review_revision']+1,expected_acceptance_revision=2,operation_id='stale-request')
        self.assertEqual(error.exception.code,'REVISION_CONFLICT')
        self.assertEqual(before,[tuple(r) for r in self.f.store.db.execute('SELECT * FROM jobs ORDER BY id')])

    def test_failed_historical_enqueue_rolls_back_all_preparation_effects(self):
        from unittest.mock import patch
        h=fixtures.SplitKnowledgePreparationTests();h.setUp();self.addCleanup(h.doCleanups);h.approve();plan=h.plan();before=h.snapshot()
        with patch.object(HistoricalReconciliation,'_request',side_effect=RuntimeError('Synthetic historical queue failure')):
            with self.assertRaises(RuntimeError):h.apply(plan)
        self.assertEqual(before,h.snapshot())

    def test_historical_heartbeat_preserves_context_and_fences_stale_inputs(self):
        job=self.claim();context=self.api.context(self.f.agent,self.f.scope,job['id'])
        renewed=self.api.heartbeat(self.f.agent,self.f.scope,job['id'],job['fencing_token'],lease_seconds=120)
        self.assertGreater(renewed['lease_until'],job['lease_until'])
        self.assertEqual(self.api.context(self.f.agent,self.f.scope,job['id'])['context_digest'],context['context_digest'])
        self.f.store.record_source(self.f.admin,self.f.scope,system='test',external_id='1',content='Synthetic changed heartbeat source',
            expected_revision=1,operation_id='heartbeat-source-change')
        superseded=self.api.heartbeat(self.f.agent,self.f.scope,job['id'],job['fencing_token'])
        self.assertEqual(superseded['state'],'superseded');self.assertIsNone(superseded['lease_until'])
        self.assertGreater(superseded['fencing_token'],job['fencing_token'])

    def test_verified_high_score_is_still_only_a_proposal(self):
        job=self.claim();args=self.submission(job);before=self.knowledge()
        result=self.api.report(self.f.agent,self.f.scope,job['id'],job['fencing_token'],**dict(args,outcome='verified',confidence=1))
        self.assertEqual(result['state'],'succeeded');self.assertTrue(result['result']['report_only'])
        self.assertFalse(result['result']['assessment_applied']);self.assertFalse(result['result']['acceptance_restored'])
        self.assertEqual(before,self.knowledge())


class ReconciliationIndexMigrationTests(unittest.TestCase):
    def setUp(self):
        self.h=HistoricalReconciliationTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f

    def historical(self):
        import sqlite3
        from contextlib import closing
        from test_schema_fixture import without_reconciliation_index_schema
        path=self.f.store.path.parent/'historical72-task-index.db'
        with closing(sqlite3.connect(path)) as db:
            self.f.store.db.backup(db);without_reconciliation_index_schema(db)
            db.execute("UPDATE platform_meta SET value='72' WHERE key='schema_version'");db.commit()
        return path

    def snapshot(self,path):
        import sqlite3
        from contextlib import closing
        with closing(sqlite3.connect(path)) as db:
            return (list(db.execute('SELECT type,name,sql FROM sqlite_master ORDER BY name')),
                {name:list(db.execute('SELECT * FROM "'+name+'"')) for name, in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchall()})

    def test_nonempty72_upgrade_preserves_rows_ids_inode_and_uses_expanded_target_index(self):
        from contextlib import closing
        from seraph_platform import PlatformStore
        path=self.historical();before=self.snapshot(path);inode=path.stat().st_ino
        with closing(PlatformStore(path,clock=self.f.store.clock)) as store:
            assert_current_schema(self,store);assert_empty_alias_table(self,store);self.assertEqual(inode,path.stat().st_ino)
            after=self.snapshot(path);excluded={'scope_mutation_epochs','platform_meta','read_mutation_events'}|ALIAS_TABLES|POST_84_TABLES|{'read_evidence_generation'}
            self.assertEqual(set(after[1])-set(before[1]),{'scope_mutation_epochs'}|ALIAS_TABLES|POST_84_TABLES)
            for table in POST_84_TABLES:self.assertEqual(after[1][table],[])
            self.assertEqual(after[1]['read_evidence_generation'],[(1,before[1]['read_evidence_generation'][0][1]+1)])  # Core86 invalidation
            self.assertEqual({k:v for k,v in before[1].items() if k not in excluded},{k:v for k,v in after[1].items() if k not in excluded})
            self.assertEqual(store.db.execute('PRAGMA integrity_check').fetchone()[0],'ok');self.assertFalse(store.db.execute('PRAGMA foreign_key_check').fetchall())
            context=HistoricalReconciliation(store).context(self.f.agent,self.f.scope,self.h.job_id)
            self.assertTrue(context['task_versions_current'])
            plan=[r['detail'] for r in store.db.execute("""EXPLAIN QUERY PLAN SELECT id FROM jobs WHERE scope_id=?
                AND state IN ('queued','running','retry_wait') AND kind IN ('knowledge.embed','knowledge.verify','knowledge.adjudicate','knowledge.reconcile')
                AND json_extract(payload_json,'$.assertion_id')=?""",(self.f.scope,self.h.aid))]
            self.assertTrue(any('evidence_task_targets' in r and '<expr>=?' in r for r in plan),plan)
        stable=self.snapshot(path)
        with closing(PlatformStore(path)):pass
        self.assertEqual(stable,self.snapshot(path))

    def test_failed73_rebuild_rolls_back_the_original_index_and_metadata(self):
        from pathlib import Path
        from unittest.mock import patch
        from seraph_platform import PlatformStore
        path=self.historical();before=self.snapshot(path);native=Path.read_text
        def broken(p,*args,**kw):
            value=native(p,*args,**kw)
            return value+'\nCREATE TABLE incomplete(' if p.name=='migration_v73.sql' else value
        with patch.object(Path,'read_text',broken),self.assertRaises(PlatformError):PlatformStore(path)
        self.assertEqual(before,self.snapshot(path))

    def test_changed73_checksum_is_not_silently_adopted(self):
        from pathlib import Path
        from unittest.mock import patch
        from seraph_platform import PlatformStore
        from contextlib import closing
        path=self.historical()
        with closing(PlatformStore(path)):pass
        before=self.snapshot(path);native=Path.read_text
        def changed(p,*args,**kw):
            value=native(p,*args,**kw)
            return value+'\n-- unrelated migration replacement\n' if p.name=='migration_v73.sql' else value
        with patch.object(Path,'read_text',changed),self.assertRaises(PlatformError) as error:PlatformStore(path)
        self.assertEqual(error.exception.code,'SCHEMA_VERSION');self.assertEqual(before,self.snapshot(path))
