"""Reviewed quote coordinates commit with their exact native producer, not trust."""
import hashlib,json,sqlite3,unittest
from unittest.mock import patch
import test_evidence_producers as fixtures
from seraph_platform import PlatformStore,PlatformError
from seraph_platform.reviewed_evidence_spans import ReviewedEvidenceSpans,SYSTEM
from seraph_platform.evidence_producers import EvidenceProducers
from seraph_platform.review import KnowledgeReview
from seraph_platform.trust import EvidenceTrust


class ReviewedEvidenceSpanTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.ProducerTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f
  self.job,self.target,self.source,self.args=self.h.held();self.api=ReviewedEvidenceSpans(self.f.store)
 def resolve(self):return self.f.extraction.review_resolve(self.f.admin,self.f.scope,**self.args)
 def binding(self):return EvidenceProducers(self.f.store).link(self.f.scope,self.job['id'],0,1)
 def get(self):return self.api.get(self.f.admin,self.f.scope,contribution_id=self.binding()['contribution_id'])
 def test_snapshot_is_exact_immutable_and_survives_reopen_and_retry(self):
  before_report=self.f.extraction.get(self.f.admin,self.f.scope,self.job['id'])['result'];receipt=self.resolve();span=self.get()
  evidence=before_report['review'][0]['proposal']['evidence'];self.assertEqual((span['start'],span['end']),(evidence['start'],evidence['end']))
  self.assertEqual(span['quote_sha256'],hashlib.sha256(evidence['quote'].encode()).hexdigest());self.assertTrue(span['historical_snapshot'])
  self.assertFalse(span['current_applicability_checked']);self.assertFalse(span['independent_evidence_granted'])
  self.assertEqual(self.f.extraction.get(self.f.admin,self.f.scope,self.job['id'])['result'],before_report)
  self.assertEqual(KnowledgeReview(self.f.store).get(self.f.admin,self.f.scope,self.target['assertion_id'])['status'],'unassessed')
  before=list(self.f.store.db.iterdump());self.assertEqual(self.resolve(),receipt);self.assertEqual(list(self.f.store.db.iterdump()),before)
  other=PlatformStore(self.f.store.path,clock=self.f.store.clock)
  try:self.assertEqual(ReviewedEvidenceSpans(other).get(self.f.admin,self.f.scope,contribution_id=span['contribution_id']),span)
  finally:other.close()
  row=self.f.store.db.execute('SELECT id FROM sources WHERE scope_id=? AND system=?',(self.f.scope,SYSTEM)).fetchone()
  content=self.f.store.get_source(self.f.admin,self.f.scope,row['id'],1)['content'];self.assertNotIn(evidence['quote'],content);self.assertNotIn('quote',json.loads(content))
  self.assertTrue(EvidenceTrust(self.f.store).source_get(self.f.admin,self.f.scope,row['id'])['lineage']['invalid_ancestor'])
 def test_metadata_failure_rolls_back_resolution_link_and_all_command_receipts(self):
  self.f.store.db.execute("CREATE TRIGGER reject_reviewed_span BEFORE INSERT ON sources WHEN NEW.system='platform.reviewed-evidence-spans/1' BEGIN SELECT RAISE(ABORT,'synthetic failure'); END")
  before=list(self.f.store.db.iterdump())
  with self.assertRaises(sqlite3.IntegrityError):self.resolve()
  self.assertEqual(list(self.f.store.db.iterdump()),before);self.assertIsNone(self.binding())
  self.f.store.db.execute('DROP TRIGGER reject_reviewed_span');self.resolve();self.assertIsNotNone(self.get())
 def test_changed_saved_proposal_cannot_rewrite_the_frozen_quote(self):
  self.resolve();row=self.f.store.db.execute('SELECT result_json FROM jobs WHERE id=?',(self.job['id'],)).fetchone()
  report=json.loads(row[0]);proposal=report['review'][0]['proposal'];proposal['evidence'].update(start=0,end=9,quote='Fictional');proposal['body']['text']='Fictional'
  self.f.store.db.execute('UPDATE jobs SET result_json=? WHERE id=?',(json.dumps(report),self.job['id']))
  with self.assertRaises(PlatformError) as caught:self.get()
  self.assertEqual(caught.exception.code,'IMPORT_INTEGRITY')
 def test_legacy_link_without_snapshot_stays_missing_and_readonly(self):
  # Emulate a pre-feature native resolution, rather than invent old coordinates.
  with patch.object(ReviewedEvidenceSpans,'_record',return_value=None):self.resolve()
  before=list(self.f.store.db.iterdump());self.assertIsNone(self.get());self.assertEqual(list(self.f.store.db.iterdump()),before)
  with self.f.store.transaction():
   with self.assertRaises(PlatformError) as caught:self.api._record(self.f.admin,self.f.scope,job_id=self.job['id'],ordinal=0,decision_revision=1,operation_id=self.args['operation_id'])
  self.assertEqual(caught.exception.code,'EVIDENCE_PRODUCER_REUSED');self.assertIsNone(self.get());self.assertEqual(list(self.f.store.db.iterdump()),before)
 def test_later_withdrawal_and_reopen_do_not_rewrite_historical_snapshot(self):
  self.resolve();old=self.get();key=old['contribution_id']
  from seraph_platform.evidence_withdrawals import EvidenceWithdrawals
  withdrawals=EvidenceWithdrawals(self.f.store);preview=withdrawals.preview(self.f.admin,self.f.scope,contribution_id=key)
  withdrawals.apply(self.f.admin,self.f.scope,contribution_id=key,preview_digest=preview['preview_digest'],reason='Synthetic link withdrawal',operation_id='review-span-withdraw',confirm_withdraw=True)
  plan=self.f.extraction.review_reopen_preview(self.f.admin,self.f.scope,job_id=self.job['id'],ordinal=0);self.assertEqual(plan['blockers'],[])
  self.f.extraction.review_reopen(self.f.admin,self.f.scope,job_id=self.job['id'],ordinal=0,preview_digest=plan['preview_digest'],reason='Synthetic reopen',operation_id='review-span-reopen',confirm_reopen=True)
  self.assertEqual(self.get(),old);self.assertEqual(self.f.extraction._decision(self.f.scope,self.job['id'],0)['action'],'reopen')
 def test_scope_namespace_and_transaction_guards(self):
  self.resolve();key=self.get()['contribution_id'];other=self.f.store.create_scope(self.f.admin,'Other reviewed quote scope')
  with self.assertRaises(PlatformError):self.api.get(self.f.admin,other,contribution_id=key)
  from seraph_platform.service import ToolService
  before=list(self.f.store.db.iterdump())
  with self.assertRaises(PlatformError) as caught:ToolService(self.f.store,[])._record_source(self.f.admin,self.f.scope,system=SYSTEM,external_id=key,content='{}',operation_id='review-span-forged')
  self.assertEqual(caught.exception.code,'CACHE_MANAGED');self.assertEqual(list(self.f.store.db.iterdump()),before)
  with self.assertRaises(PlatformError):self.api._record(self.f.admin,self.f.scope,job_id=self.job['id'],ordinal=0,decision_revision=1,operation_id='review-span-outside')
  self.f.store.set_grants(self.f.admin,self.f.agent.principal_id,self.f.scope,['write'])
  with self.assertRaises(PlatformError):self.api.get(self.f.agent,self.f.scope,contribution_id=key)
 def test_metadata_cannot_be_revised_to_replace_a_frozen_quote(self):
  self.resolve();key=self.get()['contribution_id']
  self.f.store.record_source(self.f.admin,self.f.scope,system=SYSTEM,external_id=key,content='{}',expected_revision=1,operation_id='review-span-corrupt-revision')
  with self.assertRaises(PlatformError) as caught:self.get()
  self.assertEqual(caught.exception.code,'IMPORT_INTEGRITY')
 def test_technical_coordinate_events_do_not_advance_trilium_knowledge_watermark(self):
  from seraph_platform.trilium_mapping import TriliumMapping
  entity=self.f.store.create_entity(self.f.admin,self.f.scope,namespace='review-span-test',external_key='host',type_key='host',name='Synthetic reviewed span host',operation_id='review-span-entity')['entity_id']
  mapping=TriliumMapping(self.f.store);before=mapping.snapshot(self.f.admin,self.f.scope,entity_id=entity)
  self.f.store.record_source(self.f.admin,self.f.scope,system=SYSTEM,external_id='synthetic-unbound-coordinate-event',content='{}',operation_id='review-span-technical-event')
  self.assertEqual(mapping.snapshot(self.f.admin,self.f.scope,entity_id=entity),before)
