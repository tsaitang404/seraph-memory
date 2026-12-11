"""Checkpoint coverage includes retained references beyond raw current IDs."""
import json,unittest
from unittest.mock import patch
from seraph_platform import PlatformError
from seraph_platform.core import digest,encode
from seraph_platform.assertion_interpretation import AssertionInterpretation
from seraph_platform.entity_redirects import EntityRedirects
from seraph_platform.interpretation_checkpoint import capture
from seraph_platform.entity_split_checkpoint import capture_split_checkpoint
import test_interpretation_retention as fixtures


class InterpretationCheckpointTests(unittest.TestCase):
    def setUp(self):
        self.h=fixtures.InterpretationRetentionTests();self.addCleanup(self.h.doCleanups);self.h.setUp()
        self.f=self.h.f;self.store=self.h.store;self.ids=self.h.h.ids;self.aid=self.h.h.incoming['assertion_id']
        self.h.capture(self.aid);self.h.release()
    def guard(self,ids=None):
        with self.store.transaction(read_only=True):return capture(self.store,self.f.scope,[self.aid] if ids is None else ids)
    def checkpoint(self):
        with self.store.transaction(read_only=True):return capture_split_checkpoint(self.store,self.f.admin,self.f.scope,entity_ids=[self.ids['root']],support_reviews=[])
    def advance(self):
        old=self.store.get_assertion(self.f.admin,self.f.scope,self.aid);ref=old['evidence'][0]
        self.store.revise_assertion(self.f.admin,self.f.scope,self.aid,body=dict(old['body'],object_entity_id=self.ids['b']),
            source_id=ref['source_id'],source_revision=ref['source_revision'],expected_revision=1,reason='Synthetic new endpoint',operation_id='checkpoint-current-away')

    def test_retained_reference_is_found_when_raw_alias_has_left_component(self):
        before=self.store.db.total_changes;value=self.checkpoint()
        self.assertEqual(value['schema'],'seraph.entity-split-checkpoint/2')
        record=next(r for r in value['related_assertions'] if r['assertion_id']==self.aid)
        self.assertEqual(record['interpretation']['endpoints']['object_entity_id']['interpreted_entity_id'],self.ids['root'])
        self.assertEqual(value['interpretation_checkpoint']['rows_checked'],2);self.assertEqual(before,self.store.db.total_changes)
        self.assertNotIn('private incoming relationship',str(value));self.assertNotIn('opaque-native-basis',str(value))

    def test_historical_retained_reference_still_protects_current_head_outside_component(self):
        self.advance();value=self.checkpoint();record=next(r for r in value['related_assertions'] if r['assertion_id']==self.aid)
        self.assertEqual(record['revision'],2);self.assertEqual(record['interpretation']['endpoints']['object_entity_id']['interpreted_entity_id'],self.ids['b'])
        historical=value['interpretation_checkpoint']['revisions'];self.assertEqual({r['revision'] for r in historical if r['assertion_id']==self.aid},{1,2})

    def test_new_historical_pin_changes_guard_without_changing_current_body_or_revision(self):
        before=self.checkpoint();claim=self.h.h.claim['assertion_id'];old=self.store.get_assertion(self.f.admin,self.f.scope,claim)
        self.h.capture(claim,1);after=self.checkpoint()
        self.assertNotEqual(before['fingerprint'],after['fingerprint']);self.assertEqual(self.store.get_assertion(self.f.admin,self.f.scope,claim),old)
        self.assertEqual(after['interpretation_checkpoint']['rows_checked'],before['interpretation_checkpoint']['rows_checked']+1)

    def test_unpinned_historical_counterpart_resolution_changes_meaning_guard(self):
        self.advance();before=self.guard()
        with self.store.transaction():EntityRedirects(self.store)._append_in_transaction(self.f.admin,self.f.scope,source_id=self.ids['b'],target_id=self.ids['root'],
            state='active',expected_redirect_revision=2,expected_source_revision=1,expected_target_revision=1,
            reason='Synthetic reactivated alias',operation_id='checkpoint-reactivate')
        after=self.guard();a=next(r for r in before['revisions'] if r['revision']==2);b=next(r for r in after['revisions'] if r['revision']==2)
        self.assertEqual(a['anchors_digest'],b['anchors_digest']);self.assertNotEqual(a['meaning_digest'],b['meaning_digest'])
        self.assertNotEqual(before['inventory_digest'],after['inventory_digest'])

    def test_unrelated_assertion_pin_does_not_change_selected_guard(self):
        before=self.guard();self.h.capture(self.h.h.claim['assertion_id'],1);self.assertEqual(before,self.guard())

    def test_offline_basis_tampering_is_bound_even_when_body_and_meaning_match(self):
        before=self.guard()
        # Isolated corruption fixture: restore the exact guard afterwards so
        # this tests the row binding, rather than only missing-schema rejection.
        with self.store.transaction():
            sql=self.store.db.execute("SELECT sql FROM sqlite_master WHERE name='assertion_interpretation_no_update'").fetchone()[0]
            self.store.db.execute('DROP TRIGGER assertion_interpretation_no_update')
            self.store.db.execute('UPDATE assertion_interpretations SET basis_digest=? WHERE assertion_id=?',('different synthetic basis',self.aid))
            self.store.db.execute(sql)
        after=self.guard();self.assertEqual(before['revisions'][0]['meaning_digest'],after['revisions'][0]['meaning_digest'])
        self.assertNotEqual(before['inventory_digest'],after['inventory_digest'])

    def test_historical_body_budget_is_checked_before_reading_any_original_body(self):
        claim=self.h.h.claim['assertion_id'];self.h.capture(claim,1)
        with self.store.transaction():
            self.store.db.execute('DROP TRIGGER immutable_assertion_revisions_update')
            self.store.db.execute('UPDATE assertion_revisions SET body_json=? WHERE assertion_id=? AND revision=1',(json.dumps(dict(text='x'*800001)),claim))
        with patch.object(AssertionInterpretation,'_body',side_effect=AssertionError('No body read')):
            with self.assertRaises(PlatformError) as error:self.guard([claim])
        self.assertEqual(error.exception.code,'SPLIT_PLAN_LIMIT')

    def test_weakened_schema_cannot_produce_a_successful_empty_guard(self):
        with self.store.transaction():self.store.db.execute('DROP TRIGGER assertion_interpretation_no_update')
        with self.assertRaises(PlatformError) as error:self.guard([])
        self.assertEqual(error.exception.code,'MAPPING_INTEGRITY')

    def test_oversized_anchor_metadata_is_rejected_before_body_or_digest_loading(self):
        with self.store.transaction():
            sql=self.store.db.execute("SELECT sql FROM sqlite_master WHERE name='assertion_interpretation_no_update'").fetchone()[0]
            self.store.db.execute('DROP TRIGGER assertion_interpretation_no_update')
            self.store.db.execute('UPDATE assertion_interpretations SET basis_digest=? WHERE assertion_id=?',('x'*(8*1024*1024+1),self.aid))
            self.store.db.execute(sql)
        with patch.object(AssertionInterpretation,'_body',side_effect=AssertionError('No body read')):
            with self.assertRaises(PlatformError) as error:self.guard()
        self.assertEqual(error.exception.code,'SPLIT_PLAN_LIMIT')


class CheckpointCompensationIntegrationTests(unittest.TestCase):
    def pin(self,store,actor,scope,aid):
        with store.transaction():AssertionInterpretation(store)._capture_in_transaction(actor,scope,assertion_id=aid,assertion_revision=1,
            expected_body_fingerprint=digest(store.get_assertion(actor,scope,aid,1)['body']),basis_digest='synthetic subsequent review',operation_id='later-pin-review')

    def test_split_compensation_rejects_later_historical_pin_before_scope_waiver(self):
        import test_entity_split_compensation as native
        h=native.SplitCompensationTests();self.addCleanup(h.doCleanups);h.setUp();aid=h.h.h.claim['assertion_id']
        self.pin(h.store,h.f.admin,h.f.scope,aid);before=h.store.db.total_changes
        with self.assertRaises(PlatformError) as error:h.compensate()
        self.assertEqual(error.exception.code,'REVISION_CONFLICT');self.assertEqual(before,h.store.db.total_changes)

    def test_merge_compensation_rejects_later_historical_pin_before_scope_waiver(self):
        import test_entity_merge_compensation as native
        h=native.CoreCompensationTests();self.addCleanup(h.doCleanups);h.setUp();aid=h.h.claim['assertion_id']
        self.assertEqual(h.merged['interpretation_checkpoint']['rows_checked'],0)
        self.pin(h.f.store,h.f.admin,h.f.scope,aid);before=h.f.store.db.total_changes
        with self.assertRaises(PlatformError) as error:h.compensate()
        self.assertEqual(error.exception.code,'REVISION_CONFLICT');self.assertEqual(before,h.f.store.db.total_changes)

    def test_old_split_checkpoint_is_preserved_but_not_executable(self):
        import test_entity_split_compensation as native
        h=native.SplitCompensationTests();self.addCleanup(h.doCleanups);h.setUp()
        row=h.store.db.execute("SELECT result_json FROM operations WHERE operation_id='split'").fetchone()
        value=json.loads(row[0]);checkpoint=value['compensation_checkpoint'];checkpoint['schema']='seraph.entity-split-checkpoint/1'
        checkpoint.pop('interpretation_checkpoint')
        for record in checkpoint['related_assertions']:record.pop('interpretation')
        checkpoint['fingerprint']=digest({k:v for k,v in checkpoint.items() if k!='fingerprint'})
        with h.store.transaction():
            h.store.db.execute('DROP TRIGGER immutable_operations_update')
            h.store.db.execute("UPDATE operations SET result_json=? WHERE operation_id='split'",(encode(value),))
        before=h.store.db.total_changes
        with self.assertRaises(PlatformError) as error:h.preview()
        self.assertEqual(error.exception.code,'SPLIT_COMPENSATION_UNSUPPORTED');self.assertEqual(before,h.store.db.total_changes)


if __name__=='__main__':unittest.main()
