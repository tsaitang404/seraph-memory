"""Routing basis changes never revive an older choice or grant sync authority."""
import unittest
from contextlib import closing
from unittest.mock import patch
from seraph_platform import PlatformStore,PlatformError
from seraph_platform.trilium_note_selection_roles import current_selection
from seraph_platform.trilium_sync_identity import TriliumSyncIdentity
from seraph_platform.trilium_connections import TriliumConnections
import test_trilium_note_selection_storage as fixtures


class CurrentChoiceTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.StoredSelectionTests();self.h.setUp();self.addCleanup(self.h.doCleanups)
  self.store=self.h.store;self.session=self.h.session;self.scope=self.h.scope;self.root=self.h.root;self.instance=self.h.instance
 def current(self,store=None):
  store=store or self.store
  with store.transaction(read_only=True):return current_selection(store,self.session,self.scope,self.root,self.instance)
 def test_fresh_routing_basis_is_current_but_does_not_resume_either_note(self):
  receipt=self.h.record();self.assertEqual(receipt['schema'],'seraph.trilium-note-selection-receipt/2');self.assertIn('basis_digest',receipt)
  before=self.store.db.total_changes;value=self.current();self.assertTrue(value['selection_current'],value)
  self.assertTrue(value['role_application_available']);self.assertFalse(value['current_sync_eligibility_checked']);self.assertFalse(value['authorization_granted'])
  self.assertEqual(before,self.store.db.total_changes);self.assertEqual(value,self.current())
  for mapping in self.h.h.maps:
   status=TriliumSyncIdentity(self.store).get(self.session,self.scope,mapping_id=mapping)
   self.assertTrue(status['note_selection']['selection_current']);self.assertFalse(status['resume_eligible'])
  with closing(PlatformStore(self.store.path)) as store:self.assertEqual(self.current(store),value)
 def test_missing_and_cancelled_choices_do_not_fall_back_to_old_selection(self):
  self.assertFalse(self.current()['selection_current']);self.h.record();self.h.cancel();value=self.current()
  self.assertFalse(value['selection_current']);self.assertEqual(value['reason_codes'],['NOTE_SELECTION_CANCELLED']);self.assertIsNone(value['preferred_mapping_id'])
 def test_changed_connection_invalidates_choice_and_replacement_uses_current_basis(self):
  self.h.record();TriliumConnections(self.store).configure(self.session,self.scope,instance_id=self.instance,endpoint='http://127.0.0.1:9/custom/seraph-memory',credential_ref='secret://synthetic-role-check',expected_revision=0,reason='Synthetic existing instance configuration',operation_id='existing-instance-connection')
  value=self.current();self.assertFalse(value['selection_current']);self.assertIn('NOTE_SELECTION_INPUTS_CHANGED',value['reason_codes'])
  self.h.record(version=1,operation='renew-connection-choice');self.assertTrue(self.current()['selection_current'])
 def test_changed_component_identity_invalidates_the_saved_routing_decision(self):
  self.h.record();self.store.revise_entity(self.session,self.scope,self.root,name='Synthetic revised root',description='',expected_revision=1,reason='Synthetic identity revision',operation_id='change-choice-root')
  value=self.current();self.assertFalse(value['selection_current']);self.assertIn('NOTE_SELECTION_REVIEW_REQUIRED',value['reason_codes'])
 def test_reverification_of_same_source_version_requires_a_fresh_choice(self):
  self.h.record();from seraph_platform.trust import EvidenceTrust
  proof=self.h.h.h.f.proof['source_id']
  EvidenceTrust(self.store).source_attest(self.session,self.scope,proof,source_revision=1,expected_attestation_revision=1,status='verified',origin_family='manual-review',origin_ref='synthetic://import-merge',reason='Synthetic new evidence review',operation_id='reverify-choice-evidence')
  value=self.current();self.assertFalse(value['selection_current']);self.assertIn('NOTE_SELECTION_INPUTS_CHANGED',value['reason_codes'])
 def test_old_native_receipt_without_pinned_basis_is_history_only(self):
  # Build a synthetic historical-shaped receipt with the original protocol;
  # do not rewrite an existing native choice or weaken the new writer.
  preferred=self.h.h.maps[0];plan=self.h.h.preview(preferred)
  request=dict(mapping_id=plan['mapping']['id'],expected_revision=1,preferred_mapping_id=preferred,preview_digest=plan['plan_digest'],expected_selection_revision=0,
   decision_source_id=self.h.h.h.f.proof['source_id'],decision_source_revision=1,reason='Synthetic original protocol choice',confirm_selection=True)
  with self.store.transaction():receipt=self.store._command(self.session,self.scope,'admin','historical-choice','trilium.note_selection_select',request,
   lambda:self.h.api._append(self.session,self.scope,self.root,self.instance,'select',preferred,request,plan,'historical-choice'))
  self.assertEqual(receipt['schema'],'seraph.trilium-note-selection-receipt/1');value=self.current()
  self.assertFalse(value['selection_current']);self.assertEqual(value['reason_codes'],['SELECTION_BASIS_REVIEW_REQUIRED'])
  self.assertEqual(self.h.state()['selection'],receipt)
 def test_new_writer_rejects_missing_basis_and_rolls_back_all_state(self):
  with patch('seraph_platform.trilium_note_selection_roles.capture_basis',return_value=None),self.assertRaises(PlatformError) as error:self.h.record()
  self.assertEqual(error.exception.code,'MAPPING_INTEGRITY');self.assertEqual(self.h.state()['revision'],0)
 def test_reverification_of_parent_evidence_invalidates_without_changing_own_head(self):
  from seraph_platform.trust import EvidenceTrust
  trust=EvidenceTrust(self.store);proof=self.h.h.h.f.proof['source_id']
  parent=self.store.record_source(self.session,self.scope,system='manual.identity',external_id='choice-parent',content='Synthetic independent routing evidence.',operation_id='parent-source')
  kwargs=dict(source_revision=1,status='verified',origin_family='manual-review',origin_ref='synthetic://choice-parent',reason='Synthetic parent review')
  trust.source_attest(self.session,self.scope,parent['source_id'],expected_attestation_revision=0,operation_id='parent-reviewed',**kwargs)
  trust.source_attest(self.session,self.scope,proof,source_revision=1,expected_attestation_revision=1,status='verified',origin_family='manual-review',origin_ref='synthetic://import-merge',parents=[dict(source_id=parent['source_id'],source_revision=1)],reason='Synthetic explicit provenance',operation_id='choice-parent-linked')
  self.h.record();before=trust.source_get(self.session,self.scope,proof);self.assertTrue(self.current()['selection_current'])
  trust.source_attest(self.session,self.scope,parent['source_id'],expected_attestation_revision=1,operation_id='parent-rechecked',**kwargs)
  after=trust.source_get(self.session,self.scope,proof);self.assertEqual(before['attestation_revision'],after['attestation_revision']);self.assertEqual(before['lineage'],after['lineage'])
  value=self.current();self.assertFalse(value['selection_current']);self.assertIn('NOTE_SELECTION_INPUTS_CHANGED',value['reason_codes'])
 def test_unknown_delivery_blocks_a_current_choice_without_rewriting_its_history(self):
  self.h.record();before=self.h.state()
  with patch('seraph_platform.sync_identity_interlock.inspect_sync_interlock',return_value={'blocked':True}):value=self.current()
  self.assertFalse(value['selection_current']);self.assertIn('SYNCHRONIZATION_IN_FLIGHT',value['reason_codes']);self.assertEqual(self.h.state(),before)
 def test_current_check_cannot_run_in_an_unbounded_writer_snapshot(self):
  self.h.record()
  with self.store.transaction(),self.assertRaises(PlatformError):current_selection(self.store,self.session,self.scope,self.root,self.instance)
 def test_another_candidates_baseline_change_invalidates_current_choice(self):
  self.h.record();preferred=self.current()['preferred_mapping_id'];peer=next(key for key in self.h.h.maps if key!=preferred);db=self.store.db
  row=dict(db.execute('SELECT * FROM trilium_sync_baselines WHERE mapping_id=? AND revision=1',(peer,)).fetchone());row.update(revision=2,remote_revision='synthetic-later-peer-blob')
  with self.store.transaction():
   db.execute('INSERT INTO trilium_sync_baselines VALUES (?,?,?,?,?,?,?,?,?)',tuple(row.values()));db.execute('UPDATE trilium_sync_maps SET revision=2 WHERE id=?',(peer,))
  value=self.current();self.assertFalse(value['selection_current']);self.assertIn('NOTE_SELECTION_INPUTS_CHANGED',value['reason_codes'])
 def test_read_ceiling_http_status_returns_routing_proof_without_write_authority(self):
  import hashlib,json,threading
  from seraph_platform.service import ToolService,Credential,local_server
  from seraph_platform.client import PlatformClient,ClientError
  self.h.record();token='synthetic-current-role-read-token'
  credential=Credential(hashlib.sha256(token.encode()).hexdigest(),self.session.principal_id,frozenset({self.scope}),self.store.clock()+900,permissions=frozenset({'read'}))
  server=local_server(ToolService(self.store,[credential]));thread=threading.Thread(target=server.serve_forever,kwargs={'poll_interval':.01},daemon=True);thread.start()
  try:
   client=PlatformClient('http://127.0.0.1:'+str(server.server_port),self.scope,'secret://synthetic-current-role-read',lambda _:token);before=self.store.db.total_changes
   result=client.call('trilium_sync_identity_status',dict(mapping_id=self.h.h.maps[0]))
   self.assertTrue(result['note_selection']['selection_current']);self.assertFalse(result['resume_eligible']);self.assertFalse(result['note_selection']['authorization_granted'])
   self.assertNotIn('_choice_basis',json.dumps(result));self.assertEqual(self.store.db.total_changes,before)
   with self.assertRaises(ClientError):client.call('trilium_note_selection_select',{})
  finally:server.shutdown();thread.join();server.server_close()
