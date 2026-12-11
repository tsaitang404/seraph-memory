"""Private durable choice/cancellation leaves mappings and sync fences intact."""
import sqlite3
import unittest
from contextlib import closing
from unittest.mock import patch
from seraph_platform import PlatformStore,PlatformError
from seraph_platform.trilium_note_selection_storage import NoteSelections
from seraph_platform.trilium_sync_identity import TriliumSyncIdentity
import test_trilium_note_selection as fixtures


class StoredSelectionTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.NoteSelectionTests();self.h.setUp();self.addCleanup(self.h.doCleanups)
  self.store=self.h.store;self.session=self.h.session;self.scope=self.h.scope;self.root=self.h.h.f.ids[1];self.instance='merge-import';self.api=NoteSelections(self.store)
 def record(self,preferred=None,version=0,operation='record-choice',**overrides):
  preferred=preferred or self.h.maps[0];plan=self.h.preview(preferred)
  args=dict(mapping_id=self.h.h.mapping,expected_revision=1,preferred_mapping_id=preferred,preview_digest=plan['plan_digest'],expected_selection_revision=version,
   decision_source_id=self.h.h.f.proof['source_id'],decision_source_revision=1,reason='Synthetic explicit primary routing choice',operation_id=operation,confirm_selection=True)
  args.update(overrides);return self.api._record_local(self.session,self.scope,**args)
 def state(self,api=None):return (api or self.api).get(self.session,self.scope,canonical_entity_id=self.root,instance_id=self.instance)
 def cancel(self,version=1,operation='cancel-choice',**overrides):
  args=dict(canonical_entity_id=self.root,instance_id=self.instance,expected_selection_revision=version,reason='Synthetic explicit cancellation',operation_id=operation,confirm_cancel=True);args.update(overrides)
  return self.api._cancel_local(self.session,self.scope,**args)
 def test_record_reopen_and_cancel_preserve_both_notes_and_do_not_resume_sync(self):
  before={t:[tuple(r) for r in self.store.db.execute('SELECT * FROM '+t)] for t in ('trilium_sync_maps','trilium_sync_baselines','trilium_identity_reviews')}
  result=self.record();self.assertTrue(result['choice_saved']);self.assertFalse(result['synchronization_resumed']);self.assertEqual(self.state()['revision'],1)
  with closing(PlatformStore(self.store.path)) as store:self.assertEqual(self.state(NoteSelections(store))['selection'],result)
  cancelled=self.cancel();self.assertEqual(cancelled['revision'],2);self.assertIsNone(cancelled['preferred_mapping_id']);self.assertEqual(self.state()['selection']['action'],'cancel')
  self.assertEqual(before,{t:[tuple(r) for r in self.store.db.execute('SELECT * FROM '+t)] for t in before})
  for mapping in self.h.maps:self.assertFalse(TriliumSyncIdentity(self.store).get(self.session,self.scope,mapping_id=mapping)['resume_eligible'])
  self.assertFalse(self.store.db.execute('PRAGMA foreign_key_check').fetchall())
 def test_same_request_replays_without_adding_history_and_does_not_replace_later_choice(self):
  preferred=self.h.maps[0];plan=self.h.preview(preferred)
  first=self.record(preferred,preview_digest=plan['plan_digest']);before=self.store.db.total_changes
  self.assertEqual(self.record(preferred,preview_digest=plan['plan_digest']),first);self.assertEqual(before,self.store.db.total_changes)
  self.cancel();self.assertEqual(self.record(preferred,preview_digest=plan['plan_digest']),first);self.assertEqual(self.state()['revision'],2)
 def test_changing_primary_requires_current_selection_revision(self):
  self.record();self.assertEqual(self.record(self.h.maps[1],version=1,operation='replace-choice')['revision'],2)
  with self.assertRaises(PlatformError) as error:self.record(version=0,operation='stale-choice')
  self.assertEqual(error.exception.code,'REVISION_CONFLICT');self.assertEqual(self.state()['revision'],2)
 def test_confirmations_and_replay_permissions_are_rechecked(self):
  with self.assertRaises(PlatformError):self.record(confirm_selection=False)
  self.record()
  from seraph_platform.core import request_authority
  with request_authority([self.scope],['read']),self.assertRaises(PlatformError):self.record()
  with self.assertRaises(PlatformError):self.cancel(confirm_cancel=False)
  self.assertEqual(self.state()['revision'],1)
 def test_late_event_failure_rolls_back_choice_and_operation(self):
  with patch.object(self.store,'_event',side_effect=RuntimeError('Synthetic late event failure')),self.assertRaises(RuntimeError):self.record()
  self.assertEqual(self.state()['revision'],0)
  self.assertIsNone(self.store.db.execute("SELECT 1 FROM operations WHERE operation_id='record-choice'").fetchone())
 def test_late_cancellation_failure_preserves_the_recorded_choice(self):
  self.record()
  with patch.object(self.store,'_event',side_effect=RuntimeError('Synthetic late cancellation failure')),self.assertRaises(RuntimeError):self.cancel()
  self.assertEqual(self.state()['revision'],1);self.assertEqual(self.state()['selection']['action'],'select')
  self.assertIsNone(self.store.db.execute("SELECT 1 FROM operations WHERE operation_id='cancel-choice'").fetchone())
 def test_nested_writer_context_cannot_adopt_an_older_reader_snapshot(self):
  with self.store.transaction(),self.assertRaises(PlatformError) as error:self.record()
  self.assertEqual(error.exception.code,'ENTITY_REDIRECT_CONTEXT');self.assertEqual(self.state()['revision'],0)
 def test_unresolved_delivery_blocks_cancellation_without_appending_an_event(self):
  self.record();before=self.store.db.execute('SELECT count(*) FROM outbox').fetchone()[0]
  with patch('seraph_platform.sync_identity_interlock.inspect_sync_interlock',return_value={'blocked':True}),self.assertRaises(PlatformError) as error:self.cancel()
  self.assertEqual(error.exception.code,'SYNCHRONIZATION_IN_FLIGHT');self.assertEqual(self.state()['revision'],1)
  self.assertEqual(self.store.db.execute('SELECT count(*) FROM outbox').fetchone()[0],before)
 def test_cancellation_retains_history_and_repeated_cancel_is_not_a_new_decision(self):
  self.record();receipt=self.cancel();self.assertEqual(self.cancel(),receipt)
  with self.assertRaises(PlatformError):self.cancel(version=2,operation='second-cancel')
  self.assertEqual(self.store.db.execute('SELECT count(*) FROM trilium_note_selection_revisions').fetchone()[0],2)
  for sql in ("UPDATE trilium_note_selection_revisions SET action='cancel'",'DELETE FROM trilium_note_selection_revisions'):
   with self.assertRaises(sqlite3.IntegrityError):self.store.db.execute(sql)
 def test_fake_storage_row_cannot_be_read_as_native_selection(self):
  self.record();db=self.store.db
  row=list(db.execute('SELECT * FROM trilium_note_selection_revisions').fetchone());row[3]=2;row[-2]='synthetic-unproven-choice'
  with self.store.transaction():db.execute('INSERT INTO trilium_note_selection_revisions VALUES (?,?,?,?,?,?,?,?,?,?,?,?)',row)
  with self.assertRaises(PlatformError) as error:self.state()
  self.assertEqual(error.exception.code,'MAPPING_INTEGRITY')
 def test_replace_cannot_reuse_an_old_operation_to_delete_an_earlier_revision(self):
  self.record();db=self.store.db;row=list(db.execute('SELECT * FROM trilium_note_selection_revisions').fetchone());row[3]=2
  with self.assertRaises(sqlite3.IntegrityError):db.execute('INSERT OR REPLACE INTO trilium_note_selection_revisions VALUES (?,?,?,?,?,?,?,?,?,?,?,?)',row)
  self.assertEqual(self.state()['revision'],1);self.assertEqual(db.execute('SELECT count(*) FROM trilium_note_selection_revisions').fetchone()[0],1)
 def test_public_tools_reuse_authorized_commands_without_exposing_private_helpers(self):
  from seraph_platform.service import ToolService
  names=ToolService(self.store,[]).tools
  self.assertIn('trilium_note_selection_select',names);self.assertIn('trilium_note_selection_cancel',names)
  self.assertNotIn('_record_local',names);self.assertNotIn('_cancel_local',names)
