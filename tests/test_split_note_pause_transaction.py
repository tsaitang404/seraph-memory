"""Shared note fencing stays inside the parent SQLite transaction."""
import copy
import unittest
from unittest.mock import patch
from seraph_platform import PlatformError
from seraph_platform.entity_split_notes import inspect_split_notes,pause_preserved_notes
from seraph_platform.trilium_sync_pause import TriliumSyncPause
import test_entity_merge_imports as fixtures


class NotePauseTransactionTests(unittest.TestCase):
    def setUp(self):
        self.h=fixtures.ImportedMergeTests();self.h.setUp();self.addCleanup(self.h.doCleanups)
        self.s=self.h.store;self.f=self.h.f
        for index in (0,1):self.h.bind_sync_note(index)
        self.members=set(self.h.ids)
        self.entities=[dict(component_members=sorted(self.members))]

    def preview(self):
        with self.s.transaction(read_only=True):
            return inspect_split_notes(self.s,self.f.admin,self.f.scope,self.entities,preserve_notes=True)

    def pause(self,plan):
        return pause_preserved_notes(self.s,self.f.admin,self.f.scope,self.members,plan,operation_id='synthetic-parent')

    def snapshot(self):
        return {r[0]:[tuple(row) for row in self.s.db.execute('SELECT * FROM "'+r[0]+'"')]
            for r in self.s.db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchall()}

    def test_both_notes_pause_with_original_bindings_and_verified_native_receipts(self):
        plan=self.preview()
        with self.s.transaction():result=self.pause(plan)
        self.assertEqual(len(result),2)
        for row in result:
            self.assertEqual(row['pause_revision'],1)
            self.assertTrue(row['pause_command']['paused'])
            self.assertIn(row['note']['entity_id'],self.members)
        after=self.preview()
        for old,new in zip(plan['notes'],after['notes']):
            self.assertFalse(old['current_pause_active']);self.assertTrue(new['current_pause_active'])
            for key in ('mapping_id','entity_id','note_id','mapping_revision','baseline_fingerprints','binding_event_id'):
                self.assertEqual(old[key],new[key])

    def test_second_pause_failure_rolls_back_all_rows_and_epochs(self):
        plan=self.preview();before=self.snapshot();native=TriliumSyncPause.set;calls=[]
        def failing(api,*args,**kwargs):
            calls.append(kwargs['mapping_id'])
            if len(calls)==2:raise RuntimeError('Synthetic second pause failure')
            return native(api,*args,**kwargs)
        with patch.object(TriliumSyncPause,'set',failing),self.assertRaises(RuntimeError),self.s.transaction():self.pause(plan)
        self.assertEqual(len(calls),2);self.assertEqual(before,self.snapshot())

    def test_parent_failure_after_both_pauses_rolls_back_everything(self):
        plan=self.preview();before=self.snapshot()
        with self.assertRaises(RuntimeError),self.s.transaction():
            self.pause(plan);raise RuntimeError('Synthetic parent failure')
        self.assertEqual(before,self.snapshot())

    def test_preexisting_pauses_reuse_original_commands_without_writes(self):
        plan=self.preview()
        with self.s.transaction():first=self.pause(plan)
        # Inspection uses a separate read-only snapshot, as native parents do.
        plan=self.preview();before=self.snapshot()
        with self.s.transaction():second=self.pause(plan)
        self.assertEqual(first,second);self.assertEqual(before,self.snapshot())

    def test_stale_baseline_cannot_pause_any_notes(self):
        plan=self.preview()
        self.s.db.execute("UPDATE trilium_sync_baselines SET remote_revision='synthetic-new' WHERE mapping_id=?",(plan['notes'][0]['mapping_id'],))
        before=self.snapshot()
        with self.assertRaises(PlatformError),self.s.transaction():self.pause(plan)
        self.assertEqual(before,self.snapshot())

    def test_duplicate_or_unconfirmed_inventory_is_rejected_before_any_pause(self):
        for kind in ('duplicate','unconfirmed'):
            plan=copy.deepcopy(self.preview())
            if kind=='duplicate':plan['notes'][1]=copy.deepcopy(plan['notes'][0])
            else:plan['preservation_confirmed']=False
            before=self.snapshot()
            with self.subTest(kind=kind),self.assertRaises(PlatformError),self.s.transaction():self.pause(plan)
            self.assertEqual(before,self.snapshot())

    def test_independent_or_readonly_calls_cannot_install_pauses(self):
        plan=self.preview();before=self.snapshot()
        with self.assertRaises(PlatformError):self.pause(plan)
        with self.s.transaction(read_only=True),self.assertRaises(PlatformError):self.pause(plan)
        self.assertEqual(before,self.snapshot())
