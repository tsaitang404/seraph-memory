"""A real leased two-stage review loop over the persistent database."""
import unittest
from test_knowledge_review import ReviewTests
from seraph_platform.verification import Verification
from seraph_platform import Session, PlatformError


class VerificationTests(ReviewTests):
    def setUp(self):
        super().setUp()
        self.verification=Verification(self.store)
        self.feedback()
        self.other=Session(self.store.provision_principal(self.admin,'Other worker'))
        self.store.set_grants(self.admin,self.other.principal_id,self.scope,['read','work'])

    def test_context_is_read_only_and_reports_stale_versions(self):
        job=self.verification.claim(self.agent,self.scope)
        before=self.store.db.total_changes
        context=self.verification.context(self.agent,self.scope,job['id'])
        self.assertTrue(context['task_versions_current'])
        self.assertEqual(context['assertion']['assertion_id'],self.id)
        self.assertFalse(context['verified_contradiction'])
        self.assertTrue(context['structural_conflicts']['complete'])
        self.assertEqual(self.store.db.total_changes,before)
        self.store.revise_assertion(self.admin,self.scope,self.id,body={'text':'changed'},source_id=self.source['source_id'],source_revision=1,expected_revision=1,reason='Correction',operation_id='context-correct')
        context=self.verification.context(self.agent,self.scope,job['id'])
        self.assertFalse(context['task_versions_current'])
        self.assertEqual(context['assertion']['current_revision'],2)
        outsider=Session(self.store.provision_principal(self.admin,'No scope'))
        with self.assertRaises(PlatformError):
            self.verification.context(outsider,self.scope,job['id'])

    def test_summary_preserves_stored_states_without_claim_or_health_inference(self):
        before=self.store.db.total_changes
        first=self.verification.summary(self.agent,self.scope)
        self.assertEqual(first['stages']['verify']['counts']['queued'],1)
        self.assertEqual(first['stages']['verify']['due_waiting'],1)
        self.assertEqual(first['stages']['adjudicate']['total'],0)
        self.assertTrue(first['stored_counts_only']);self.assertFalse(first['executor_observed'])
        self.assertFalse(first['current_inputs_checked']);self.assertEqual(first['local_delivery_status'],'not_observed')
        self.assertEqual(self.store.db.total_changes,before)
        job=self.verification.claim(self.agent,self.scope)
        original=self.store.clock;self.store.clock=lambda:original()+4000
        self.addCleanup(setattr,self.store,'clock',original)
        before=self.store.db.total_changes
        later=self.verification.summary(self.agent,self.scope)
        self.assertEqual(later['stages']['verify']['counts']['running'],1)
        self.assertEqual(later['stages']['verify']['expired_leases'],1)
        self.assertEqual(self.store.db.total_changes,before)
        self.assertEqual(self.verification.get(self.agent,self.scope,job['id'])['state'],'running')

    def test_summary_scope_and_cancelled_filter_match_queue(self):
        empty=self.store.create_scope(self.admin,'Empty summary scope')
        self.assertEqual(self.verification.summary(self.admin,empty)['stages']['verify']['total'],0)
        with self.assertRaises(PlatformError):self.verification.summary(self.other,empty)
        job=self.verification.list(self.agent,self.scope)['items'][0]
        self.verification.queue.cancel(self.admin,self.scope,job['id'])
        rows=self.verification.list(self.agent,self.scope,state='cancelled')['items']
        self.assertEqual([row['id'] for row in rows],[job['id']])
        self.assertEqual(self.verification.summary(self.agent,self.scope)['stages']['verify']['counts']['cancelled'],1)

    def test_summary_ages_follow_due_and_lease_boundaries_without_mutating_jobs(self):
        queue=self.verification.queue;start=self.store.clock()
        def stage(name='verify'):
            before=self.store.db.total_changes
            result=self.verification.summary(self.agent,self.scope)['stages'][name]
            self.assertEqual(self.store.db.total_changes,before)
            return result
        self.assertEqual(stage()['oldest_due_at'],start)
        self.assertEqual(stage()['oldest_due_age_seconds'],0)
        self.assertIsNone(stage()['oldest_expired_lease_age_seconds'])
        original=self.store.clock;now=[start+10];self.store.clock=lambda:now[0]
        self.addCleanup(setattr,self.store,'clock',original)
        running=queue.claim(self.agent,self.scope,kinds=['knowledge.verify'],lease_seconds=5)
        future=queue.enqueue(self.admin,self.scope,kind='knowledge.verify',dedupe_key='age-future',payload={},run_after=start+20)
        queue.enqueue(self.admin,self.scope,kind='unrelated',dedupe_key='age-unrelated',payload={},run_after=start-100)
        self.assertIsNone(stage()['oldest_due_at']);self.assertIsNone(stage()['oldest_expired_lease_at'])
        now[0]=start+15
        self.assertEqual(stage()['oldest_expired_lease_at'],start+15)
        self.assertEqual(stage()['oldest_expired_lease_age_seconds'],0)
        now[0]=start+25
        self.assertEqual(stage()['oldest_due_age_seconds'],5)
        self.assertEqual(stage()['oldest_expired_lease_age_seconds'],10)
        self.assertEqual(queue.get(self.agent,self.scope,running['id'])['state'],'running')
        leased=queue.claim(self.agent,self.scope,job_id=future['id'],lease_seconds=60)
        queue.retry(self.agent,self.scope,leased['id'],leased['fencing_token'],error_code='SYNTHETIC_RETRY',base_delay=5)
        self.assertIsNone(stage()['oldest_due_age_seconds'])
        now[0]=start+32
        self.assertEqual(stage()['oldest_due_at'],start+30)
        self.assertEqual(stage()['oldest_due_age_seconds'],2)
        self.assertEqual(stage()['counts']['retry_wait'],1)
        self.assertIsNone(stage('adjudicate')['oldest_due_at'])
        self.assertIsNone(stage('adjudicate')['oldest_expired_lease_age_seconds'])
        queue.enqueue(self.admin,self.scope,kind='knowledge.verify',dedupe_key='age-older-due',payload={},run_after=start+29)
        queue.enqueue(self.admin,self.scope,kind='knowledge.adjudicate',dedupe_key='age-other-stage',payload={},run_after=start+1)
        self.assertEqual(stage()['due_waiting'],2)
        self.assertEqual(stage()['oldest_due_at'],start+29)
        self.assertEqual(stage()['oldest_due_age_seconds'],3)
        self.assertEqual(stage('adjudicate')['oldest_due_age_seconds'],31)

    def test_context_invalidates_adjudication_when_bound_source_changes(self):
        job=self.verification.claim(self.agent,self.scope)
        proposal=self.report(self.agent,job)
        key=proposal['result']['adjudication_job_id']
        self.assertTrue(self.verification.context(self.admin,self.scope,key)['task_versions_current'])
        self.store.record_source(self.admin,self.scope,system='test',external_id='1',content='Updated evidence',expected_revision=1,operation_id='context-source-change')
        before=self.store.db.total_changes
        context=self.verification.context(self.admin,self.scope,key)
        self.assertFalse(context['task_versions_current'])
        self.assertEqual(context['state'],'queued')
        self.assertEqual(self.store.db.total_changes,before)
        self.assertIsNone(self.verification.claim(self.admin,self.scope,stage='adjudicate'))
        self.assertEqual(self.verification.get(self.admin,self.scope,key)['state'],'superseded')

    def test_list_is_scoped_paginated_filtered_and_read_only(self):
        job=self.verification.claim(self.agent,self.scope)
        proposal=self.report(self.agent,job)
        before=self.store.db.total_changes
        first=self.verification.list(self.agent,self.scope,limit=1)
        self.assertTrue(first['has_more'])
        second=self.verification.list(self.agent,self.scope,limit=1,after=first['next_after'])
        self.assertFalse(second['has_more'])
        self.assertEqual({first['items'][0]['id'],second['items'][0]['id']},{job['id'],proposal['result']['adjudication_job_id']})
        self.assertFalse(first['current_inputs_checked'])
        self.assertNotIn('payload',first['items'][0]);self.assertNotIn('fencing_token',first['items'][0])
        filtered=self.verification.list(self.agent,self.scope,assertion_id=self.id,stage='adjudicate',state='queued')
        self.assertEqual(len(filtered['items']),1)
        self.assertEqual(self.store.db.total_changes,before)
        outsider=Session(self.store.provision_principal(self.admin,'List outsider'))
        with self.assertRaises(PlatformError):self.verification.list(outsider,self.scope)
        for args in ({'limit':True},{'limit':101},{'state':'unknown'},{'stage':'other'}):
            with self.assertRaises(PlatformError):self.verification.list(self.agent,self.scope,**args)

    def test_context_binding_ignores_heartbeat_but_tracks_lease_generation(self):
        job=self.verification.claim(self.agent,self.scope,lease_seconds=5)
        original=self.verification.context(self.agent,self.scope,job['id'])
        self.verification.heartbeat(self.agent,self.scope,job['id'],job['fencing_token'],lease_seconds=10)
        self.assertEqual(self.verification.context(self.agent,self.scope,job['id'])['context_digest'],original['context_digest'])
        self.store.clock=lambda:1800000020
        replacement=self.verification.claim(self.other,self.scope)
        self.assertGreater(replacement['fencing_token'],job['fencing_token'])
        self.assertNotEqual(self.verification.context(self.other,self.scope,job['id'])['context_digest'],original['context_digest'])

    def report(self,session,job,**kwargs):
        values=dict(outcome='verified',confidence=.9,evidence=[{'source_id':self.source['source_id'],'source_revision':1}],reason='Source checked')
        values.update(kwargs)
        return self.verification.report(session,self.scope,job['id'],job['fencing_token'],**values)

    def test_worker_proposal_then_privileged_adjudication(self):
        job=self.verification.claim(self.agent,self.scope)
        proposed=self.report(self.agent,job)
        self.assertEqual(proposed,self.report(self.agent,job))
        self.assertFalse(proposed['result']['applied'])
        self.assertEqual(self.search()['total'],0)
        with self.assertRaises(PlatformError): self.verification.claim(self.agent,self.scope,stage='adjudicate')
        adjudication=self.verification.claim(self.admin,self.scope,stage='adjudicate')
        self.assertEqual(adjudication['id'],proposed['result']['adjudication_job_id'])
        approved=self.report(self.admin,adjudication,apply_assessment=True)
        self.assertEqual(approved['state'],'succeeded')
        self.assertTrue(approved['result']['applied'])
        self.assertEqual(self.search(min_confidence=.8)['total'],1)
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM acceptances').fetchone()[0],0)

    def test_expired_generation_and_wrong_owner_cannot_report(self):
        job=self.verification.claim(self.agent,self.scope)
        with self.assertRaises(PlatformError): self.report(self.other,job)
        self.store.clock=lambda:1800000100
        replacement=self.verification.claim(self.other,self.scope)
        self.assertEqual(replacement['id'],job['id'])
        self.assertGreater(replacement['fencing_token'],job['fencing_token'])
        with self.assertRaises(PlatformError): self.report(self.agent,job)
        self.assertEqual(self.review.get(self.admin,self.scope,self.id)['status'],'needs_review')

    def test_correction_supersedes_report_without_applying_it(self):
        job=self.verification.claim(self.agent,self.scope)
        self.store.revise_assertion(self.admin,self.scope,self.id,body={'text':'memory corrected'},source_id=self.source['source_id'],source_revision=1,expected_revision=1,reason='Correction',operation_id='correct')
        result=self.report(self.agent,job)
        self.assertEqual(result['state'],'superseded')
        self.assertIsNone(result['result'])
        self.assertEqual(self.store.db.execute("SELECT COUNT(*) FROM jobs WHERE kind='knowledge.adjudicate'").fetchone()[0],0)

    def test_invalid_evidence_is_atomic_and_worker_cannot_self_apply(self):
        job=self.verification.claim(self.agent,self.scope)
        for values in ({'apply_assessment':True},{'evidence':[{'source_id':'missing','source_revision':1}]}):
            with self.assertRaises(PlatformError): self.report(self.agent,job,**values)
        current=self.verification.get(self.agent,self.scope,job['id'])
        self.assertEqual(current['state'],'running')
        self.assertIsNone(current['result'])

    def test_heartbeat_retry_and_reclaim_preserve_task(self):
        job=self.verification.claim(self.agent,self.scope,lease_seconds=5)
        extended=self.verification.heartbeat(self.agent,self.scope,job['id'],job['fencing_token'],lease_seconds=20)
        self.assertGreater(extended['lease_until'],job['lease_until'])
        retry=self.verification.retry(self.agent,self.scope,job['id'],job['fencing_token'],error_code='SOURCE_UNAVAILABLE')
        self.assertEqual(retry['state'],'retry_wait')
        self.store.clock=lambda:1800000010
        reclaimed=self.verification.claim(self.other,self.scope)
        self.assertEqual(reclaimed['id'],job['id'])
        self.assertGreater(reclaimed['fencing_token'],job['fencing_token'])

    def test_adjudication_is_superseded_when_evidence_source_changes(self):
        job=self.verification.claim(self.agent,self.scope)
        proposal=self.report(self.agent,job)
        self.store.record_source(self.admin,self.scope,system='test',external_id='1',content='Updated evidence',expected_revision=1,operation_id='source-change')
        self.assertIsNone(self.verification.claim(self.admin,self.scope,stage='adjudicate'))
        current=self.verification.get(self.admin,self.scope,proposal['result']['adjudication_job_id'])
        self.assertEqual(current['state'],'superseded')
        self.assertEqual(self.review.get(self.admin,self.scope,self.id)['status'],'needs_review')

    def test_completion_failure_rolls_back_applied_review_and_operation(self):
        import sqlite3
        job=self.verification.claim(self.admin,self.scope)
        self.store.db.execute("CREATE TRIGGER fail_completion BEFORE UPDATE OF state ON jobs WHEN NEW.state='succeeded' BEGIN SELECT RAISE(ABORT,'synthetic completion failure'); END")
        with self.assertRaises(sqlite3.IntegrityError): self.report(self.admin,job,apply_assessment=True)
        self.assertEqual(self.review.get(self.admin,self.scope,self.id)['status'],'needs_review')
        self.assertEqual(self.verification.get(self.admin,self.scope,job['id'])['state'],'running')
        operation=f"verification:{job['id']}:{job['fencing_token']}"
        self.assertFalse(self.store.db.execute('SELECT 1 FROM operations WHERE operation_id=?',(operation,)).fetchone())
        self.store.db.execute('DROP TRIGGER fail_completion')
        self.assertTrue(self.report(self.admin,job,apply_assessment=True)['result']['applied'])


def load_tests(loader,tests,pattern):
    return unittest.TestSuite(VerificationTests(name) for name in (
        'test_context_is_read_only_and_reports_stale_versions',
        'test_context_binding_ignores_heartbeat_but_tracks_lease_generation',
        'test_list_is_scoped_paginated_filtered_and_read_only',
        'test_context_invalidates_adjudication_when_bound_source_changes',
        'test_worker_proposal_then_privileged_adjudication',
        'test_expired_generation_and_wrong_owner_cannot_report',
        'test_correction_supersedes_report_without_applying_it',
        'test_invalid_evidence_is_atomic_and_worker_cannot_self_apply',
        'test_heartbeat_retry_and_reclaim_preserve_task',
        'test_adjudication_is_superseded_when_evidence_source_changes',
        'test_completion_failure_rolls_back_applied_review_and_operation'))
