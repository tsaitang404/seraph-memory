"""Verified split decisions bind the exact identities and changed knowledge."""
import unittest
from seraph_platform import PlatformError
from seraph_platform.core import encode
from seraph_platform.trust import EvidenceTrust
import test_entity_split_preview as fixtures


class SplitSupportTests(unittest.TestCase):
    def setUp(self):
        self.h = h = fixtures.SplitPreviewTests()
        h.setUp()
        self.addCleanup(h.doCleanups)
        self.f = h.f

    def preview(self, **kw):
        return self.h.preview(routes=self.h.routes(), **kw)

    def decision(self, *, verified=True, change=None, raw=None):
        document = self.preview()['target_support_reviews']['review_templates'][0]
        if change:
            document.update(change)
        f = self.f
        source = f.store.record_source(f.admin, f.scope, system='manual.split-review', external_id='decision',
                    content=encode(document) if raw is None else raw, operation_id='decision')
        if verified:
            EvidenceTrust(f.store).source_attest(f.admin, f.scope, source['source_id'], source_revision=1,
                expected_attestation_revision=0, status='verified', origin_family='manual-review',
                origin_ref='synthetic://split-decision', reason='Synthetic independent semantic review', operation_id='review-decision')
        return dict(assertion_id=self.h.claim['assertion_id'], decision_source_id=source['source_id'], decision_source_revision=1)

    def rejected(self, ref, code='SPLIT_SUPPORT_REVIEW_REQUIRED'):
        before = self.f.store.db.total_changes
        with self.assertRaises(PlatformError) as error:
            self.preview(support_reviews=[ref])
        self.assertEqual(error.exception.code, code)
        self.assertEqual(before, self.f.store.db.total_changes)

    def test_exact_verified_review_removes_only_target_support_obligation(self):
        ref = self.decision()
        before = self.f.store.db.total_changes
        plan = self.preview(support_reviews=[ref])
        self.assertNotIn('SPLIT_TARGET_SUPPORT_REVIEW_REQUIRED', plan['blockers'])
        self.assertIn('SPLIT_EXECUTOR_NOT_IMPLEMENTED', plan['blockers'])
        self.assertTrue(plan['target_support_reviews']['semantic_review_complete'])
        self.assertTrue(plan['evidence_obligations']['assertions'][0]['target_support_reviewed'])
        self.assertFalse(plan['evidence_obligations']['assertions'][0]['original_support_transferred'])
        self.assertFalse(plan['execution_available'])
        self.assertEqual(before, self.f.store.db.total_changes)

    def test_unverified_decision_is_not_a_semantic_approval(self):
        self.rejected(self.decision(verified=False))

    def test_verified_generic_confirmation_does_not_bind_endpoints(self):
        self.rejected(self.decision(change={'after_body_digest': '0'*64}))

    def test_boolean_revision_cannot_match_integer_review_revision(self):
        self.rejected(self.decision(change={'assertion_revision': True}))

    def test_changed_member_identity_invalidates_review(self):
        ref = self.decision()
        EvidenceTrust(self.f.store).identity_attest(self.f.admin, self.f.scope, self.h.ids[1],
            entity_revision=1, expected_attestation_revision=0, status='verified', namespace='split', external_key='target',
            reason='Synthetic identity update', operation_id='target-reviewed')
        self.rejected(ref)

    def test_fresh_evidence_contribution_invalidates_old_review(self):
        ref = self.decision()
        f = self.f
        body = f.store.get_assertion(f.admin, f.scope, self.h.claim['assertion_id'])['body']
        f.store.create_assertion(f.admin, f.scope, body=body, source_id=self.h.evidence['source_id'],
            source_revision=1, operation_id='additional-contribution')
        self.rejected(ref)

    def test_stale_or_disputed_decision_cannot_authorize(self):
        ref = self.decision()
        self.f.store.record_source(self.f.admin, self.f.scope, system='manual.split-review', external_id='decision',
            content='A later correction', expected_revision=1, operation_id='decision-update')
        self.rejected(ref)

    def test_unrelated_assertion_or_duplicate_review_ref_is_invalid(self):
        ref = self.decision()
        self.rejected(dict(ref, assertion_id='unrelated'), 'INPUT_INVALID')
        with self.assertRaises(PlatformError) as error:
            self.preview(support_reviews=[ref, ref])
        self.assertEqual(error.exception.code, 'INPUT_INVALID')

    def test_repeated_json_keys_do_not_hide_decision_content(self):
        template = self.preview()['target_support_reviews']['review_templates'][0]
        raw = encode(template)[:-1] + ',"decision":"supports_reassigned_assertion"}'
        self.rejected(self.decision(raw=raw))

    def test_oversized_decision_fails_without_parsing_or_partial_acceptance(self):
        ref = self.decision(raw='x' * 65537)
        self.rejected(ref, 'SPLIT_PLAN_LIMIT')


if __name__ == '__main__':
    unittest.main()
