"""Native claim checks remain passive and never admit identity mutations."""
import unittest
from unittest.mock import patch
from seraph_platform import PlatformError
from seraph_platform.extraction_claim_retention import claim_provenance_contract
import test_extraction as fixtures


class ClaimRetentionTests(unittest.TestCase):
 def setUp(self):
  self.f=fixtures.ExtractionTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
 def inspect(self,scope=None):
  with self.f.store.transaction(read_only=True):return claim_provenance_contract(self.f.store,scope or self.f.scope)
 def ingest(self):
  self.f.enqueue();self.assertEqual(self.f.process()['state'],'succeeded')
 def test_native_claim_is_read_only_without_identity_admission(self):
  self.ingest();before=self.f.store.db.total_changes;result=self.inspect()
  self.assertTrue(result['complete']);self.assertEqual(result['validated_claims'],1)
  self.assertFalse(result['identity_mutation_admitted']);self.assertFalse(result['source_eligibility_checked'])
  self.assertEqual(before,self.f.store.db.total_changes);self.assertEqual(result,self.inspect())
 def test_empty_scope_does_not_include_other_scopes_claims(self):
  self.ingest();result=self.inspect('synthetic-unrelated-scope')
  self.assertTrue(result['complete']);self.assertEqual(result['validated_claims'],0)
 def test_snapshot_required(self):
  with self.assertRaises(PlatformError):claim_provenance_contract(self.f.store,self.f.scope)
 def test_later_source_revision_does_not_rewrite_original_span(self):
  self.ingest();before=self.inspect();f=self.f
  f.store.record_source(f.admin,f.scope,system='L1',external_id='file',content='Synthetic later source content.',expected_revision=1,operation_id='later-source')
  self.assertEqual(self.inspect(),before)
 def test_retained_report_mismatch_is_not_accepted_as_a_new_claim(self):
  self.ingest()
  with self.f.store.transaction():self.f.store.db.execute("UPDATE jobs SET result_json=? WHERE kind='knowledge.extract'",('{"ingested":[]}',))
  result=self.inspect();self.assertFalse(result['complete'])
  self.assertIsNone(result['claims_fingerprint']);self.assertEqual(result['reason_codes'],['EXTRACTION_CLAIM_UNPROVEN'])
 def test_complete_limits_never_report_partial_counts(self):
  self.ingest()
  for name,value in [('MAX_CLAIMS',0),('MAX_BYTES',1)]:
   with patch('seraph_platform.extraction_claim_retention.'+name,value):result=self.inspect()
   self.assertFalse(result['complete']);self.assertIsNone(result['validated_claims'])
   self.assertIn('EXTRACTION_RETENTION_LIMIT',result['reason_codes'])
 def test_missing_producer_schema_cannot_pass_by_operation_name(self):
  self.ingest();db=self.f.store.db
  # Simulate a historical pre-binding store without editing native history rows.
  with self.f.store.transaction():
   for name in ('evidence_producers_no_delete','evidence_producers_no_update','evidence_producers_valid_context'):
    db.execute('DROP TRIGGER '+name)
   db.execute('DROP TABLE evidence_producer_bindings')
  result=self.inspect();self.assertFalse(result['complete'])
  self.assertEqual(result['reason_codes'],['EXTRACTION_SCHEMA_UNREVIEWED'])
  from pathlib import Path
  import seraph_platform
  # Restoring the original schema does not invent bindings for old executions.
  db.executescript(Path(seraph_platform.__file__).with_name('migration_v58.sql').read_text())
  result=self.inspect();self.assertFalse(result['complete'])
  self.assertEqual(result['reason_codes'],['EXTRACTION_PRODUCER_UNPROVEN'])
