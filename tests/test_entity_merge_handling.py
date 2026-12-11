import unittest
from seraph_platform.entity_merge_handling import merge_handling
from seraph_platform.core import PlatformError

class MergeHandlingTests(unittest.TestCase):
 def classify(self,*tables):
  return merge_handling({'schema':'seraph.entity-reference-census/1','tables':[{'table':t,'rows':1} for t in tables]})
 def test_exact_names_do_not_authorize_new_tables(self):
  result=self.classify('entity_keys','entity_keys_new','trilium_future')
  self.assertEqual(result['unclassified_tables'],['entity_keys_new','trilium_future'])
  self.assertFalse(result['classification_complete']);self.assertFalse(result['execution_available'])
  self.assertTrue(all(not r['executor_available'] for r in result['tables']))
 def test_identity_proof_and_acceptance_do_not_transfer(self):
  result=self.classify('identity_attestations','acceptances','entity_keys','assertion_vectors')
  requirements={r['table']:r['requirements'] for r in result['tables']}
  self.assertIn('do_not_transfer_verified_status',requirements['identity_attestations'])
  self.assertIn('no_implicit_acceptance_transfer',requirements['acceptances'])
  self.assertIn('resolve_canonical_id',requirements['entity_keys'])
  self.assertIn('never_relabel_old_vector',requirements['assertion_vectors'])
 def test_mapping_contract_preserves_notes_and_fences_writes(self):
  result=self.classify('trilium_sync_maps','trilium_push_attempts')
  self.assertTrue(result['classification_complete'])
  for row in result['tables']:
   self.assertIn('retain_note_identity_and_history',row['requirements'])
   self.assertIn('fence_existing_remote_write',row['requirements'])
 def test_known_classification_never_enables_execution(self):
  result=self.classify('entities','entity_revisions','assertion_revisions')
  self.assertTrue(result['classification_complete']);self.assertFalse(result['execution_available'])
  self.assertIn('compensating_undo',result['tables'][0]['requirements'])
 def test_invalid_census_rejected(self):
  for data in ({},{'schema':'other'},{'schema':'seraph.entity-reference-census/1','tables':[{'table':'entities','rows':True}]}):
   with self.assertRaises(PlatformError):merge_handling(data)
  with self.assertRaises(PlatformError):self.classify('entities','entities')

 def test_import_retention_contract_does_not_rebind_original_targets(self):
  result=self.classify('import_batches','import_items','trilium_notes','legacy_refs','legacy_fact_entity_links','trilium_bindings')
  self.assertTrue(result['classification_complete'])
  for row in result['tables']:
   self.assertEqual(row['handling'],'retain_import_provenance');self.assertIn('retain_original_target',row['requirements']);self.assertFalse(row['executor_available'])

 def test_import_review_contract_keeps_quarantine_and_decision_history(self):
  result=self.classify('migration_decision_events','migration_decision_heads','migration_review_holds','migration_review_resolutions')
  self.assertTrue(result['classification_complete'])
  for row in result['tables']:
   self.assertIn('preserve_quarantine',row['requirements']);self.assertIn('revalidate_review_heads',row['requirements']);self.assertFalse(row['executor_available'])

 def test_legacy_fact_contract_retains_withdrawals_and_revision_feedback(self):
  result=self.classify('legacy_fact_edits','legacy_tool_fact_parts','legacy_fact_withdrawals','knowledge_feedback')
  requirements={row['table']:row['requirements'] for row in result['tables']}
  self.assertIn('preserve_withdrawal_and_supersession',requirements['legacy_fact_edits'])
  self.assertIn('do_not_reactivate_old_sources',requirements['legacy_fact_withdrawals'])
  self.assertIn('retain_original_assertion_revision',requirements['knowledge_feedback'])
  self.assertIn('no_implicit_confidence_transfer',requirements['knowledge_feedback'])

 def test_legacy_http_contract_preserves_note_transport_not_entity_binding(self):
  result=self.classify('legacy_http_revisions','legacy_http_heads')
  for row in result['tables']:
   self.assertIn('no_implicit_entity_binding',row['requirements']);self.assertIn('preserve_source_revision_and_parent',row['requirements']);self.assertFalse(row['executor_available'])

 def test_sync_connection_and_source_retention_cannot_change_authority(self):
  result=self.classify('trilium_connection_heads','trilium_connection_revisions','trilium_sync_sources')
  requirements={row['table']:row['requirements'] for row in result['tables']}
  self.assertIn('do_not_change_credentials_or_permissions',requirements['trilium_connection_heads'])
  self.assertIn('preserve_remote_origin',requirements['trilium_sync_sources'])
  self.assertIn('do_not_transfer_verified_status',requirements['trilium_sync_sources'])
