"""Complete report inventory, including proposals that never entered L2."""
import json
import unittest
from unittest.mock import patch
from seraph_platform.extraction_identity_retention import extraction_reference_contract
import test_extraction as fixtures


class ExtractionRetentionTests(unittest.TestCase):
 def setUp(self):
  self.f=fixtures.ExtractionTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
 def inspect(self):
  with self.f.store.transaction(read_only=True):return extraction_reference_contract(self.f.store,self.f.scope)
 def process(self,mode='valid'):
  self.f.transport.mode=mode;job=self.f.enqueue();self.assertEqual(self.f.process()['state'],'succeeded');return job
 def rewrite_report(self,transform):
  db=self.f.store.db;row=db.execute("SELECT id,result_json FROM jobs WHERE kind='knowledge.extract'").fetchone();result=json.loads(row['result_json']);transform(result)
  with self.f.store.transaction():db.execute('UPDATE jobs SET result_json=? WHERE id=?',(json.dumps(result),row['id']))
 def test_auto_ingested_history_preserves_native_claims_without_writes(self):
  self.process();before=self.f.store.db.total_changes;result=self.inspect()
  self.assertTrue(result['supported'],result);self.assertEqual(result['validated_jobs'],1)
  self.assertEqual(result,self.inspect());self.assertEqual(before,self.f.store.db.total_changes)
  self.assertFalse(result['identity_approval_transferred']);self.assertFalse(result['model_called'])
 def test_unresolved_entity_proposal_is_passive_history_not_a_new_entity(self):
  self.process('unknown-entity');result=self.inspect()
  self.assertTrue(result['supported'],result);self.assertEqual(result['claim_provenance_contract']['validated_claims'],0)
  self.assertEqual(self.f.store.db.execute('SELECT count(*) FROM entities').fetchone()[0],0)
 def test_pending_jobs_are_not_admitted(self):
  self.f.enqueue();result=self.inspect();self.assertFalse(result['supported'])
  self.assertIn('RECOVERABLE_TASKS_REQUIRE_REVIEW',result['reason_codes'])
 def test_job_budget_cannot_return_partial_fingerprint(self):
  self.process()
  with patch('seraph_platform.extraction_identity_retention.MAX_JOBS',0):result=self.inspect()
  self.assertFalse(result['supported']);self.assertFalse(result['complete']);self.assertIsNone(result['history_fingerprint'])
 def test_pending_span_corruption_is_not_hidden_by_empty_claim_table(self):
  self.process('unknown-entity');self.rewrite_report(lambda result:result['review'][0]['proposal']['evidence'].update(quote='Synthetic false quote'))
  result=self.inspect();self.assertFalse(result['supported']);self.assertIn('EXTRACTION_REPORT_UNPROVEN',result['reason_codes'])
 def test_duplicate_proposal_ordinals_cannot_pass(self):
  self.process('unknown-entity');self.rewrite_report(lambda result:result['review'].append(result['review'][0]))
  result=self.inspect();self.assertFalse(result['supported']);self.assertIn('EXTRACTION_REPORT_UNPROVEN',result['reason_codes'])
 def test_candidate_hint_changes_are_retained_in_fingerprint_not_approved(self):
  self.process('unknown-entity');before=self.inspect()
  self.rewrite_report(lambda result:result['review'][0].update(candidate_ids=['historical-unresolved-candidate']))
  after=self.inspect();self.assertTrue(after['supported'],after)
  self.assertNotEqual(before['history_fingerprint'],after['history_fingerprint']);self.assertFalse(after['identity_approval_transferred'])
 def test_altered_original_entity_context_does_not_match_native_request(self):
  self.process('unknown-entity');db=self.f.store.db;row=db.execute("SELECT id,payload_json FROM jobs WHERE kind='knowledge.extract'").fetchone();payload=json.loads(row['payload_json']);payload['entity_ids']=['synthetic-new-owner']
  with self.f.store.transaction():db.execute('UPDATE jobs SET payload_json=? WHERE id=?',(json.dumps(payload),row['id']))
  result=self.inspect();self.assertFalse(result['supported']);self.assertIn('EXTRACTION_REPORT_UNPROVEN',result['reason_codes'])
 def test_many_native_reports_within_retention_budget_use_compact_fingerprints(self):
  f=self.f
  for i in range(3):
   content=('Synthetic ordinary memory entry. '*155)+str(i)
   source=f.store.record_source(f.admin,f.scope,system='L1',external_id='many-reports-'+str(i),content=content,operation_id='many-source-'+str(i))
   job=f.enqueue(source)
   proposal=dict(body=dict(text=content,subject_id='synthetic-unknown-subject',predicate='uses',object_entity_id='synthetic-unknown-target'),evidence=dict(start=0,end=len(content),quote=content))
   output=json.dumps(dict(schema='seraph.extraction/1',facts=[proposal]*50))
   with patch.object(f.transport,'language',return_value=output):self.assertEqual(f.process()['state'],'succeeded')
   plan=f.extraction.review_preview(f.admin,f.scope,job_id=job['id'],ordinal=0,action='dismiss')
   f.extraction.review_resolve(f.admin,f.scope,job_id=job['id'],ordinal=0,action='dismiss',preview_digest=plan['preview_digest'],reason='Synthetic explicit dismissal',operation_id='many-dismiss-'+str(i))
  size=f.store.db.execute("SELECT sum(length(CAST(result_json AS BLOB))) FROM jobs WHERE kind='knowledge.extract'").fetchone()[0]
  self.assertGreater(size,1_000_000)
  result=self.inspect();self.assertTrue(result['supported'],result);self.assertEqual(result['validated_jobs'],3)
  self.assertEqual(result['review_history_contract']['validated_decisions'],3)
