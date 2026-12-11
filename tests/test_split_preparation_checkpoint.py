"""Protection evidence for preparation compensation; no undo executor implied."""
import unittest
from unittest.mock import patch
from seraph_platform import PlatformError
from seraph_platform.review import KnowledgeReview
from seraph_platform.split_preparation_checkpoint import PreparationCompensation
import seraph_platform.split_preparation_checkpoint as checkpoints
import test_entity_split_knowledge_prepare as fixtures


class PreparationCheckpointTests(unittest.TestCase):
    def setUp(self):
        self.h=fixtures.SplitKnowledgePreparationTests();self.h.setUp();self.addCleanup(self.h.doCleanups)
        self.f=self.h.f;self.h.approve();self.api=PreparationCompensation(self.f.store)

    def preview(self):return self.api.preview(self.f.admin,self.f.scope,original_operation_id='prepare')

    def test_preparation_retains_before_after_protection_and_preview_is_read_only(self):
        receipt=self.h.apply();self.assertNotEqual(receipt['before_checkpoint']['fingerprint'],receipt['after_checkpoint']['fingerprint'])
        before=self.h.snapshot();changes=self.f.store.db.total_changes;preview=self.preview()
        self.assertTrue(preview['protected_state_unchanged']);self.assertEqual(preview['changed_sections'],[])
        self.assertTrue(preview['execution_available']);self.assertTrue(preview['retained_interpretations_preserved'])
        self.assertEqual(preview['blockers'],[])
        self.assertEqual(preview,self.preview());self.assertEqual(before,self.h.snapshot());self.assertEqual(changes,self.f.store.db.total_changes)

    def test_preserve_mode_keeps_same_review_and_acceptance_in_both_snapshots(self):
        receipt=self.h.apply(action='preserve_current_interpretation')
        for left,right in zip(receipt['before_checkpoint']['assertions'],receipt['after_checkpoint']['assertions']):
            for key in ('selected_review_revision','selected_review_digest','review_head_revision','acceptance','body_fingerprint'):
                self.assertEqual(left[key],right[key])
        self.assertTrue(self.preview()['protected_state_unchanged'])

    def test_later_review_changes_are_not_hidden_by_an_old_receipt(self):
        receipt=self.h.apply();target=receipt['holds'][0]
        with self.f.store.transaction():
            KnowledgeReview(self.f.store)._write(self.f.admin,self.f.scope,target['assertion_id'],target['assertion_revision'],
                'rejected',0,'Later synthetic correction',[],'later-review')
        preview=self.preview();self.assertFalse(preview['protected_state_unchanged'])
        self.assertIn('assertions',preview['changed_sections']);self.assertFalse(preview['execution_available'])

    def test_claimed_reconciliation_lease_changes_protected_task_inventory(self):
        self.h.apply()
        from seraph_platform.historical_reconciliation import HistoricalReconciliation
        job=HistoricalReconciliation(self.f.store).claim(self.f.admin,self.f.scope)
        self.assertIsNotNone(job)
        preview=self.preview();self.assertIn('jobs',preview['changed_sections']);self.assertFalse(preview['protected_state_unchanged'])

    def test_source_head_change_is_detected_even_if_selected_review_did_not_change(self):
        self.h.apply()
        self.f.store.record_source(self.f.admin,self.f.scope,system='test',external_id='1',content='Synthetic updated source',
            expected_revision=1,operation_id='later-source')
        preview=self.preview();self.assertIn('sources',preview['changed_sections']);self.assertIn('assertions',preview['changed_sections'])

    def test_legacy_or_foreign_receipts_are_not_compensation_authority(self):
        self.f.store._command(self.f.admin,self.f.scope,'write','legacy','synthetic.legacy',{},lambda:dict(schema='seraph.split-knowledge-preparation/1'))
        with self.assertRaises(PlatformError) as error:self.api.preview(self.f.admin,self.f.scope,original_operation_id='legacy')
        self.assertEqual(error.exception.code,'SPLIT_COMPENSATION_UNSUPPORTED')
        self.h.apply()
        with self.assertRaises(PlatformError):self.api.preview(self.f.agent,self.f.scope,original_operation_id='prepare',original_principal_id=self.f.admin.principal_id)

    def test_failed_final_checkpoint_rolls_back_entire_preparation(self):
        before=self.h.snapshot();capture=checkpoints.capture;calls=[]
        def injected(*a,**kw):
            calls.append(1)
            if len(calls)==2:raise RuntimeError('Synthetic final protection failure')
            return capture(*a,**kw)
        with patch.object(checkpoints,'capture',side_effect=injected):
            with self.assertRaises(RuntimeError):self.h.apply()
        self.assertEqual(before,self.h.snapshot())

    def test_exact_preparation_retry_preserves_original_protection_not_a_fresh_snapshot(self):
        first=self.h.apply();source=self.h.h.claim['assertion_id']
        with self.f.store.transaction():KnowledgeReview(self.f.store)._write(self.f.admin,self.f.scope,source,1,'rejected',0,'Later correction',[],'later')
        request=first['request'];again=self.h.api._prepare_local(self.f.admin,self.f.scope,**request,operation_id='prepare')
        self.assertEqual(first,again);self.assertFalse(self.preview()['protected_state_unchanged'])

    def test_extra_protected_members_require_a_complete_distinct_bounded_list(self):
        receipt=self.h.apply(action='preserve_current_interpretation')
        plans=[dict(assertion_id=r['assertion_id'],assertion_revision=r['assertion_revision']) for r in receipt['after_checkpoint']['assertions']]
        args=receipt['request']['arguments'];seeds=[args['source_entity_id']]+[t['entity_id'] for t in args['targets']]
        changes=self.f.store.db.total_changes
        for protected in (['synthetic']*1025,['synthetic','synthetic'],[None],tuple(seeds)):
            with self.f.store.transaction(read_only=True),self.assertRaises(PlatformError) as error:
                checkpoints.capture(self.f.store,self.f.admin,self.f.scope,plans=plans,entity_ids=seeds,protected_member_ids=protected)
            self.assertEqual(error.exception.code,'SPLIT_PLAN_LIMIT')
        self.assertEqual(changes,self.f.store.db.total_changes)
