"""Split previews preserve exact mapped notes and cannot resume synchronization."""
import unittest
from unittest.mock import patch
from seraph_platform import PlatformError
from seraph_platform.entity_split_preview import EntitySplitPreview
import test_entity_merge_imports as fixtures


class SplitNoteTests(unittest.TestCase):
    def setUp(self):
        self.h = h = fixtures.ImportedMergeTests()
        h.setUp()
        self.addCleanup(h.doCleanups)
        self.f = h.f
        self.api = EntitySplitPreview(h.store)

    def preview(self):
        h = self.h
        return self.api.preview(self.f.admin, self.f.scope, source_entity_id=h.ids[0],
            expected_source_revision=1, targets=[dict(entity_id=h.ids[1], expected_revision=1)])

    def snapshot(self):
        store = self.h.store
        return {table: [tuple(r) for r in store.db.execute('SELECT * FROM '+table+' ORDER BY rowid')]
                for table in ('trilium_sync_maps', 'trilium_sync_baselines', 'operations', 'outbox')}

    def test_unmapped_entities_have_no_note_obligations_or_new_resources(self):
        before = self.snapshot()
        result = self.preview()['note_obligations']
        self.assertEqual(result['notes'], [])
        self.assertEqual(result['blockers'], [])
        self.assertEqual(before, self.snapshot())

    def test_single_source_note_requires_disposition_even_without_competition(self):
        self.h.bind_sync_note(0)
        before = self.snapshot()
        result = self.preview()['note_obligations']
        self.assertEqual(result['notes_checked'], 1)
        self.assertIn('SPLIT_NOTE_DISPOSITION_REQUIRED', result['blockers'])
        self.assertEqual(result['notes'][0]['disposition'], 'undecided')
        self.assertFalse(result['write_fences_installed'])
        self.assertFalse(result['notes'][0]['current_sync_write_blocked'])
        self.assertTrue(result['notes'][0]['planned_write_fence_required'])
        self.assertEqual(before, self.snapshot())

    def test_target_note_also_requires_explicit_disposition(self):
        _, _, mapping = self.h.bind_sync_note(1)
        note = self.preview()['note_obligations']['notes'][0]
        self.assertEqual(note['mapping_id'], mapping)
        self.assertEqual(note['entity_id'], self.h.ids[1])
        self.assertEqual(note['disposition'], 'undecided')

    def test_both_notes_retained_without_automatic_primary_or_manual_content(self):
        for index in (0, 1):
            self.h.bind_sync_note(index)
        before = self.snapshot()
        result = self.preview()['note_obligations']
        self.assertEqual(result['notes_checked'], 2)
        for flag in ('bindings_changed', 'baselines_changed', 'notes_deleted', 'primary_chosen',
                     'synchronization_resumed', 'remote_observation_performed', 'authorization_granted'):
            self.assertFalse(result[flag])
        self.assertNotIn('Synthetic manual', str(result))
        self.assertEqual(before, self.snapshot())

    def test_baseline_version_drift_changes_plan_digest(self):
        _, _, mapping = self.h.bind_sync_note(0)
        old = self.preview()['plan_digest']
        self.h.store.db.execute("UPDATE trilium_sync_baselines SET remote_revision='changed' WHERE mapping_id=?", (mapping,))
        self.assertNotEqual(old, self.preview()['plan_digest'])

    def test_existing_note_budget_is_not_bypassed(self):
        self.h.bind_sync_note(0)
        before = self.snapshot()
        with patch('seraph_platform.entity_merge_notes.MAX_BYTES', 1):
            with self.assertRaises(PlatformError) as error:
                self.preview()
            self.assertEqual(error.exception.code, 'MERGE_PREVIEW_LIMIT')
        self.assertEqual(before, self.snapshot())

    def test_unknown_delivery_attempt_blocks_split_after_negative_observation(self):
        import test_sync_identity_interlock as attempts
        h = attempts.SyncIdentityInterlockTests()
        h.setUp()
        self.addCleanup(h.doCleanups)
        delivery = h.h
        native = delivery.remote.respond
        def respond(payload):
            if payload['action'] == 'compare_replace':
                return 503, {'error': 'SYNTHETIC'}
            return native(payload)
        delivery.remote.respond = respond
        self.assertEqual(delivery.send()['state'], 'expected_present')
        calls = len(delivery.remote.calls)
        before = delivery.store.db.total_changes
        result = EntitySplitPreview(delivery.store).preview(delivery.session, delivery.scope,
            source_entity_id=h.entity, expected_source_revision=h.source_revision,
            targets=[dict(entity_id=h.target, expected_revision=1)])
        self.assertIn('SYNCHRONIZATION_IN_FLIGHT', result['blockers'])
        self.assertTrue(result['note_obligations']['sync_interlock']['blocked'])
        self.assertEqual(before, delivery.store.db.total_changes)
        self.assertEqual(calls, len(delivery.remote.calls))


if __name__ == '__main__':
    unittest.main()
