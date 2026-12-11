"""Native choice history survives unrelated identity correction without approval."""
import unittest
from unittest.mock import patch
from seraph_platform import PlatformError
from seraph_platform.note_selection_retention import note_selection_contract
from seraph_platform.entity_merge_preview import EntityMergePreview
from seraph_platform.entity_merge_core import CoreEntityMerge
from seraph_platform.trust import EvidenceTrust
import test_trilium_note_selection_storage as fixtures


class ChoiceRetentionTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.StoredSelectionTests();self.h.setUp();self.addCleanup(self.h.doCleanups)
  self.store=self.h.store;self.session=self.h.session;self.scope=self.h.scope;self.engine=CoreEntityMerge(self.store)
 def contract(self):
  with self.store.transaction(read_only=True):return note_selection_contract(self.store,self.scope)
 def history(self):return [tuple(row) for row in self.store.db.execute('SELECT * FROM trilium_note_selection_revisions ORDER BY canonical_entity_id,instance_id,revision')]
 def prepare(self):
  self.ids=[];trust=EvidenceTrust(self.store)
  for key in ('source','target'):
   entity=self.store.create_entity(self.session,self.scope,namespace='choice-retention',external_key=key,type_key='host',name='Synthetic '+key,operation_id='choice-retention-'+key)['entity_id'];self.ids.append(entity)
   trust.identity_attest(self.session,self.scope,entity,entity_revision=1,expected_attestation_revision=0,status='verified',namespace='choice-retention',external_key=key,reason='Synthetic unrelated identity evidence',operation_id='choice-retention-identity-'+key)
  from seraph_platform.promotion import Promotion
  worker=Promotion(self.store)
  for _ in range(50):
   if worker.run_one(self.session,self.scope)['state']=='idle':break
  else:self.fail('Synthetic identity tasks did not drain')
  return self.preview()
 def preview(self):return EntityMergePreview(self.store).preview(self.session,self.scope,source_entity_id=self.ids[0],target_entity_id=self.ids[1],expected_source_revision=1,expected_target_revision=1)
 def apply(self,plan):
  return self.engine._apply_local(self.session,self.scope,source_id=self.ids[0],target_id=self.ids[1],expected_source_revision=1,expected_target_revision=1,plan_digest=plan['plan_digest'],decision_source_id=self.h.h.h.f.proof['source_id'],decision_source_revision=1,decision='same_real_entity',reason='Synthetic unrelated identity correction',operation_id='merge-with-choice-history')
 def undo(self,original='merge-with-choice-history'):
  return self.engine._compensate_local(self.session,self.scope,original_operation_id=original,reason='Synthetic compensation',operation_id='undo-with-choice-history')
 def test_active_choice_history_is_retained_through_native_merge_and_undo(self):
  self.h.record();plan=self.prepare();before=self.history();contract=self.contract()
  self.assertTrue(contract['supported'],contract);self.assertFalse(contract['routing_approval_transferred'])
  self.assertTrue(plan['scope_reference_contract']['supported']);receipt=self.apply(plan)
  self.assertEqual(receipt['import_reference_guard']['schema'],'seraph.import-reference-guard/11')
  self.undo();self.assertEqual(self.history(),before);self.assertEqual(self.contract(),contract)
  from seraph_platform.trilium_note_selection_roles import current_selection
  with self.store.transaction(read_only=True):routing=current_selection(self.store,self.session,self.scope,self.h.root,self.h.instance)
  self.assertTrue(routing['selection_current']);self.assertTrue(routing['role_application_available']);self.assertFalse(routing['authorization_granted'])
 def test_select_cancel_and_later_choice_remain_original_generations(self):
  self.h.record();self.h.cancel();self.h.record(version=2,operation='third-choice')
  before=self.history();self.apply(self.prepare());self.undo();self.assertEqual(self.history(),before)
  self.assertEqual([row[4] for row in before],['select','cancel','select'])
 def test_later_choice_change_blocks_older_compensation(self):
  self.h.record();self.apply(self.prepare());self.h.cancel();before=self.history()
  with self.assertRaises(PlatformError) as error:self.undo()
  self.assertEqual(error.exception.code,'REVISION_CONFLICT');self.assertEqual(self.history(),before)
 def test_unproven_raw_row_is_not_retained_as_native_choice_authority(self):
  self.h.record();row=list(self.store.db.execute('SELECT * FROM trilium_note_selection_revisions').fetchone());row[3]=2;row[-2]='unproven-choice'
  with self.store.transaction():self.store.db.execute('INSERT INTO trilium_note_selection_revisions VALUES (?,?,?,?,?,?,?,?,?,?,?,?)',row)
  contract=self.contract();self.assertFalse(contract['supported']);self.assertFalse(contract['complete'])
  plan=self.prepare();self.assertIn('NOTE_SELECTION_RETENTION_REQUIRED',plan['blockers']);before=self.history()
  with self.assertRaises(PlatformError) as error:self.apply(plan)
  self.assertEqual(error.exception.code,'MERGE_SCOPE_UNSUPPORTED');self.assertEqual(self.history(),before)
 def test_complete_budget_never_returns_partial_history_fingerprint(self):
  self.h.record()
  for name in ('MAX_ROWS','MAX_BYTES'):
   with patch('seraph_platform.note_selection_retention.'+name,0):contract=self.contract()
   self.assertFalse(contract['supported']);self.assertIsNone(contract['history_fingerprint']);self.assertIsNone(contract['validated_revisions'])
 def test_non_object_plan_is_unproven_history_instead_of_an_empty_inventory(self):
  self.h.record();row=list(self.store.db.execute('SELECT * FROM trilium_note_selection_revisions').fetchone());row[3]=2;row[8]='[]';row[-2]='malformed-choice'
  with self.store.transaction():self.store.db.execute('INSERT INTO trilium_note_selection_revisions VALUES (?,?,?,?,?,?,?,?,?,?,?,?)',row)
  value=self.contract();self.assertFalse(value['supported']);self.assertIsNone(value['history_fingerprint']);self.assertIn('MAPPING_INTEGRITY',value['reason_codes'])
 def test_late_merge_failure_preserves_choice_history_and_does_not_leave_redirect(self):
  from seraph_platform.entity_redirects import EntityRedirects
  self.h.record();plan=self.prepare();before=self.history();redirects=[tuple(row) for row in self.store.db.execute('SELECT * FROM entity_redirect_revisions')]
  with patch.object(EntityRedirects,'_append_in_transaction',side_effect=RuntimeError('Synthetic late merge failure')),self.assertRaises(RuntimeError):self.apply(plan)
  self.assertEqual(self.history(),before);self.assertEqual([tuple(row) for row in self.store.db.execute('SELECT * FROM entity_redirect_revisions')],redirects)
  self.assertIsNone(self.store.db.execute("SELECT 1 FROM operations WHERE operation_id='merge-with-choice-history'").fetchone())
 def test_legacy_guard10_receipt_does_not_silently_gain_choice_retention(self):
  self.h.record();receipt=self.apply(self.prepare());receipt['import_reference_guard']['schema']='seraph.import-reference-guard/10';receipt['import_reference_guard'].pop('note_selection_contract')
  with self.store.transaction():self.store._command(self.session,self.scope,'admin','synthetic-guard10-receipt','entity.core_reference_migration',receipt['request'],lambda:receipt)
  before=self.history()
  with self.assertRaises(PlatformError) as error:self.undo('synthetic-guard10-receipt')
  self.assertEqual(error.exception.code,'COMPENSATION_UNSUPPORTED');self.assertEqual(self.history(),before)
 def test_history_retention_does_not_remove_competing_note_merge_blocker(self):
  self.h.record();plan=self.prepare()
  # Source the already merged two-note component instead of the unrelated pair.
  plan=EntityMergePreview(self.store).preview(self.session,self.scope,source_entity_id=self.h.root,target_entity_id=self.ids[1],expected_source_revision=1,expected_target_revision=1)
  self.assertTrue(plan['scope_reference_contract']['note_selection_contract']['supported'])
  self.assertIn('TRILIUM_MAPPING_CONFLICT',plan['blockers']);self.assertFalse(plan['execution_available'])
