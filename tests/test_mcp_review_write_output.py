"""Revision-bound feedback and explicit assessment preserve native policy effects atomically."""
import copy,unittest
import test_mcp_knowledge_output as fixtures
import test_mcp_record_output as wire
from seraph_platform import PlatformError
from seraph_platform.tool_outputs import validate,metadata

class ReviewWriteOutputTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.KnowledgeOutputTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f
  self.key,self.source=self.h.fact('Synthetic reviewed claim')
 def feedback(self,**kw):
  args=dict(assertion_id=self.key,assertion_revision=1,kind='wrong',reason='Synthetic feedback',operation_id='review-output-feedback');args.update(kw);return args
 def assessment(self,**kw):
  args=dict(assertion_id=self.key,assertion_revision=1,expected_review_revision=0,status='verified',confidence=.9,evidence=[dict(source_id=self.source,source_revision=1)],reason='Synthetic explicit assessment',operation_id='review-output-assess');args.update(kw);return args
 def reviewer(self):self.f.store.set_grants(self.f.owner,self.f.agent.principal_id,self.f.scope,['read','accept'])
 def snapshot(self):return list(self.f.store.db.iterdump())
 def test_helpful_feedback_never_increases_confidence_or_accepts_knowledge(self):
  value=self.h.rpc('knowledge_feedback',self.feedback(kind='helpful'));self.assertIsNone(value['verification_job_id'])
  self.assertEqual(value['review']['status'],'unassessed');self.assertIsNone(value['review']['confidence'])
  self.assertEqual(self.f.store.db.execute('SELECT count(*) FROM acceptances').fetchone()[0],0)
  self.assertEqual(self.f.store.db.execute('SELECT count(*) FROM jobs').fetchone()[0],0)
 def test_negative_feedback_pauses_recall_reuses_task_and_replays_exact_receipt(self):
  args=self.feedback();first=self.h.rpc('knowledge_feedback',args);self.assertEqual(first['review']['status'],'needs_review');self.assertIsNone(first['review']['confidence'])
  second=self.h.rpc('knowledge_feedback',self.feedback(kind='uncertain',operation_id='review-output-uncertain'))
  self.assertNotEqual(first['feedback_id'],second['feedback_id']);self.assertEqual(first['verification_job_id'],second['verification_job_id'])
  before=self.snapshot();self.assertEqual(self.h.rpc('knowledge_feedback',args,version='2025-03-26'),first);self.assertEqual(self.snapshot(),before)
 def test_accept_without_write_can_assess_but_cannot_add_ordinary_feedback(self):
  self.reviewer();value=self.h.rpc('knowledge_assess',self.assessment());self.assertEqual(value['status'],'verified');self.assertEqual(value['confidence'],.9)
  before=self.snapshot();self.assertTrue(wire.RecordOutputTests.raw(self,'knowledge_feedback',self.feedback())['isError']);self.assertEqual(self.snapshot(),before)
  self.assertEqual(self.f.store.db.execute('SELECT count(*) FROM acceptances').fetchone()[0],0)
 def test_low_score_assessment_returns_post_policy_hold_and_multiple_audit_versions(self):
  self.reviewer();args=self.assessment(confidence=.4);value=self.h.rpc('knowledge_assess',args)
  self.assertEqual((value['review_revision'],value['status'],value['confidence']),(2,'needs_review',None))
  rows=[tuple(r) for r in self.f.store.db.execute('SELECT status,confidence FROM review_revisions WHERE assertion_id=? ORDER BY revision',(self.key,))]
  self.assertEqual(rows,[('verified',.4),('needs_review',None)])
  before=self.snapshot();self.assertEqual(self.h.rpc('knowledge_assess',args),value);self.assertEqual(self.snapshot(),before)
 def rollback(self,name,args,corrupt):
  original,description=self.f.service.tools[name]
  self.f.service.tools[name]=(lambda *a,**kw:corrupt(original(*a,**kw)),description);before=self.snapshot()
  try:
   value=wire.RecordOutputTests.raw(self,name,args);self.assertTrue(value['isError']);self.assertNotIn('structuredContent',value)
   self.assertEqual(value['content'][0]['text'],'OUTPUT_CONTRACT_INVALID');self.assertEqual(self.snapshot(),before)
  finally:self.f.service.tools[name]=(original,description)
  return self.h.rpc(name,args)
 def test_feedback_typed_wrong_identity_rolls_back_feedback_audit_and_verification_job(self):
  value=self.rollback('knowledge_feedback',self.feedback(),lambda value:dict(value,feedback_id='wrong-feedback-id'))
  self.assertEqual(value['review']['review_revision'],1);self.assertEqual(self.f.store.db.execute('SELECT count(*) FROM knowledge_feedback').fetchone()[0],1)
 def test_assessment_typed_wrong_result_rolls_back_policy_review_and_queue_effects(self):
  self.reviewer()
  value=self.rollback('knowledge_assess',self.assessment(confidence=.4),lambda value:dict(value,status='verified',confidence=.9))
  self.assertEqual((value['review_revision'],value['status']),(2,'needs_review'))
  self.assertEqual(self.f.store.db.execute('SELECT count(*) FROM review_revisions').fetchone()[0],2)
 def test_invalid_assessment_receipt_rolls_back_actual_automatic_l3_promotion(self):
  from seraph_platform.trust import EvidenceTrust
  from seraph_platform.promotion import Promotion
  Promotion(self.f.store).policy_configure(self.f.owner,self.f.scope,values=dict(enabled=True,min_confidence=.95,min_independent_sources=1,require_structured=False),expected_revision=0,reason='Explicit synthetic policy',operation_id='review-output-promotion-policy')
  EvidenceTrust(self.f.store).source_attest(self.f.owner,self.f.scope,self.source,source_revision=1,expected_attestation_revision=0,status='verified',origin_family='synthetic-primary',origin_ref='record://synthetic-primary',reason='Synthetic independent origin',operation_id='review-output-source-attest')
  self.reviewer()
  self.assertEqual(self.f.store.db.execute('SELECT count(*) FROM acceptances').fetchone()[0],0)
  value=self.rollback('knowledge_assess',self.assessment(confidence=.99),lambda value:dict(value,confidence=.98))
  self.assertEqual(value['confidence'],.99)
  accepted=self.h.rpc('accepted_get',dict(assertion_id=self.key));self.assertEqual(accepted['revision'],1)
  self.assertEqual(self.f.store.db.execute('SELECT status FROM acceptances WHERE assertion_id=?',(self.key,)).fetchone()[0],'accepted')
  self.assertEqual(self.f.store.db.execute('SELECT count(*) FROM promotion_records').fetchone()[0],1)
 def test_wrong_revision_state_and_feedback_job_metadata_are_rejected(self):
  args=self.feedback();value=self.h.rpc('knowledge_feedback',args)
  for mutate in ('job','status','revision'):
   bad=copy.deepcopy(value)
   if mutate=='job':bad['verification_job_id']=None
   elif mutate=='status':bad['review']['status']='verified'
   else:bad['review']['assertion_revision']=2
   with self.assertRaises(PlatformError) as error:validate('knowledge_feedback',bad,arguments=args)
   self.assertEqual(error.exception.code,'OUTPUT_CONTRACT_INVALID')
  for name in ('knowledge_feedback','knowledge_assess'):self.assertFalse(metadata(name)['annotations']['readOnlyHint'])
 def test_stale_knowledge_wrong_evidence_and_missing_accept_preserve_state(self):
  before=self.snapshot();self.assertTrue(wire.RecordOutputTests.raw(self,'knowledge_assess',self.assessment())['isError']);self.assertEqual(self.snapshot(),before)
  self.reviewer();before=self.snapshot();args=self.assessment(evidence=[dict(source_id='unattached-source',source_revision=1)])
  self.assertTrue(wire.RecordOutputTests.raw(self,'knowledge_assess',args)['isError']);self.assertEqual(self.snapshot(),before)
  self.f.store.set_grants(self.f.owner,self.f.agent.principal_id,self.f.scope,['read','write'])
  self.f.store.revise_assertion(self.f.owner,self.f.scope,self.key,body=dict(text='Changed candidate'),source_id=self.source,source_revision=1,expected_revision=1,reason='Synthetic edit',operation_id='review-output-new-candidate')
  before=self.snapshot();self.assertTrue(wire.RecordOutputTests.raw(self,'knowledge_feedback',self.feedback())['isError']);self.assertEqual(self.snapshot(),before)
