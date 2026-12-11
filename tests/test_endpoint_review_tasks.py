"""Actual leases reject results whose independent endpoint approval context changed."""
import unittest
from seraph_platform import PlatformError
from seraph_platform.evidence_tasks import enqueue,inputs_current,review_digest
from seraph_platform.queue import JobQueue
from seraph_platform.entity_redirects import EntityRedirects
from seraph_platform.verification import Verification
import test_endpoint_review_dependencies as fixtures


class EndpointReviewTaskTests(unittest.TestCase):
    def setUp(self):
        self.h=fixtures.EndpointReviewDependencyTests();self.addCleanup(self.h.doCleanups);self.h.setUp()
        self.f=self.h.f;self.store=self.h.store;self.aid=self.h.aid;self.queue=JobQueue(self.store)

    def task(self,kind='knowledge.verify',key='synthetic-endpoint-task',version=2):
        with self.store.transaction():
            return enqueue(self.store,self.f.scope,kind=kind,dedupe_key=key,
                payload=dict(assertion_id=self.aid,assertion_revision=version),
                input_versions=[dict(type='assertion',id=self.aid,revision=version)])

    def claim(self,job):
        return self.queue.claim(self.f.admin,self.f.scope,job_id=job['id'])

    def complete(self,job,effects):
        return self.queue.complete(self.f.admin,self.f.scope,job['id'],job['fencing_token'],
            result={'synthetic':'endpoint-bound'},effect=lambda:effects.append('write'))

    def test_unchanged_approval_allows_claim_and_exactly_once_effect(self):
        job=self.task();claimed=self.claim(job);effects=[]
        self.assertEqual(self.complete(claimed,effects)['state'],'succeeded');self.assertEqual(effects,['write'])
        self.assertEqual(self.complete(claimed,effects)['state'],'succeeded');self.assertEqual(effects,['write'])

    def test_revoke_before_claim_supersedes_without_leasing(self):
        job=self.task();self.h.revoke();self.assertIsNone(self.claim(job))
        actual=self.queue.get(self.f.admin,self.f.scope,job['id'])
        self.assertEqual(actual['state'],'superseded');self.assertEqual(actual['attempts'],0)

    def test_revoke_after_claim_fences_embedding_verification_and_adjudication(self):
        jobs=[self.claim(self.task(kind=kind,key=kind)) for kind in
            ('knowledge.embed','knowledge.verify','knowledge.adjudicate')]
        self.h.revoke();effects=[]
        for job in jobs:
            self.assertEqual(self.complete(job,effects)['state'],'superseded')
        self.assertEqual(effects,[])

    def test_live_alias_change_fences_result_even_when_assertion_version_is_unchanged(self):
        job=self.claim(self.task())
        with self.store.transaction():
            EntityRedirects(self.store)._append_in_transaction(self.f.admin,self.f.scope,
                source_id=self.h.h.ids['a'],target_id=self.h.h.ids['root'],state='active',
                expected_redirect_revision=2,expected_source_revision=1,expected_target_revision=1,
                reason='Synthetic late target change',operation_id='task-late-alias')
        effects=[];self.assertEqual(self.complete(job,effects)['state'],'superseded');self.assertEqual(effects,[])

    def test_inherited_revision_tracks_parent_approval(self):
        self.h.inherit();job=self.claim(self.task(version=3));self.h.revoke();effects=[]
        self.assertEqual(self.complete(job,effects)['state'],'superseded');self.assertEqual(effects,[])

    def test_fresh_task_has_new_identity_without_adopting_old_receipt(self):
        old=self.claim(self.task());self.h.revoke();effects=[];self.complete(old,effects)
        new=self.task();self.assertNotEqual(new['id'],old['id'])
        self.assertNotEqual(new['payload']['endpoint_review_digest'],old['payload']['endpoint_review_digest'])
        self.assertEqual(self.task()['id'],new['id']);self.assertEqual(new['state'],'queued')
        self.assertEqual(self.queue.get(self.f.admin,self.f.scope,old['id'])['state'],'superseded')
        # A new inspection of the inactive state grants no automatic L3 authority.
        self.assertFalse(self.h.promotion.check(self.f.agent,self.f.scope,self.aid)['ready'])

    def test_two_inactive_generations_are_not_treated_as_same_inputs(self):
        self.h.revoke();job=self.claim(self.task())
        self.h.trust.source_attest(self.f.admin,self.f.scope,self.h.review['source_id'],source_revision=1,
            expected_attestation_revision=2,status='retracted',origin_family='manual-endpoint-review',
            origin_ref='synthetic://endpoint-review',reason='Synthetic second inactive generation',operation_id='second-inactive')
        effects=[];self.assertEqual(self.complete(job,effects)['state'],'superseded');self.assertEqual(effects,[])

    def test_unrelated_source_update_does_not_supersede(self):
        job=self.claim(self.task())
        source=self.store.record_source(self.f.admin,self.f.scope,system='synthetic',external_id='unrelated-task',
            content='Unrelated synthetic fact',operation_id='unrelated-task-source')
        self.h.attest(dict(source_id=source['source_id'],source_revision=1),'unrelated-task')
        effects=[];self.assertEqual(self.complete(job,effects)['state'],'succeeded');self.assertEqual(effects,['write'])

    def test_legacy_unbound_task_is_not_rewritten_or_falsely_bound(self):
        job=self.queue.enqueue(self.f.admin,self.f.scope,kind='knowledge.verify',dedupe_key='legacy-endpoint-task',
            payload=dict(assertion_id=self.aid,assertion_revision=2))
        self.h.revoke();self.assertIsNotNone(self.claim(job))
        self.assertNotIn('endpoint_review_digest',self.queue.get(self.f.admin,self.f.scope,job['id'])['payload'])
        self.assertIsNone(Verification(self.store).evidence_status(self.f.admin,self.f.scope,job['id'])['endpoint_review_binding'])

    def test_read_only_live_status_keeps_stored_job_immutable(self):
        job=self.task();self.h.revoke();before=self.store.db.total_changes
        status=Verification(self.store).evidence_status(self.f.agent,self.f.scope,job['id'])
        self.assertEqual(status['job'],job);self.assertTrue(status['read_only'])
        binding=status['endpoint_review_binding'];self.assertNotEqual(binding['bound_digest'],binding['current_digest'])
        self.assertEqual(self.store.db.total_changes,before)

    def test_invalid_digest_cannot_claim_current_context(self):
        job=self.task()
        for bad in (None,False,0,[],{},'wrong'):
            self.assertFalse(inputs_current(self.store,self.f.scope,job['kind'],{**job['payload'],'endpoint_review_digest':bad}))

    def test_late_transaction_failure_restores_digest_and_lease(self):
        job=self.claim(self.task());original=review_digest(self.store,self.f.scope,self.aid,2)
        with self.assertRaises(RuntimeError):
            with self.store.transaction():
                self.h.revoke();self.assertNotEqual(review_digest(self.store,self.f.scope,self.aid,2),original)
                raise RuntimeError('Synthetic transaction rollback')
        self.assertEqual(review_digest(self.store,self.f.scope,self.aid,2),original)
        self.assertEqual(self.queue.get(self.f.admin,self.f.scope,job['id']),job)
        effects=[];self.assertEqual(self.complete(job,effects)['state'],'succeeded');self.assertEqual(effects,['write'])

    def test_long_dedupe_identity_is_bounded_and_repeatable(self):
        job=self.task(key='x'*450);self.assertLessEqual(len(job['dedupe_key']),500)
        self.assertEqual(self.task(key='x'*450)['id'],job['id'])
        self.assertNotEqual(self.task(key='y'*450)['id'],job['id'])

    def test_work_only_lease_never_borrows_another_identity(self):
        self.store.set_grants(self.f.admin,self.f.agent.principal_id,self.f.scope,['work'])
        job=self.task();claimed=self.queue.claim(self.f.agent,self.f.scope,job_id=job['id'])
        self.assertEqual(claimed['lease_owner'],self.f.agent.principal_id)
        self.h.revoke();effects=[]
        result=self.queue.complete(self.f.agent,self.f.scope,claimed['id'],claimed['fencing_token'],effect=lambda:effects.append(True))
        self.assertEqual(result['state'],'superseded');self.assertEqual(effects,[])
        with self.assertRaises(PlatformError):Verification(self.store).evidence_status(self.f.agent,self.f.scope,job['id'])

    def test_ancestor_attestation_generation_changes_digest_even_if_still_invalid(self):
        import test_interpretation_decision as decision
        from seraph_platform.trust import EvidenceTrust
        h=decision.InterpretationDecisionTests();self.addCleanup(h.doCleanups);h.setUp()
        f=h.f;store=h.store;trust=EvidenceTrust(store)
        parent=store.record_source(f.admin,f.scope,system='synthetic',external_id='review-parent',
            content='Synthetic independent reviewer provenance',operation_id='review-parent-source')
        def attest(source,expected,status,operation,parents=None):
            return trust.source_attest(f.admin,f.scope,source,source_revision=1,expected_attestation_revision=expected,
                status=status,origin_family='synthetic-reviewer',origin_ref='synthetic://reviewer',
                reason='Synthetic approval ancestry',operation_id=operation,parents=parents)
        attest(parent['source_id'],0,'verified','parent-verified')
        review=h.source();attest(review['source_id'],1,'verified','review-parent-bound',
            [dict(source_id=parent['source_id'],source_revision=1)])
        h.apply(review)
        initial=review_digest(store,f.scope,h.aid,2)
        attest(parent['source_id'],1,'disputed','parent-disputed')
        inactive=review_digest(store,f.scope,h.aid,2);self.assertNotEqual(initial,inactive)
        attest(parent['source_id'],2,'disputed','parent-still-disputed')
        self.assertNotEqual(inactive,review_digest(store,f.scope,h.aid,2))

    def test_private_audit_requires_managed_snapshot(self):
        from seraph_platform.interpretation_decision import _inspect_in_snapshot
        with self.assertRaises(PlatformError) as error:_inspect_in_snapshot(self.store,self.f.scope,self.aid,2)
        self.assertEqual(error.exception.code,'INTERPRETATION_CONTEXT')


if __name__=='__main__':unittest.main()
