"""Merge an unpinned endpoint while preserving the other endpoint's fixed meaning."""
import unittest
from unittest.mock import patch
from seraph_platform import PlatformError
from seraph_platform.core import digest
from seraph_platform.assertion_interpretation import AssertionInterpretation
import test_entity_merge_commands as fixtures


class MergeFixedCounterpartTests(unittest.TestCase):
    def setUp(self):
        self.h=fixtures.PublicMergeTests();self.addCleanup(self.h.doCleanups);self.h.setUp()
        self.store=self.h.store;self.f=self.h.f;self.api=AssertionInterpretation(self.store)
        self.outside=[self.store.create_entity(self.f.admin,self.f.scope,namespace='fixed-counterpart',external_key=k,type_key='host',name=k,
            operation_id='counterpart:'+k)['entity_id'] for k in ('previous','fixed')]
        ref=self.h.h.evidence
        self.aid=self.store.create_assertion(self.f.admin,self.f.scope,body=dict(text='Synthetic fixed counterpart relation',subject_id=self.outside[0],predicate='uses',object_entity_id=self.outside[1]),
            source_id=ref['source_id'],source_revision=1,operation_id='counterpart-claim')['assertion_id']
        record=self.store.get_assertion(self.f.admin,self.f.scope,self.aid)
        with self.store.transaction():self.api._capture_in_transaction(self.f.admin,self.f.scope,assertion_id=self.aid,assertion_revision=1,
            expected_body_fingerprint=digest(record['body']),basis_digest='synthetic-counterpart-capture',operation_id='capture-counterpart')
        self.store.revise_assertion(self.f.admin,self.f.scope,self.aid,body={**record['body'],'subject_id':self.h.h.ids[0]},source_id=ref['source_id'],source_revision=1,
            expected_revision=1,reason='Synthetic explicit new unpinned subject',operation_id='counterpart-v2')
        from seraph_platform.review import KnowledgeReview
        KnowledgeReview(self.store).assess(self.f.admin,self.f.scope,self.aid,assertion_revision=2,expected_review_revision=0,status='verified',confidence=.93,
            evidence=self.store.get_assertion(self.f.admin,self.f.scope,self.aid)['evidence'],reason='Synthetic manual prior assessment',operation_id='review-counterpart-v2')
        self.store.accept(self.f.admin,self.f.scope,self.aid,assertion_revision=2,expected_assertion_revision=2,expected_acceptance_revision=0,
            reason='Synthetic accepted fixed counterpart',operation_id='accept-counterpart-v2')
        self.h.drain()

    def meaning(self,version):return self.api.read(self.f.admin,self.f.scope,assertion_id=self.aid,assertion_revision=version)

    def anchors(self):return [tuple(r) for r in self.store.db.execute('SELECT * FROM assertion_interpretations ORDER BY assertion_id,assertion_revision,field')]

    def test_merge_and_compensation_copy_fixed_counterpart_without_transferring_acceptance(self):
        old=self.meaning(2);old_body=self.store.get_assertion(self.f.admin,self.f.scope,self.aid,2)['body']
        self.assertFalse(old['endpoints']['subject_id']['pinned']);self.assertTrue(old['endpoints']['object_entity_id']['pinned'])
        plan=self.h.preview();self.assertTrue(plan['execution_available'])
        row=next(r for r in plan['assertion_revisions'] if r['assertion_id']==self.aid and r['current'])
        self.assertTrue(row['fixed_counterpart_copy_ready']);self.h.apply(plan_digest=plan['plan_digest'])
        current=self.meaning(3);self.assertEqual(current['endpoints']['object_entity_id'],old['endpoints']['object_entity_id'])
        self.assertEqual(current['endpoints']['subject_id']['interpreted_entity_id'],self.h.h.ids[1])
        from seraph_platform.review import KnowledgeReview
        self.assertIsNone(KnowledgeReview(self.store).get(self.f.admin,self.f.scope,self.aid)['confidence'])
        self.assertEqual(KnowledgeReview(self.store).get(self.f.admin,self.f.scope,self.aid,assertion_revision=2)['confidence'],.93)
        self.assertEqual(self.meaning(2)['endpoints']['object_entity_id'],old['endpoints']['object_entity_id'])
        self.assertEqual(self.store.get_assertion(self.f.admin,self.f.scope,self.aid,2)['body'],old_body)
        self.h.drain();self.assertTrue(self.h.comp_plan()['execution_available']);self.h.compensate()
        restored=self.meaning(4);self.assertEqual(restored['endpoints'],old['endpoints'])
        self.assertEqual(self.store.db.execute('SELECT accepted_revision FROM acceptances WHERE assertion_id=?',(self.aid,)).fetchone()[0],2)
        self.assertFalse(self.store.db.execute('PRAGMA foreign_key_check').fetchall())

    def test_projected_fixed_key_collision_still_blocks_merge(self):
        record=self.store.get_assertion(self.f.admin,self.f.scope,self.aid);ref=self.h.h.evidence
        self.store.create_assertion(self.f.admin,self.f.scope,body={**record['body'],'subject_id':self.h.h.ids[1]},source_id=ref['source_id'],source_revision=1,operation_id='counterpart-collision')
        plan=self.h.preview();self.assertFalse(plan['execution_available']);self.assertIn('ASSERTION_IDENTITY_COLLISION',plan['blockers'])
        before=self.anchors()
        with self.assertRaises(PlatformError):self.h.apply(plan_digest=plan['plan_digest'])
        self.assertEqual(self.anchors(),before)

    def test_late_failure_rolls_back_copied_interpretations_and_all_native_writes(self):
        anchors=self.anchors();before=self.h.snapshot();original=self.store._event
        def event(*args,**kw):
            if args[1]=='entity_merge_command':raise RuntimeError('Synthetic post-copy failure')
            return original(*args,**kw)
        with patch.object(self.store,'_event',side_effect=event):
            with self.assertRaises(RuntimeError):self.h.apply()
        self.assertEqual(self.anchors(),anchors);self.assertEqual(self.h.snapshot(),before)

    def test_fixed_counterpart_that_is_now_an_alias_is_not_resolved_again(self):
        from seraph_platform.entity_redirects import EntityRedirects
        with self.store.transaction():EntityRedirects(self.store)._append_in_transaction(self.f.admin,self.f.scope,source_id=self.outside[1],target_id=self.outside[0],state='active',
            expected_redirect_revision=0,expected_source_revision=1,expected_target_revision=1,reason='Synthetic independent outside alias',operation_id='outside-fixed-alias')
        self.h.apply();self.assertEqual(self.meaning(3)['endpoints']['object_entity_id']['interpreted_entity_id'],self.outside[1])
        self.h.drain();self.h.compensate();self.assertEqual(self.meaning(4)['endpoints']['object_entity_id']['interpreted_entity_id'],self.outside[1])

    def test_later_fixed_meaning_capture_blocks_compensation_without_overwriting(self):
        self.h.apply();self.h.drain();record=self.store.get_assertion(self.f.admin,self.f.scope,self.aid)
        with self.store.transaction():self.api._capture_in_transaction(self.f.admin,self.f.scope,assertion_id=self.aid,assertion_revision=3,
            expected_body_fingerprint=digest(record['body']),basis_digest='synthetic-later-meaning-capture',operation_id='capture-after-merge')
        anchors=self.anchors();before=self.h.snapshot();self.assertFalse(self.h.comp_plan()['execution_available'])
        with self.assertRaises(PlatformError):self.h.compensate()
        self.assertEqual(self.anchors(),anchors);self.assertEqual(self.h.snapshot(),before)

    def test_exact_command_replays_do_not_duplicate_copied_interpretations(self):
        plan=self.h.preview();merged=self.h.apply(plan_digest=plan['plan_digest']);anchors=self.anchors();before=self.h.snapshot()
        self.assertEqual(self.h.apply(plan_digest=plan['plan_digest']),merged);self.assertEqual(self.anchors(),anchors);self.assertEqual(self.h.snapshot(),before)
        self.h.drain();undo_plan=self.h.comp_plan();undone=self.h.compensate(plan_digest=undo_plan['plan_digest']);anchors=self.anchors();before=self.h.snapshot()
        self.assertEqual(self.h.compensate(plan_digest=undo_plan['plan_digest']),undone);self.assertEqual(self.anchors(),anchors);self.assertEqual(self.h.snapshot(),before)

    def test_native_copy_failure_rolls_back_all_migration_effects(self):
        import seraph_platform.interpretation_revision as copies
        anchors=self.anchors();before=self.h.snapshot()
        with patch.object(copies,'carry',side_effect=RuntimeError('Synthetic native meaning copy failure')):
            with self.assertRaises(RuntimeError):self.h.apply()
        self.assertEqual(self.anchors(),anchors);self.assertEqual(self.h.snapshot(),before)

    def test_pin_on_the_endpoint_being_merged_still_requires_explicit_reinterpretation(self):
        record=self.store.get_assertion(self.f.admin,self.f.scope,self.aid)
        with self.store.transaction():self.api._capture_in_transaction(self.f.admin,self.f.scope,assertion_id=self.aid,assertion_revision=2,
            expected_body_fingerprint=digest(record['body']),basis_digest='synthetic-fixed-source',operation_id='fix-source-before-merge')
        plan=self.h.preview();self.assertFalse(plan['execution_available'])
        self.assertIn('CURRENT_INTERPRETATION_COPY_REVIEW_REQUIRED',plan['blockers'])
        self.assertIn('RETAINED_KEY_OWNERSHIP_REVIEW_REQUIRED',plan['blockers'])
        row=next(r for r in plan['assertion_revisions'] if r['assertion_id']==self.aid and r['current']);self.assertFalse(row['fixed_counterpart_copy_ready'])
        before=self.h.snapshot();anchors=self.anchors()
        with self.assertRaises(PlatformError):self.h.apply(plan_digest=plan['plan_digest'])
        self.assertEqual(self.h.snapshot(),before);self.assertEqual(self.anchors(),anchors)
