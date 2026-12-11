"""Hypothetical primary selection preserves every existing note and all fences."""
import hashlib
import json
import threading
import unittest
from unittest.mock import patch
from seraph_platform import PlatformError
from seraph_platform.entity_redirects import EntityRedirects
from seraph_platform.trilium_sync_identity import TriliumSyncIdentity
import test_trilium_identity_review as fixtures


class NoteSelectionTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.IdentityReviewTests();self.h.setUp();self.addCleanup(self.h.doCleanups)
  self.store=self.h.store;self.scope=self.h.scope;self.session=self.h.session;self.api=self.h.api
  self.h.f.undo();self.h.f.bind_sync_note(1)
  with self.store.transaction():EntityRedirects(self.store)._append_in_transaction(self.session,self.scope,source_id=self.h.f.ids[0],target_id=self.h.f.ids[1],state='active',expected_redirect_revision=2,expected_source_revision=1,expected_target_revision=1,reason='Synthetic existing component',operation_id='existing-two-note-component')
  self.maps=[r[0] for r in self.store.db.execute('SELECT id FROM trilium_sync_maps ORDER BY id')]
 def preview(self,preferred=None):return self.api.preview(self.session,self.scope,mapping_id=self.h.mapping,expected_revision=1,preferred_mapping_id=preferred)
 def snapshot(self):
  return {t:[tuple(r) for r in self.store.db.execute('SELECT * FROM '+t)] for t in ('trilium_sync_maps','trilium_sync_baselines','trilium_identity_reviews','migration_decision_events','operations','outbox')}
 def test_unselected_inventory_never_chooses_a_primary_or_grants_execution(self):
  before=self.snapshot();changes=self.store.db.total_changes;plan=self.preview();selection=plan['note_selection']
  self.assertIsNone(selection['preferred_mapping_id']);self.assertTrue(all(c['proposed_role']=='undecided' for c in selection['candidates']))
  self.assertFalse(plan['execution_available']);self.assertIn('MULTIPLE_NOTES_REQUIRE_SELECTION',plan['blockers'])
  self.assertEqual(self.snapshot(),before);self.assertEqual(self.store.db.total_changes,changes)
  self.assertNotIn('Synthetic retained note',json.dumps(plan));self.assertEqual(plan,self.preview())
 def test_either_existing_note_can_be_examined_without_deleting_the_other(self):
  before=self.snapshot();digests=set()
  for mapping in self.maps:
   plan=self.preview(mapping);selection=plan['note_selection'];digests.add(plan['plan_digest'])
   self.assertEqual([c['mapping_id'] for c in selection['candidates'] if c['proposed_role']=='primary'],[mapping])
   self.assertEqual(len([c for c in selection['candidates'] if c['proposed_role']=='preserve_paused']),1)
   self.assertFalse(selection['choice_saved']);self.assertFalse(selection['execution_available']);self.assertFalse(selection['secondary_notes_deleted'])
   self.assertFalse(selection['authorization_granted']);self.assertFalse(selection['remote_observation_performed'])
   self.assertFalse(plan['execution_available']);self.assertEqual(self.snapshot(),before)
  self.assertEqual(len(digests),2)
 def test_unknown_or_other_scope_preference_is_not_accepted(self):
  for value in ('synthetic-unrelated-mapping',self.h.f.ids[0]):
   with self.assertRaises(PlatformError) as error:self.preview(value)
   self.assertEqual(error.exception.code,'NOT_FOUND')
  with self.assertRaises(PlatformError):self.api.preview(self.session,self.h.f.f.private,mapping_id=self.h.mapping,expected_revision=1,preferred_mapping_id=self.maps[0])
 def test_source_and_target_sync_remain_blocked_after_hypothetical_choice(self):
  self.preview(self.maps[0]);api=TriliumSyncIdentity(self.store)
  for mapping in self.maps:
   status=api.get(self.session,self.scope,mapping_id=mapping);self.assertFalse(status['resume_eligible'])
  with self.assertRaises(PlatformError):
   self.h.sync.prepare(self.session,self.scope,mapping_id=self.h.mapping,expected_revision=1,note_document=self.h.document,manual_html='',remote_revision='synthetic',operation_id='blocked-after-simulation')
 def test_full_baseline_budget_rejects_without_partial_options(self):
  with patch('seraph_platform.trilium_note_selection.MAX_BYTES',1),self.assertRaises(PlatformError) as error:self.preview()
  self.assertEqual(error.exception.code,'TRILIUM_IDENTITY_REVIEW_LIMIT')
 def test_hypothetical_choice_digest_cannot_stage_a_review_or_observe_remote(self):
  from seraph_platform.trilium_identity_intents import TriliumIdentityIntents
  plan=self.preview(self.maps[0]);before=self.snapshot();api=TriliumIdentityIntents(self.store,read_enabled=True,resolver=lambda _:self.fail('Must not resolve credentials'))
  with patch('seraph_platform.trilium_identity_intents.TriliumConnector',side_effect=AssertionError('Must not observe a remote note')) as connector:
   with self.assertRaises(PlatformError) as error:api.stage(self.session,self.scope,mapping_id=self.h.mapping,expected_revision=1,plan_digest=plan['plan_digest'],configuration_revision=1,decision_source_id=self.h.f.proof['source_id'],decision_source_revision=1,reason='Synthetic hypothetical choice only',operation_id='must-not-stage-choice')
   self.assertEqual(error.exception.code,'REVISION_CONFLICT');self.assertEqual(connector.call_count,0)
  self.assertEqual(self.snapshot(),before)
 def test_new_snapshot_changes_plan_when_peer_baseline_changes(self):
  before=self.preview();peer=next(c for c in before['note_selection']['candidates'] if c['mapping_id']!=self.h.mapping)
  # Simulate an independently committed newer peer mapping/baseline version.
  db=self.store.db;row=dict(db.execute('SELECT * FROM trilium_sync_baselines WHERE mapping_id=? AND revision=1',(peer['mapping_id'],)).fetchone());row['revision']=2;row['remote_revision']='synthetic-later-peer-blob'
  with self.store.transaction():
   db.execute('INSERT INTO trilium_sync_baselines VALUES (?,?,?,?,?,?,?,?,?)',tuple(row.values()))
   db.execute('UPDATE trilium_sync_maps SET revision=2 WHERE id=?',(peer['mapping_id'],))
  after=self.preview();self.assertNotEqual(before['plan_digest'],after['plan_digest']);self.assertNotEqual(before['note_selection']['inventory_digest'],after['note_selection']['inventory_digest'])
 def test_peer_baseline_identity_mismatch_cannot_be_offered_as_a_candidate(self):
  peer=next(mapping for mapping in self.maps if mapping!=self.h.mapping);db=self.store.db
  row=dict(db.execute('SELECT * FROM trilium_sync_baselines WHERE mapping_id=? AND revision=1',(peer,)).fetchone());document=json.loads(row['document_json']);document['entity_id']='synthetic-unrelated-entity';row.update(revision=2,document_json=json.dumps(document))
  with self.store.transaction():
   db.execute('INSERT INTO trilium_sync_baselines VALUES (?,?,?,?,?,?,?,?,?)',tuple(row.values()));db.execute('UPDATE trilium_sync_maps SET revision=2 WHERE id=?',(peer,))
  with self.assertRaises(PlatformError) as error:self.preview()
  self.assertEqual(error.exception.code,'MAPPING_INTEGRITY')
 def test_existing_http_tool_exposes_optional_preference_without_write_authority(self):
  from seraph_platform.service import Credential,ToolService,local_server
  from seraph_platform.client import PlatformClient
  token='synthetic-existing-note-preview-token'
  credential=Credential(hashlib.sha256(token.encode()).hexdigest(),self.session.principal_id,frozenset({self.scope}),self.store.clock()+900,permissions=frozenset({'read','admin'}))
  server=local_server(ToolService(self.store,[credential]));thread=threading.Thread(target=server.serve_forever,kwargs={'poll_interval':.01},daemon=True);thread.start()
  try:
   client=PlatformClient('http://127.0.0.1:'+str(server.server_port),self.scope,'secret://synthetic-note-preview',lambda _:token)
   tool=next(t for t in client.tools()['tools'] if t['name']=='trilium_identity_review_preview')
   self.assertNotIn('preferred_mapping_id',tool['inputSchema']['required']);self.assertIn('string',tool['inputSchema']['properties']['preferred_mapping_id']['type'])
   before=self.snapshot();result=client.call('trilium_identity_review_preview',dict(mapping_id=self.h.mapping,expected_revision=1,preferred_mapping_id=self.maps[0]))
   self.assertEqual(result['note_selection']['preferred_mapping_id'],self.maps[0]);self.assertFalse(result['execution_available']);self.assertEqual(self.snapshot(),before)
  finally:server.shutdown();thread.join();server.server_close()
