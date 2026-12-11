"""Compensating candidate versions require unchanged native split protection."""
import unittest
from unittest.mock import patch
from seraph_platform import PlatformError, Session
from seraph_platform.core import request_authority
import test_entity_split_core as fixtures


class SplitCompensationTests(unittest.TestCase):
    def setUp(self):
        self.h = h = fixtures.SplitCoreTests()
        h.setUp()
        self.addCleanup(h.doCleanups)
        self.f, self.store, self.api = h.f, h.store, h.api
        self.original = h.apply()
        self.plan = self.preview()

    def preview(self, **kw):
        return self.api._compensation_preview(self.f.admin, self.f.scope, original_operation_id='split', **kw)

    def compensate(self, **kw):
        args = dict(original_operation_id='split', plan_digest=self.plan['plan_digest'], reason='Synthetic guarded undo',
                    operation_id='undo-split', confirm_compensation=True)
        args.update(kw)
        return self.api._compensate_local(self.f.admin, self.f.scope, **args)

    def test_restore_endpoints_with_new_revision_and_original_evidence(self):
        before = self.store.db.total_changes
        self.assertEqual(self.plan, self.preview())
        self.assertEqual(before, self.store.db.total_changes)
        result = self.compensate()
        record = self.store.get_assertion(self.f.admin, self.f.scope, self.h.h.claim['assertion_id'])
        old = self.store.get_assertion(self.f.admin, self.f.scope, self.h.h.claim['assertion_id'], 1)
        self.assertEqual(record['revision'], 3)
        self.assertEqual(record['body'], old['body'])
        self.assertEqual(record['evidence'], old['evidence'])
        self.assertEqual(result['restored_assertions'][0]['after_revision'], 3)
        self.assertFalse(result['independent_support_created'])
        self.assertFalse(result['accepted_revisions_transferred'])
        self.assertEqual(self.store.db.execute('SELECT accepted_revision FROM acceptances WHERE assertion_id=?', (record['assertion_id'],)).fetchone()[0], 1)
        self.assertFalse(self.store.db.execute('PRAGMA foreign_key_check').fetchall())

    def test_exact_retry_reuses_receipt_and_changed_retry_is_rejected(self):
        result = self.compensate()
        before = self.h.snapshot()
        self.assertEqual(result, self.compensate())
        self.assertEqual(before, self.h.snapshot())
        with self.assertRaises(PlatformError) as error:
            self.compensate(reason='Changed request')
        self.assertEqual(error.exception.code, 'OPERATION_REUSED')

    def test_later_manual_correction_blocks_preview_and_stale_execution(self):
        claim = self.h.h.claim['assertion_id']
        body = self.store.get_assertion(self.f.admin, self.f.scope, claim)['body']
        body['text'] = 'Later correction must survive'
        self.store.revise_assertion(self.f.admin, self.f.scope, claim, body=body,
            source_id=self.h.h.evidence['source_id'], source_revision=1, expected_revision=2,
            reason='Synthetic later correction', operation_id='later')
        before = self.h.snapshot()
        for call in (self.preview, self.compensate):
            with self.assertRaises(PlatformError) as error:
                call()
            self.assertEqual(error.exception.code, 'REVISION_CONFLICT')
        self.assertEqual(before, self.h.snapshot())

    def test_late_event_failure_rolls_back_restoration_and_inheritance(self):
        before = self.h.snapshot()
        native = self.store._event
        def event(*args, **kw):
            if args[1] == 'entity_split_compensation':
                raise RuntimeError('Synthetic compensation event failure')
            return native(*args, **kw)
        with patch.object(self.store, '_event', side_effect=event), self.assertRaises(RuntimeError):
            self.compensate()
        self.assertEqual(before, self.h.snapshot())
        self.assertEqual(self.compensate()['restored_assertions'][0]['after_revision'], 3)

    def test_unknown_new_reference_blocks_compensation(self):
        self.store.db.execute('CREATE TABLE split_undo_unknown(id TEXT PRIMARY KEY,scope_id TEXT,entity_id TEXT REFERENCES entities(id))')
        self.store.db.execute('INSERT INTO split_undo_unknown VALUES (?,?,?)', ('x', self.f.scope, self.h.h.ids[0]))
        before = self.h.snapshot()
        with self.assertRaises(PlatformError) as error:
            self.compensate()
        self.assertEqual(error.exception.code, 'SPLIT_SCOPE_UNSUPPORTED')
        self.assertEqual(before, self.h.snapshot())

    def test_invalid_native_revision_receipt_cannot_authorize_restore(self):
        from seraph_platform.core import digest
        child = 'split-revision:'+digest([self.f.admin.principal_id, 'split', self.h.h.claim['assertion_id']])
        self.store.db.execute('DROP TRIGGER immutable_operations_update')
        self.store.db.execute("UPDATE operations SET result_json='{}' WHERE operation_id=?", (child,))
        before = self.h.snapshot()
        with self.assertRaises(PlatformError):
            self.compensate()
        self.assertEqual(before, self.h.snapshot())

    def test_original_receipt_without_checkpoint_is_not_retrofitted(self):
        import json
        row = self.store.db.execute("SELECT result_json FROM operations WHERE operation_id='split'").fetchone()
        value = json.loads(row[0])
        del value['compensation_checkpoint']
        self.store.db.execute('DROP TRIGGER immutable_operations_update')
        self.store.db.execute("UPDATE operations SET result_json=? WHERE operation_id='split'", (json.dumps(value),))
        before = self.h.snapshot()
        with self.assertRaises(PlatformError) as error:
            self.preview()
        self.assertEqual(error.exception.code, 'SPLIT_COMPENSATION_UNSUPPORTED')
        self.assertEqual(before, self.h.snapshot())

    def test_parent_receipt_failure_rolls_back_all_compensating_children(self):
        import sqlite3
        self.store.db.execute("CREATE TRIGGER synthetic_undo_receipt BEFORE INSERT ON operations WHEN NEW.operation_id='undo-split' BEGIN SELECT RAISE(ABORT,'synthetic'); END")
        before = self.h.snapshot()
        with self.assertRaises(sqlite3.IntegrityError):
            self.compensate()
        self.assertEqual(before, self.h.snapshot())

    def test_second_compensation_with_new_operation_cannot_reapply_original_plan(self):
        self.compensate()
        before = self.h.snapshot()
        with self.assertRaises(PlatformError) as error:
            self.compensate(operation_id='another-undo')
        self.assertEqual(error.exception.code, 'REVISION_CONFLICT')
        self.assertEqual(before, self.h.snapshot())

    def test_wrong_plan_digest_is_rejected_without_changes(self):
        before = self.h.snapshot()
        with self.assertRaises(PlatformError) as error:
            self.compensate(plan_digest='0'*64)
        self.assertEqual(error.exception.code, 'REVISION_CONFLICT')
        self.assertEqual(before, self.h.snapshot())

    def test_read_delegation_and_missing_confirmation_cannot_compensate(self):
        with request_authority([self.f.scope], ['read', 'admin']), self.assertRaises(PlatformError) as error:
            self.compensate()
        self.assertEqual(error.exception.code, 'INSUFFICIENT_SCOPE')
        with self.assertRaises(PlatformError) as error:
            self.compensate(confirm_compensation=False)
        self.assertEqual(error.exception.code, 'REVIEW_CONFIRMATION_REQUIRED')

    def test_another_admin_uses_explicit_original_actor_and_fresh_plan(self):
        other = Session(self.store.provision_principal(self.f.admin, 'Second reviewer', admin=True))
        args = dict(original_operation_id='split', original_principal_id=self.f.admin.principal_id)
        plan = self.api._compensation_preview(other, self.f.scope, **args)
        result = self.api._compensate_local(other, self.f.scope, **args, plan_digest=plan['plan_digest'],
            reason='Synthetic second reviewer compensation', operation_id='second-undo', confirm_compensation=True)
        self.assertEqual(result['principal_id'], other.principal_id)


if __name__ == '__main__':
    unittest.main()
