"""Post-split protection records observe later edits without restoring history."""
import unittest
from unittest.mock import patch
from seraph_platform import PlatformError
from seraph_platform.entity_split_checkpoint import capture_split_checkpoint
from seraph_platform.review import KnowledgeReview
import test_entity_split_core as fixtures


class SplitCheckpointTests(unittest.TestCase):
    def setUp(self):
        self.h = h = fixtures.SplitCoreTests()
        h.setUp()
        self.addCleanup(h.doCleanups)
        self.f, self.store = h.f, h.store

    def capture(self):
        with self.store.transaction(read_only=True):
            return capture_split_checkpoint(self.store, self.f.admin, self.f.scope,
                entity_ids=self.h.h.ids, support_reviews=self.h.reviews)

    def test_receipt_checkpoint_matches_independent_read_and_contains_no_text(self):
        result = self.h.apply()
        before = self.store.db.total_changes
        self.assertEqual(result['compensation_checkpoint'], self.capture())
        self.assertEqual(before, self.store.db.total_changes)
        self.assertNotIn('memory original claim', str(result['compensation_checkpoint']))
        self.assertFalse(result['compensation_checkpoint']['compensation_authorized'])

    def test_later_manual_correction_changes_checkpoint(self):
        old = self.h.apply()['compensation_checkpoint']
        claim = self.h.h.claim['assertion_id']
        body = self.store.get_assertion(self.f.admin, self.f.scope, claim)['body']
        body['text'] = 'Later human correction'
        self.store.revise_assertion(self.f.admin, self.f.scope, claim, body=body,
            source_id=self.h.h.evidence['source_id'], source_revision=1, expected_revision=2,
            reason='Synthetic correction', operation_id='later-edit')
        self.assertNotEqual(old['fingerprint'], self.capture()['fingerprint'])

    def test_new_destination_relation_changes_complete_related_inventory(self):
        old = self.h.apply()['compensation_checkpoint']
        self.f.add('new destination fact', subject_id=self.h.h.ids[1], predicate='state',
                   object_value={'type': 'string', 'value': 'different'})
        new = self.capture()
        self.assertEqual(len(new['related_assertions']), len(old['related_assertions'])+1)
        self.assertNotEqual(old['fingerprint'], new['fingerprint'])

    def test_later_review_changes_checkpoint_without_changing_body_version(self):
        old = self.h.apply()['compensation_checkpoint']
        KnowledgeReview(self.store).assess(self.f.admin, self.f.scope, self.h.h.claim['assertion_id'],
            assertion_revision=2, expected_review_revision=1, status='needs_review', confidence=.2,
            evidence=[dict(source_id=self.h.h.evidence['source_id'], source_revision=1)],
            reason='Later review', operation_id='later-review')
        self.assertNotEqual(old['fingerprint'], self.capture()['fingerprint'])

    def test_source_update_changes_guard_without_relabeling_old_evidence(self):
        old = self.h.apply()['compensation_checkpoint']
        self.store.record_source(self.f.admin, self.f.scope, system='test', external_id='1',
            content='Later source correction', expected_revision=1, operation_id='later-source')
        self.assertNotEqual(old['fingerprint'], self.capture()['fingerprint'])

    def test_changed_entity_revision_changes_identity_guard(self):
        old = self.h.apply()['compensation_checkpoint']
        self.store.revise_entity(self.f.admin, self.f.scope, self.h.h.ids[1], name='Renamed destination',
            description='Synthetic', expected_revision=1, reason='Later name edit', operation_id='rename')
        self.assertNotEqual(old['fingerprint'], self.capture()['fingerprint'])

    def test_shared_budget_fails_without_returning_partial_checkpoint(self):
        self.h.apply()
        before = self.store.db.total_changes
        for name in ('MAX_ASSERTIONS', 'MAX_EDGES', 'MAX_LINEAGE_VISITS'):
            with patch('seraph_platform.entity_split_checkpoint.'+name, 0):
                with self.assertRaises(PlatformError) as error:
                    self.capture()
                self.assertEqual(error.exception.code, 'SPLIT_PLAN_LIMIT')
        self.assertEqual(before, self.store.db.total_changes)

    def test_checkpoint_failure_rolls_back_revisions_and_parent_receipt(self):
        before = self.h.snapshot()
        with patch('seraph_platform.entity_split_checkpoint.capture_split_checkpoint', side_effect=RuntimeError('Synthetic checkpoint failure')):
            with self.assertRaises(RuntimeError):
                self.h.apply()
        self.assertEqual(before, self.h.snapshot())

    def test_new_incoming_alias_changes_component_guard(self):
        from seraph_platform.entity_redirects import EntityRedirects
        old = self.h.apply()['compensation_checkpoint']
        alias = self.store.create_entity(self.f.admin, self.f.scope, namespace='checkpoint', external_key='alias',
            type_key='host', name='New alias', operation_id='new-alias')['entity_id']
        with self.store.transaction():
            EntityRedirects(self.store)._append_in_transaction(self.f.admin, self.f.scope,
                source_id=alias, target_id=self.h.h.ids[0], state='active', expected_redirect_revision=0,
                expected_source_revision=1, expected_target_revision=1, reason='Later alias registration', operation_id='alias-redirect')
        self.assertNotEqual(old['fingerprint'], self.capture()['fingerprint'])

    def test_ancestor_attestation_revision_changes_even_when_eligibility_stays_valid(self):
        from seraph_platform.trust import EvidenceTrust
        trust = EvidenceTrust(self.store)
        parent = self.store.record_source(self.f.admin, self.f.scope, system='manual', external_id='parent',
            content='Synthetic ancestor', operation_id='parent')['source_id']
        args = dict(source_revision=1, status='verified', origin_family='manual', origin_ref='synthetic://parent',
                    reason='Synthetic provenance')
        trust.source_attest(self.f.admin, self.f.scope, parent, expected_attestation_revision=0, operation_id='parent-proof', **args)
        trust.source_attest(self.f.admin, self.f.scope, self.h.h.evidence['source_id'],
            expected_attestation_revision=0, parents=[dict(source_id=parent, source_revision=1)],
            operation_id='child-proof', **args)
        self.h.drain()
        self.h.plan = self.h.preview()
        old = self.h.apply()['compensation_checkpoint']
        trust.source_attest(self.f.admin, self.f.scope, parent, expected_attestation_revision=1,
                           operation_id='parent-proof-again', **args)
        new = self.capture()
        self.assertEqual(old['source_state_digests'], new['source_state_digests'])
        self.assertNotEqual(old['provenance_head_guards'], new['provenance_head_guards'])
        self.assertNotEqual(old['fingerprint'], new['fingerprint'])


if __name__ == '__main__':
    unittest.main()
