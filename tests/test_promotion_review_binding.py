"""Native causal linkage is not guessed from timestamps or same assertion IDs."""
import unittest,json
from unittest.mock import patch
import test_adjustment_knowledge_verification_flow as fixtures
from seraph_platform.promotion_review_binding import inspect,for_report
from seraph_platform.verification_consumer import AdjudicationConsumer
from seraph_platform import PlatformError

class PromotionReviewBindingTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.KnowledgeCandidateVerificationFlowTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f;self.aid=self.h.aid
 def complete(self):
  self.h.proposal();self.h.allow_adjudication();self.result=AdjudicationConsumer(self.h.client,self.h.evaluator()).run_once();self.assertTrue(self.result['assessment_applied'])
 def proof(self):
  job=self.h.client.call('verification_get',dict(job_id=self.result['job_id']))
  with self.f.store.transaction(read_only=True):return for_report(self.f.store,self.f.scope,job)
 def test_manual_original_acceptance_has_no_invented_automatic_cause(self):
  with self.f.store.transaction(read_only=True):self.assertIsNone(inspect(self.f.store,self.f.scope,self.aid))
 def test_exact_report_assessment_causes_current_native_automatic_acceptance(self):
  self.complete();before=list(self.f.store.db.iterdump());v=self.proof();self.assertTrue(v['causal_binding_verified']);self.assertEqual(v['assertion_revision'],2);self.assertFalse(v['current_eligibility_checked']);self.assertEqual(before,list(self.f.store.db.iterdump()))
 def corrupt_promotion_report(self):
  row=self.f.store.db.execute('SELECT id,report_json FROM promotion_records WHERE scope_id=? AND assertion_id=? ORDER BY acceptance_revision DESC LIMIT 1',(self.f.scope,self.aid)).fetchone();report=json.loads(row['report_json']);report['review_revision']+=1
  # Bypass immutability only in this disposable database to test read-time detection.
  for trigger in self.f.store.db.execute("SELECT name FROM sqlite_master WHERE type='trigger' AND tbl_name='promotion_records'").fetchall():self.f.store.db.execute('DROP TRIGGER "'+trigger[0].replace('"','""')+'"')
  self.f.store.db.execute('UPDATE promotion_records SET report_json=? WHERE id=?',(json.dumps(report),row['id']))
 def test_tampered_promotion_report_cannot_adopt_native_binding(self):
  self.complete();self.corrupt_promotion_report()
  with self.assertRaises(PlatformError):self.proof()
 def test_later_explicit_manual_acceptance_does_not_keep_old_causal_link(self):
  self.complete();old=self.proof();self.f.store.accept(self.f.admin,self.f.scope,self.aid,assertion_revision=2,expected_assertion_revision=2,expected_acceptance_revision=old['acceptance_revision'],reason='Synthetic later manual decision',operation_id='later-manual-acceptance')
  self.assertIsNone(self.proof())
 def test_binding_failure_rolls_back_review_acceptance_report_and_promotion(self):
  from seraph_platform.verification import Verification
  self.h.proposal();self.h.allow_adjudication();api=Verification(self.f.store);job=api.claim(self.f.agent,self.f.scope,stage='adjudicate');self.assertIsNotNone(job)
  old=self.h.h.h.rpc('accepted_get',dict(assertion_id=self.aid));record=self.f.store.get_assertion(self.f.agent,self.f.scope,self.aid)
  with patch('seraph_platform.promotion_review_binding.bind',side_effect=RuntimeError('Synthetic interrupted causal binding')):
   with self.assertRaises(RuntimeError):api.report(self.f.agent,self.f.scope,job['id'],job['fencing_token'],outcome='verified',confidence=.99,evidence=record['evidence'],reason='Synthetic causal binding rollback',apply_assessment=True)
  self.assertEqual(self.h.h.h.rpc('accepted_get',dict(assertion_id=self.aid)),old)
  self.assertEqual(self.f.store.db.execute('SELECT count(*) FROM promotion_records WHERE scope_id=? AND assertion_id=?',(self.f.scope,self.aid)).fetchone()[0],0)
  self.assertEqual(api.get(self.f.agent,self.f.scope,job['id'])['state'],'running')
 def test_legacy_automatic_promotion_without_binding_is_not_backfilled(self):
  with patch('seraph_platform.promotion_review_binding.bind',return_value=None):self.complete()
  before=list(self.f.store.db.iterdump());self.assertIsNone(self.proof());self.assertEqual(before,list(self.f.store.db.iterdump()))
 def test_occupied_binding_cannot_be_adopted(self):
  from seraph_platform.promotion_review_binding import operation
  from seraph_platform.verification import Verification
  self.h.proposal();self.h.allow_adjudication();api=Verification(self.f.store);job=api.claim(self.f.agent,self.f.scope,stage='adjudicate');record=self.f.store.get_assertion(self.f.agent,self.f.scope,self.aid)
  self.f.store._command(self.f.agent,self.f.scope,'accept',operation(self.aid,2),'synthetic.occupied',{},lambda:{'occupied':True})
  before=list(self.f.store.db.iterdump())
  with self.assertRaises(PlatformError) as error:api.report(self.f.agent,self.f.scope,job['id'],job['fencing_token'],outcome='verified',confidence=.99,evidence=record['evidence'],reason='Synthetic occupied binding guard',apply_assessment=True)
  self.assertEqual(error.exception.code,'MAPPING_INTEGRITY');self.assertEqual(before,list(self.f.store.db.iterdump()))
