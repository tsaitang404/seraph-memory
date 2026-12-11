"""Unrelated immutable interpretations survive real public merge and compensation."""
import unittest
from unittest.mock import patch
from seraph_platform import PlatformError
from seraph_platform.core import digest
from seraph_platform.assertion_interpretation import AssertionInterpretation
import test_entity_merge_commands as fixtures


class MergeUnrelatedInterpretationTests(unittest.TestCase):
    def setUp(self):
        self.h=fixtures.PublicMergeTests();self.addCleanup(self.h.doCleanups);self.h.setUp()
        self.store=self.h.store;self.f=self.h.f
        self.entities=[self.store.create_entity(self.f.admin,self.f.scope,namespace='unrelated-retention',external_key=k,type_key='host',name=k,
            operation_id='unrelated-entity:'+k)['entity_id'] for k in ('left','right')]
        self.claim=self.store.create_assertion(self.f.admin,self.f.scope,body=dict(text='Synthetic unrelated fixed knowledge',subject_id=self.entities[0],predicate='uses',object_entity_id=self.entities[1]),
            source_id=self.h.h.evidence['source_id'],source_revision=1,operation_id='unrelated-claim')['assertion_id']
        self.capture(self.claim)

    def capture(self,assertion):
        record=self.store.get_assertion(self.f.admin,self.f.scope,assertion)
        with self.store.transaction():AssertionInterpretation(self.store)._capture_in_transaction(self.f.admin,self.f.scope,assertion_id=assertion,assertion_revision=record['revision'],
            expected_body_fingerprint=digest(record['body']),basis_digest='synthetic-unrelated-retention',operation_id='capture:'+assertion)

    def anchors(self):
        return [tuple(r) for r in self.store.db.execute('SELECT * FROM assertion_interpretations ORDER BY scope_id,assertion_id,assertion_revision,field')]

    def test_unrelated_fixed_history_does_not_block_public_merge_and_compensation(self):
        anchors=self.anchors();record=self.store.get_assertion(self.f.admin,self.f.scope,self.claim)
        before=self.store.db.total_changes;plan=self.h.preview()
        self.assertTrue(plan['execution_available']);self.assertEqual(self.store.db.total_changes,before)
        audit=plan['scope_reference_contract']['interpretation_reference_contract']
        self.assertTrue(audit['retention_supported']);self.assertFalse(audit['writer_ready']);self.assertFalse(audit['supported'])
        from seraph_platform.entity_merge_core import RETAINED_TABLES
        self.assertIn('assertion_interpretations',RETAINED_TABLES)
        self.h.apply(plan_digest=plan['plan_digest']);self.h.drain()
        self.assertEqual(self.anchors(),anchors);self.assertEqual(self.store.get_assertion(self.f.admin,self.f.scope,self.claim),record)
        self.assertTrue(self.h.comp_plan()['execution_available']);self.h.compensate()
        self.assertEqual(self.anchors(),anchors);self.assertEqual(self.store.get_assertion(self.f.admin,self.f.scope,self.claim),record)
        self.assertFalse(self.store.db.execute('PRAGMA foreign_key_check').fetchall())

    def test_affected_fixed_interpretations_still_require_their_own_writer(self):
        self.capture(self.h.h.claim['assertion_id']);before=self.anchors();plan=self.h.preview()
        self.assertFalse(plan['execution_available']);self.assertIn('CURRENT_INTERPRETATION_COPY_REVIEW_REQUIRED',plan['blockers'])
        with self.assertRaises(PlatformError):self.h.apply(plan_digest=plan['plan_digest'])
        self.assertEqual(self.anchors(),before)

    def test_unknown_schema_is_not_a_retention_waiver(self):
        self.store.db.execute('DROP TRIGGER assertion_interpretation_no_update')
        self.assertFalse(self.h.preview()['execution_available'])

    def test_corrupt_unrelated_interpretation_still_blocks_scope(self):
        with self.store.transaction():
            schema=self.store.db.execute("SELECT sql FROM sqlite_master WHERE name='assertion_interpretation_no_update'").fetchone()[0]
            self.store.db.execute('DROP TRIGGER assertion_interpretation_no_update')
            self.store.db.execute('UPDATE assertion_interpretations SET body_fingerprint=? WHERE assertion_id=?',('0'*64,self.claim))
            self.store.db.execute(schema)
        with self.assertRaises(PlatformError) as error:self.h.preview()
        self.assertEqual(error.exception.code,'MAPPING_INTEGRITY')

    def test_added_interpretation_after_preview_requires_fresh_plan(self):
        plan=self.h.preview();self.capture(self.h.h.claim['assertion_id']);before=self.h.snapshot()
        with self.assertRaises(PlatformError):self.h.apply(plan_digest=plan['plan_digest'])
        self.assertEqual(self.h.snapshot(),before)

    def test_failed_public_event_keeps_unrelated_history_and_rolls_back_merge(self):
        anchors=self.anchors();before=self.h.snapshot();original=self.store._event
        def event(*args,**kw):
            if args[1]=='entity_merge_command':raise RuntimeError('Synthetic public event failure')
            return original(*args,**kw)
        with patch.object(self.store,'_event',side_effect=event):
            with self.assertRaises(RuntimeError):self.h.apply()
        self.assertEqual(self.h.snapshot(),before);self.assertEqual(self.anchors(),anchors)

    def test_later_unrelated_fixed_record_survives_compensation(self):
        self.h.apply();self.h.drain()
        extra=self.store.create_assertion(self.f.admin,self.f.scope,body=dict(text='Synthetic later fixed knowledge',subject_id=self.entities[1],predicate='depends_on',object_entity_id=self.entities[0]),
            source_id=self.h.h.evidence['source_id'],source_revision=1,operation_id='later-unrelated-claim')['assertion_id']
        self.capture(extra);self.h.drain();anchors=self.anchors()
        self.assertTrue(self.h.comp_plan()['execution_available']);self.h.compensate()
        self.assertEqual(self.anchors(),anchors)
        self.assertEqual(self.store.get_assertion(self.f.admin,self.f.scope,extra)['revision'],1)

    def test_retention_metadata_limit_is_checked_before_opaque_rows_are_loaded(self):
        extra=self.store.create_assertion(self.f.admin,self.f.scope,body=dict(text='Synthetic metadata budget fixture',subject_id=self.entities[1],predicate='depends_on',object_entity_id=self.entities[0]),
            source_id=self.h.h.evidence['source_id'],source_revision=1,operation_id='metadata-budget-claim')['assertion_id']
        record=self.store.get_assertion(self.f.admin,self.f.scope,extra)
        # Malformed restored data: keep native schema/triggers; never weaken the
        # ordinary capture API's per-field limits to create the corruption.
        with self.store.transaction():self.store.db.execute('INSERT INTO assertion_interpretations VALUES (?,?,?,?,?,?,?,?,?,?)',
            (self.f.scope,extra,1,'subject_id',self.entities[1],self.entities[1],digest(record['body']),'x'*(9*1024*1024),self.f.admin.principal_id,'oversized-restored-metadata'))
        from seraph_platform.interpretation_retention import interpretation_reference_contract
        with self.store.transaction(read_only=True),patch.object(AssertionInterpretation,'_interpret_in_snapshot',side_effect=AssertionError('No body reads before metadata budget')):
            with self.assertRaises(PlatformError) as error:interpretation_reference_contract(self.store,self.f.scope)
        self.assertEqual(error.exception.code,'MERGE_PREVIEW_LIMIT')
