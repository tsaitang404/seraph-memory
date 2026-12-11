"""Original evidence never silently proves a split destination's semantics."""
import unittest
from unittest.mock import patch
from seraph_platform import PlatformError
from seraph_platform.review import KnowledgeReview
from seraph_platform.trust import EvidenceTrust
import test_entity_split_preview as fixtures


class SplitEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.h = h = fixtures.SplitPreviewTests()
        h.setUp()
        self.addCleanup(h.doCleanups)
        self.f = h.f

    def plan(self):
        return self.h.preview(routes=self.h.routes())

    def item(self, plan):
        return plan['evidence_obligations']['assertions'][0]

    def test_eligible_original_support_requires_new_target_review_and_is_readonly(self):
        before = self.f.store.db.total_changes
        plan = self.plan()
        item = self.item(plan)
        self.assertTrue(item['original_sources'][0]['eligible'])
        self.assertIn('SPLIT_TARGET_SUPPORT_REVIEW_REQUIRED', plan['blockers'])
        for flag in ('target_support_verified', 'original_support_transferred',
                     'confidence_transferred', 'accepted_revision_transferred'):
            self.assertFalse(item[flag])
        self.assertEqual(before, self.f.store.db.total_changes)
        self.assertNotIn('private original text', str(plan))

    def test_source_revision_change_invalidates_original_support(self):
        old = self.plan()
        self.f.store.record_source(self.f.admin, self.f.scope, system='test', external_id='1',
            content='source now describes something else', expected_revision=1, operation_id='source-change')
        plan = self.plan()
        self.assertNotEqual(old['plan_digest'], plan['plan_digest'])
        self.assertIn('SPLIT_ORIGINAL_SOURCE_INELIGIBLE', plan['blockers'])
        self.assertEqual(self.item(plan)['original_sources'][0]['current_source_revision'], 2)

    def test_old_review_and_acceptance_are_visible_but_not_transferred(self):
        f, h = self.f, self.h
        old = self.plan()['plan_digest']
        KnowledgeReview(f.store).assess(f.admin, f.scope, h.claim['assertion_id'], assertion_revision=1,
            expected_review_revision=0, status='verified', confidence=.95,
            evidence=[dict(source_id=h.evidence['source_id'], source_revision=1)],
            reason='Synthetic old subject verification', operation_id='review')
        f.store.accept(f.admin, f.scope, h.claim['assertion_id'], assertion_revision=1,
            expected_assertion_revision=1, expected_acceptance_revision=0,
            reason='Synthetic old subject acceptance', operation_id='accept')
        plan = self.plan()
        self.assertNotEqual(old, plan['plan_digest'])
        item = self.item(plan)
        self.assertEqual(item['review']['confidence'], .95)
        self.assertEqual(item['acceptance']['accepted_revision'], 1)
        self.assertFalse(item['accepted_revision_transferred'])
        self.assertIn('SPLIT_TARGET_SUPPORT_REVIEW_REQUIRED', plan['blockers'])

    def test_entity_attestation_changes_digest_without_proving_target_support(self):
        old = self.plan()['plan_digest']
        f, h = self.f, self.h
        for entity, key in zip(h.ids[:2], ('source', 'target')):
            EvidenceTrust(f.store).identity_attest(f.admin, f.scope, entity, entity_revision=1,
                expected_attestation_revision=0, status='verified', namespace='split', external_key=key,
                reason='Synthetic entity proof', operation_id='identity-'+key)
        plan = self.plan()
        self.assertNotEqual(old, plan['plan_digest'])
        self.assertNotIn('SPLIT_ENTITY_IDENTITY_REVIEW_REQUIRED', plan['blockers'])
        self.assertIn('SPLIT_TARGET_SUPPORT_REVIEW_REQUIRED', plan['blockers'])

    def test_withdrawn_original_contribution_is_not_active_support(self):
        import test_evidence_withdrawals as withdrawals
        from seraph_platform.entity_split_evidence import inspect_split_evidence
        h = withdrawals.WithdrawalTests()
        h.setUp()
        self.addCleanup(h.doCleanups)
        _, key, contribution = h.auto()
        h.apply(contribution)
        f = h.f
        record = f.store.get_assertion(f.admin, f.scope, key)
        with f.store.transaction(read_only=True):
            result = inspect_split_evidence(f.store, f.admin, f.scope,
                [dict(assertion_id=key, revision=record['revision'], body=record['body'])], {key})
        self.assertIn('NO_ACTIVE_ORIGINAL_SUPPORT', result['blockers'])
        self.assertEqual(result['assertions'][0]['original_sources'], [])

    def test_shared_budget_exhaustion_fails_without_writes_or_partial_inventory(self):
        before = self.f.store.db.total_changes
        for name in ('MAX_EDGES', 'MAX_LINEAGE_VISITS'):
            with patch('seraph_platform.entity_split_evidence.'+name, 0):
                with self.assertRaises(PlatformError) as error:
                    self.plan()
                self.assertEqual(error.exception.code, 'SPLIT_PLAN_LIMIT')
        self.assertEqual(before, self.f.store.db.total_changes)

    def test_source_dispute_propagates_to_split_obligation(self):
        f = self.f
        EvidenceTrust(f.store).source_attest(f.admin, f.scope, self.h.evidence['source_id'], source_revision=1,
            expected_attestation_revision=0, status='disputed', origin_family='manual',
            origin_ref='synthetic://review', reason='Synthetic source dispute', operation_id='source-dispute')
        self.assertIn('SPLIT_ORIGINAL_SOURCE_INELIGIBLE', self.plan()['blockers'])


if __name__ == '__main__':
    unittest.main()
