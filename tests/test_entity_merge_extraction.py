"""Private native merge/undo retains completed extraction and pending reports."""
import json
import unittest
from unittest.mock import patch
from seraph_platform import PlatformError
from seraph_platform.extraction import Extraction
from seraph_platform.models import ModelConfiguration
from seraph_platform.entity_redirects import EntityRedirects
from seraph_platform.entity_merge_imports import import_reference_guard
from seraph_platform.extraction_identity_retention import EXTRACTION_HISTORY_TABLES
from test_extraction import FixtureLanguage
from test_model_transport import configuration
import test_entity_merge_core as fixtures


class MergeExtractionTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.CoreMergeTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f
  f=self.f;ModelConfiguration(f.store).configure(f.admin,f.scope,values=configuration(),expected_revision=0,reason='Synthetic extraction configuration',operation_id='extraction-model')
  self.transport=FixtureLanguage();self.extraction=Extraction(f.store,transport=self.transport)
 def extract(self,mode='valid',content='Synthetic preserved extraction evidence.',body=None):
  f=self.f;self.transport.mode=mode
  source=f.store.record_source(f.admin,f.scope,system='L1',external_id='extraction-history',content=content,operation_id='extraction-source')
  job=self.extraction.enqueue(f.admin,f.scope,source_id=source['source_id'],source_revision=1,model_revision=1,entity_ids=self.h.ids if body is not None else [])
  if body is None:done=self.extraction.run_one(f.admin,f.scope)
  else:
   output=json.dumps(dict(schema='seraph.extraction/1',facts=[dict(body=body,evidence=dict(start=0,end=len(content),quote=content))]))
   with patch.object(self.transport,'language',return_value=output):done=self.extraction.run_one(f.admin,f.scope)
  self.assertEqual(done['state'],'succeeded',done);self.job=job;return done
 def history(self):
  db=self.f.store.db;tables=sorted(EXTRACTION_HISTORY_TABLES|{'evidence_producer_bindings','extraction_job_events'})
  result={t:[tuple(r) for r in db.execute('SELECT * FROM '+t+' ORDER BY 1,2,3')] for t in tables}
  result['jobs']=[tuple(r) for r in db.execute("SELECT * FROM jobs WHERE kind='knowledge.extract' ORDER BY id")]
  return result
 def drain(self):
  from seraph_platform.promotion import Promotion
  worker=Promotion(self.f.store)
  for _ in range(50):
   if worker.run_one(self.f.admin,self.f.scope)['state']=='idle':return
  self.fail('Synthetic fixture jobs did not drain')
 def prepare(self):
  self.drain();self.h.plan=self.h.preview()
  self.assertTrue(self.h.plan['scope_reference_contract']['supported'],self.h.plan['scope_reference_contract'])
  self.assertFalse(self.h.plan['execution_available'])
 def undo(self):return self.h.api._compensate_local(self.f.admin,self.f.scope,original_operation_id='core-merge',reason='Synthetic reviewed correction',operation_id='undo-extraction-merge')
 def dismiss(self,operation='dismiss-proposal'):
  f=self.f;plan=self.extraction.review_preview(f.admin,f.scope,job_id=self.job['id'],ordinal=0,action='dismiss')
  return self.extraction.review_resolve(f.admin,f.scope,job_id=self.job['id'],ordinal=0,action='dismiss',preview_digest=plan['preview_digest'],reason='Synthetic proposal review',operation_id=operation)
 def test_auto_extracted_contribution_is_inherited_and_original_job_never_replayed(self):
  f=self.f;key=self.h.claim['assertion_id'];body=f.store.get_assertion(f.admin,f.scope,key)['body'];self.extract(content=body['text'],body=body)
  self.prepare();before=self.history();result=self.h.apply();self.assertEqual(self.history(),before)
  self.assertEqual(result['import_reference_guard']['schema'],'seraph.import-reference-guard/11')
  self.assertTrue(result['import_reference_guard']['extraction_reference_contract']['supported'])
  self.assertEqual(f.store.get_assertion(f.admin,f.scope,key)['revision'],2)
  from seraph_platform.evidence_inheritance import EvidenceInheritance
  child=f.store.db.execute('SELECT contribution_id FROM evidence_identity_derivations WHERE scope_id=? ORDER BY contribution_id LIMIT 1',(f.scope,)).fetchone()[0]
  lineage=EvidenceInheritance(f.store).inspect(f.admin,f.scope,contribution_id=child);self.assertTrue(lineage['derived'])
  self.undo();self.assertEqual(self.history(),before);self.assertEqual(f.store.get_assertion(f.admin,f.scope,key)['revision'],3)
  self.assertEqual(f.store.db.execute("SELECT count(*) FROM jobs WHERE kind='knowledge.extract'").fetchone()[0],1)
 def test_transition_history_schema_extension_requires_review(self):
  self.extract();self.drain();db=self.f.store.db
  db.execute('ALTER TABLE extraction_job_events ADD COLUMN unreviewed_entity_id TEXT')
  before=self.history()
  with self.f.store.transaction(read_only=True),self.assertRaises(PlatformError) as error:
   import_reference_guard(self.f.store,self.f.scope)
  self.assertEqual(error.exception.code,'MERGE_SCOPE_UNSUPPORTED');self.assertEqual(self.history(),before)
 def test_later_transition_history_prevents_compensation_overwrite(self):
  self.extract();self.prepare();self.h.apply();db=self.f.store.db
  with self.f.store.transaction():
   db.execute("INSERT INTO extraction_job_events(scope_id,job_id,event,attempt,at) VALUES (?,?,'succeeded',1,?)",(self.f.scope,self.job['id'],self.f.store.clock()))
  before=self.history()
  with self.assertRaises(PlatformError) as error:self.undo()
  self.assertEqual(error.exception.code,'REVISION_CONFLICT');self.assertEqual(self.history(),before)
 def test_pending_unresolved_proposal_survives_merge_and_undo_without_entity_creation(self):
  self.extract('unknown-entity');self.prepare();before=self.history();count=self.f.store.db.execute('SELECT count(*) FROM entities').fetchone()[0]
  self.h.apply();self.undo();self.assertEqual(self.history(),before)
  self.assertEqual(self.f.store.db.execute('SELECT count(*) FROM entities').fetchone()[0],count)
  pending=self.extraction.list(self.f.admin,self.f.scope,pending_review=True)['items'];self.assertEqual(pending[0]['pending_review_count'],1)
 def test_pending_proposal_keeps_original_endpoint_inside_the_merged_component(self):
  content='Synthetic proposal with an unresolved target.'
  self.extract(content=content,body=dict(text=content,subject_id=self.h.ids[0],predicate='uses',object_entity_id='synthetic-unknown-target'))
  self.prepare();before=self.history();self.h.apply();self.undo();self.assertEqual(self.history(),before)
  report=self.extraction.get(self.f.admin,self.f.scope,self.job['id'])['result']
  self.assertEqual(report['review'][0]['proposal']['body']['subject_id'],self.h.ids[0])
 def test_dismissed_reopened_dismissed_generations_survive_merge_and_undo(self):
  self.extract('unknown-entity');self.dismiss();f=self.f
  plan=self.extraction.review_reopen_preview(f.admin,f.scope,job_id=self.job['id'],ordinal=0)
  self.extraction.review_reopen(f.admin,f.scope,job_id=self.job['id'],ordinal=0,preview_digest=plan['preview_digest'],reason='Synthetic renewed review',operation_id='reopen-proposal',confirm_reopen=True)
  self.dismiss('second-dismiss');self.prepare();before=self.history();self.h.apply();self.undo();self.assertEqual(self.history(),before)
  self.assertEqual(len(before['extraction_review_events']),2)
 def test_new_review_after_merge_blocks_undo_without_erasing_new_decision(self):
  self.extract('unknown-entity');self.prepare();self.h.apply();self.dismiss();before=self.history()
  with self.assertRaises(PlatformError) as error:self.undo()
  self.assertEqual(error.exception.code,'REVISION_CONFLICT');self.assertEqual(self.history(),before)
  self.assertEqual(EntityRedirects(self.f.store).resolve(self.f.admin,self.f.scope,entity_id=self.h.ids[0])['canonical_id'],self.h.ids[1])
 def test_late_failure_rolls_back_merge_and_keeps_extraction_history(self):
  self.extract('unknown-entity');self.dismiss();self.prepare();before=self.history();db=self.f.store.db
  with patch.object(EntityRedirects,'_append_in_transaction',side_effect=RuntimeError('Synthetic late failure')),self.assertRaises(RuntimeError):self.h.apply()
  self.assertEqual(self.history(),before);self.assertEqual(self.f.store.get_assertion(self.f.admin,self.f.scope,self.h.claim['assertion_id'])['revision'],1)
  self.assertIsNone(db.execute("SELECT 1 FROM operations WHERE operation_id='core-merge'").fetchone());self.assertFalse(db.execute('PRAGMA foreign_key_check').fetchall())
 def test_late_undo_failure_restores_redirect_and_keeps_every_review_generation(self):
  self.extract('unknown-entity');self.dismiss();self.prepare();self.h.apply();before=self.history();db=self.f.store.db
  before_redirect=[tuple(r) for r in db.execute('SELECT * FROM entity_redirect_revisions')]
  with patch('seraph_platform.identity_revision_batch.revise_candidate',side_effect=RuntimeError('Synthetic late undo failure')) as write:
   with self.assertRaises(RuntimeError):self.undo()
   self.assertEqual(write.call_count,1)
  self.assertEqual(self.history(),before);self.assertEqual([tuple(r) for r in db.execute('SELECT * FROM entity_redirect_revisions')],before_redirect)
  self.assertEqual(self.f.store.get_assertion(self.f.admin,self.f.scope,self.h.claim['assertion_id'])['revision'],2)
  self.assertIsNone(db.execute("SELECT 1 FROM operations WHERE operation_id='undo-extraction-merge'").fetchone())
 def test_linked_proposal_keeps_native_binding_during_merge_and_undo(self):
  f=self.f;old='Fictional service uses storage on the primary host.';quote='Fictional service uses storage on the primary hosts.'
  f.store.create_assertion(f.admin,f.scope,body=dict(text=old),source_id=self.h.evidence['source_id'],source_revision=1,operation_id='near-proposal')
  self.extract(content=quote)
  target=f.store.create_assertion(f.admin,f.scope,body=dict(text=quote),source_id=self.h.evidence['source_id'],source_revision=1,operation_id='review-target')
  plan=self.extraction.review_preview(f.admin,f.scope,job_id=self.job['id'],ordinal=0,action='link_existing',assertion_id=target['assertion_id'])
  self.extraction.review_resolve(f.admin,f.scope,job_id=self.job['id'],ordinal=0,action='link_existing',assertion_id=target['assertion_id'],preview_digest=plan['preview_digest'],reason='Synthetic explicit link',operation_id='link-proposal')
  self.prepare();before=self.history();self.h.apply();self.undo();self.assertEqual(self.history(),before)
  self.assertEqual(len(before['evidence_producer_bindings']),1)
 def test_budget_failure_keeps_preview_and_writer_closed(self):
  self.extract('unknown-entity');self.drain()
  with patch('seraph_platform.extraction_identity_retention.MAX_JOBS',0):
   plan=self.h.preview();gate=plan['scope_reference_contract'];self.assertFalse(gate['supported'])
   self.assertIn('EXTRACTION_HISTORY_RETENTION_REQUIRED',plan['blockers'])
   self.assertFalse(gate['extraction_reference_contract']['complete']);before=self.history()
   with self.assertRaises(PlatformError) as error:self.h.apply()
   self.assertEqual(error.exception.code,'MERGE_SCOPE_UNSUPPORTED');self.assertEqual(self.history(),before)
 def test_historical_claim_without_producer_binding_keeps_scope_closed(self):
  self.extract();self.drain();db=self.f.store.db
  # A synthetic old store retains its claims but has no backfilled producers.
  db.execute('DROP TABLE evidence_producer_bindings')
  from pathlib import Path
  import seraph_platform
  db.executescript(Path(seraph_platform.__file__).with_name('migration_v58.sql').read_text())
  plan=self.h.preview();self.assertIn('EXTRACTION_HISTORY_RETENTION_REQUIRED',plan['blockers'])
  contract=plan['scope_reference_contract']['extraction_reference_contract']
  self.assertFalse(contract['supported']);self.assertIn('EXTRACTION_PRODUCER_UNPROVEN',contract['reason_codes'])
  before=self.history()
  with self.assertRaises(PlatformError) as error:self.h.apply()
  self.assertEqual(error.exception.code,'MERGE_SCOPE_UNSUPPORTED');self.assertEqual(self.history(),before)
 def test_later_pending_candidate_change_invalidates_compensation_fingerprint(self):
  self.extract('unknown-entity');self.prepare();self.h.apply();db=self.f.store.db
  row=db.execute('SELECT result_json FROM jobs WHERE id=?',(self.job['id'],)).fetchone();result=json.loads(row[0]);result['review'][0]['candidate_ids']=['synthetic-later-hint']
  with self.f.store.transaction():db.execute('UPDATE jobs SET result_json=? WHERE id=?',(json.dumps(result),self.job['id']))
  before=self.history()
  with self.assertRaises(PlatformError) as error:self.undo()
  self.assertEqual(error.exception.code,'REVISION_CONFLICT');self.assertEqual(self.history(),before)
 def test_old_retention_receipt_cannot_silently_authorize_current_undo(self):
  self.extract('unknown-entity');self.prepare();receipt=self.h.apply();receipt['import_reference_guard']['schema']='seraph.import-reference-guard/9';receipt['import_reference_guard'].pop('extraction_reference_contract')
  f=self.f
  with f.store.transaction():f.store._command(f.admin,f.scope,'admin','synthetic-old-retention-receipt','entity.core_reference_migration',receipt['request'],lambda:receipt)
  with self.assertRaises(PlatformError) as error:self.h.api._compensate_local(f.admin,f.scope,original_operation_id='synthetic-old-retention-receipt',reason='Synthetic legacy receipt',operation_id='reject-old-undo')
  self.assertEqual(error.exception.code,'COMPENSATION_UNSUPPORTED')
