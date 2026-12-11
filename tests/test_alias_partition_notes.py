"""Original note bindings and projected alias identity, without remote writes."""
import copy
import unittest
from unittest.mock import patch
from seraph_platform import PlatformError
from seraph_platform.core import digest
from seraph_platform.entity_split_alias_release import AliasPartitionRelease
from seraph_platform.entity_split_alias_commands import EntitySplitAliasCommands
from seraph_platform.entity_split_identity import SplitIdentityPreview
from seraph_platform.entity_split_notes import inspect_alias_note_disposition
import test_entity_merge_imports as fixtures


class AliasNotePlanTests(unittest.TestCase):
    def setUp(self):
        self.h=h=fixtures.ImportedMergeTests();h.setUp();self.addCleanup(h.doCleanups)
        self.f=h.f
        for index in (0,1):h.bind_sync_note(index)
        h.plan=h.preview()
        h.api._apply_local(self.f.admin,self.f.scope,source_id=h.ids[0],target_id=h.ids[1],
            expected_source_revision=1,expected_target_revision=1,plan_digest=h.plan['plan_digest'],
            decision_source_id=h.proof['source_id'],decision_source_revision=1,decision='same_real_entity',
            reason='Synthetic preserved competing notes',operation_id='merge-import',preserve_competing_notes=True)
        self.api=AliasPartitionRelease(h.store)
        self.args=dict(source_entity_id=h.ids[1],expected_source_revision=1,
            targets=[dict(entity_id=h.ids[0],expected_revision=1)])
        raw=SplitIdentityPreview(h.store).preview(self.f.admin,self.f.scope,**self.args)
        self.args['decisions']=[dict(entity_id=m['entity_id'],expected_entity_revision=m['entity_revision'],
            expected_redirect_revision=m['redirect_revision'],expected_keys_fingerprint=m['key_inventory_fingerprint'],
            action='release_alias' if m['entity_id']==h.ids[0] else 'retain_redirect_edge') for m in raw['members']]

    def plan(self):return self.api.preview(self.f.admin,self.f.scope,**self.args)

    def test_all_original_bindings_are_retained_with_exact_projected_identity(self):
        plan=self.plan();notes=plan['note_obligations'];self.assertEqual(notes['notes_checked'],2)
        self.assertEqual(notes['fingerprint'],digest({k:v for k,v in notes.items() if k!='fingerprint'}))
        for row in notes['notes']:
            self.assertEqual(row['current_canonical_entity_id'],self.h.ids[1])
            self.assertEqual(row['projected_canonical_entity_id'],row['entity_id'])
            self.assertEqual(row['identity_will_change'],row['entity_id']==self.h.ids[0])
            self.assertEqual(row['required_disposition'],'retain_original_binding_and_pause')
            self.assertIn('baseline_fingerprints',row);self.assertIn('binding_event_id',row)
        for key in ('execution_supported','bindings_changed','baselines_changed','write_fences_installed',
                    'notes_deleted','synchronization_resumed','remote_observation_performed','authorization_granted'):
            self.assertFalse(notes[key],key)

    def test_public_plan_carries_same_complete_inventory_without_granting_execution(self):
        public=EntitySplitAliasCommands(self.h.store).preview(self.f.admin,self.f.scope,**self.args)
        self.assertEqual(public['note_obligations'],self.plan()['note_obligations'])
        self.assertFalse(public['execution_available'])
        self.assertIn('SPLIT_NOTE_FENCING_REQUIRED',public['blockers'])

    def test_preview_reads_no_private_note_body_and_performs_zero_writes(self):
        before=self.h.snapshot();changes=self.h.store.db.total_changes
        result=self.plan()
        self.assertEqual(before,self.h.snapshot());self.assertEqual(changes,self.h.store.db.total_changes)
        self.assertNotIn('Synthetic manual',str(result['note_obligations']))

    def test_note_baseline_drift_changes_full_plan(self):
        before=self.plan();mapping=before['note_obligations']['notes'][0]['mapping_id']
        self.h.store.db.execute("UPDATE trilium_sync_baselines SET remote_revision='synthetic-changed' WHERE mapping_id=?",(mapping,))
        after=self.plan();self.assertNotEqual(before['plan_digest'],after['plan_digest'])
        self.assertNotEqual(before['note_obligations']['fingerprint'],after['note_obligations']['fingerprint'])

    def test_complete_inventory_budget_is_not_truncated(self):
        before=self.h.snapshot()
        with patch('seraph_platform.entity_merge_notes.MAX_NOTES',1),self.assertRaises(PlatformError):self.plan()
        self.assertEqual(before,self.h.snapshot())

    def test_initial_unreviewed_projection_remains_unknown_instead_of_unchanged(self):
        args={k:v for k,v in self.args.items() if k!='decisions'}
        plan=self.api.preview(self.f.admin,self.f.scope,**args)
        self.assertFalse(plan['note_obligations']['projection_complete'])
        for note in plan['note_obligations']['notes']:
            self.assertIsNone(note['identity_will_change'])
            self.assertIsNone(note['projected_canonical_entity_id'])
        self.assertFalse(plan['internal_release_available'])

    def test_incomplete_or_duplicate_projection_is_rejected(self):
        identity=SplitIdentityPreview(self.h.store).preview(self.f.admin,self.f.scope,**self.args)
        for duplicate in (False,True):
            malformed=copy.deepcopy(identity)
            if duplicate:malformed['projected_groups'].append(copy.deepcopy(malformed['projected_groups'][0]))
            else:malformed['projected_groups'].pop()
            with self.subTest(duplicate=duplicate),self.h.store.transaction(read_only=True),self.assertRaises(PlatformError):
                inspect_alias_note_disposition(self.h.store,self.f.admin,self.f.scope,malformed)
