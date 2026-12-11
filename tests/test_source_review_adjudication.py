"""A distinct real administrator decides source support without self-approval."""
import unittest
from unittest.mock import patch
from seraph_platform import PlatformError
from seraph_platform.core import request_authority
from seraph_platform.source_review_adjudication import SourceAdjudication
from seraph_platform.evidence_review_commands import EvidenceReviewCommands
from seraph_platform.coalescence_extension_apply import ExtensionApply
import test_evidence_source_reviews as fixtures
class SourceAdjudicationTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.SourceReviewTests();self.addCleanup(self.h.doCleanups);self.h.setUp();self.lease=self.h.claim();self.report=self.h.report(self.lease);self.store=self.h.store;self.admin=self.h.admin;self.agent=self.h.agent;self.scope=self.h.scope;self.job=self.lease['job_id'];self.api=SourceAdjudication(self.store);self.plan=self.api.preview(self.admin,self.scope,source_review_job_id=self.job);self.args=dict(source_review_job_id=self.job,expected_digest=self.plan['preview_digest'],verdict='supports',quotes=['The host state is ready.'],reason='Synthetic distinct source decision',operation_id='source-owner-decision',confirm_decide=True)
 def decide(self,**changes):return self.api.decide(self.admin,self.scope,**(self.args|changes))
 def test_native_reporter_identity_and_distinct_decision_preserve_both_observations(self):
  self.assertEqual(self.report['reported_by'],self.agent.principal_id);before=self.h.business();value=self.decide();self.assertTrue(value['adjudication_recorded']);self.assertFalse(value['evidence_approved']);self.assertEqual(before,self.h.business());status=self.api.get(self.agent,self.scope,source_review_job_id=self.job);self.assertTrue(status['eligible_for_preparation']);self.assertEqual(status['observation']['verdict'],'supports');self.assertEqual(self.h.api.get(self.agent,self.scope,job_id=self.job)['observation']['verdict'],'insufficient');self.assertEqual(self.h.h.get()['assessment']['observation']['verdict'],'contradicts')
  before=list(self.store.db.iterdump());self.assertEqual(value,self.decide());self.assertEqual(before,list(self.store.db.iterdump()))
 def test_adjudicated_support_reuses_exact_existing_prepare_approve_apply_pipeline(self):
  self.decide();api=EvidenceReviewCommands(self.store);p=api.prepare(self.agent,self.scope,extension_id=self.h.key,job_id=self.job);before=self.h.business();a=api.approve(self.admin,self.scope,extension_id=self.h.key,job_id=self.job,preparation_digest=p['preparation_digest'],reason='Synthetic explicit approval after independent decision',operation_id='decided-source-approve',confirm_approve=True);self.assertEqual(before,self.h.business());result=ExtensionApply(self.store).apply(self.admin,self.scope,approval_principal_id=a['approval_principal_id'],approval_operation_id=a['approval_operation_id'],reason='Synthetic decided source append',operation_id='decided-source-apply',confirm_apply=True);self.assertTrue(result['routing_revalidated']);self.assertEqual(self.h.h.get()['state'],'active_support');self.assertEqual(before['review_revisions'],self.h.business()['review_revisions']);self.assertEqual(before['acceptances'],self.h.business()['acceptances'])
 def test_self_decision_and_acceptless_credentials_are_rejected(self):
  before=list(self.store.db.iterdump())
  with request_authority([self.scope],['read','write','work']),self.assertRaises(PlatformError):self.decide()
  self.assertEqual(before,list(self.store.db.iterdump()))
  # A fresh source task reported by the owner cannot be adjudicated by that owner.
  second=fixtures.SourceReviewTests();self.addCleanup(second.doCleanups);second.setUp();job=second.request();lease=second.api.claim(second.admin,second.scope,job_id=job['job_id']);second.api.report(second.admin,second.scope,job_id=lease['job_id'],fencing_token=lease['fencing_token'],verdict='insufficient',quotes=[],reason='Synthetic owner source review');api=SourceAdjudication(second.store);p=api.preview(second.admin,second.scope,source_review_job_id=lease['job_id']);self.assertFalse(p['actor_distinct'])
  with self.assertRaises(PlatformError):api.decide(second.admin,second.scope,**(self.args|dict(source_review_job_id=lease['job_id'],expected_digest=p['preview_digest'])))
 def test_rejecting_decision_and_false_source_quotes_cannot_prepare_support(self):
  with self.assertRaises(PlatformError):self.decide(quotes=['invented source quote'])
  self.decide(verdict='contradicts');self.assertFalse(self.api.get(self.agent,self.scope,source_review_job_id=self.job)['eligible_for_preparation'])
  with self.assertRaises(PlatformError):EvidenceReviewCommands(self.store).prepare(self.agent,self.scope,extension_id=self.h.key,job_id=self.job)
 def test_late_native_record_failure_rolls_back_inner_and_outer_receipts(self):
  before=list(self.store.db.iterdump());native=self.store._event
  def refuse(*args,**kwargs):
   native(*args,**kwargs)
   if args[4]=='assertion.evidence_source_adjudicated':raise RuntimeError('Synthetic decision audit failure')
  with patch.object(self.store,'_event',side_effect=refuse),self.assertRaises(RuntimeError):self.decide()
  self.assertEqual(before,list(self.store.db.iterdump()));self.assertIsNone(self.api.get(self.agent,self.scope,source_review_job_id=self.job))
 def test_decision_alone_cannot_bypass_source_or_confidence_auto_gates(self):
  from seraph_platform.automatic_evidence_append import AutomaticEvidenceAppend
  self.decide();value=AutomaticEvidenceAppend(self.store).preview(self.agent,self.scope,extension_id=self.h.key);self.assertEqual(value['assessment_job_id'],self.job);self.assertNotIn('SOURCE_SUPPORT_NOT_CONFIRMED',value['reasons']);self.assertIn('SOURCE_UNVERIFIED',value['reasons']);self.assertFalse(value['eligible']);self.assertEqual(self.h.h.get()['assessment']['observation']['verdict'],'contradicts')
 def test_real_mcp_owner_decision_and_read_work_reporter_cannot_self_decide(self):
  import test_evidence_review_commands as wire
  self.agent_permissions=frozenset({'read','work'})
  with wire.ReviewCommandsTests.wire(self) as call:
   p=call('evidence_source_adjudication_preview',dict(source_review_job_id=self.job));self.assertEqual(p['reported_by'],self.agent.principal_id);value=call('evidence_source_adjudicate',self.args);self.assertTrue(value['adjudication_recorded']);self.assertTrue(call('evidence_source_adjudication_get',dict(source_review_job_id=self.job),agent=True)['eligible_for_preparation']);self.assertTrue(call('evidence_source_adjudicate',self.args,agent=True)['isError'])
 def test_policy_can_append_decided_support_only_after_native_source_verification(self):
  from seraph_platform.trust import EvidenceTrust
  from seraph_platform.coalescence_extension_tasks import ExtensionAssessmentTasks
  from seraph_platform.automatic_evidence_append import AutomaticEvidenceAppend
  from seraph_platform.evidence_append_scanner import EvidenceAppendScanner
  h=fixtures.SourceReviewTests();self.addCleanup(h.doCleanups);h.setUp();self._verify_native_confidence(h);sid=h.h.h.source;EvidenceTrust(h.store).source_attest(h.admin,h.scope,sid,source_revision=1,expected_attestation_revision=0,status='verified',origin_family='synthetic.adjudicated-source',origin_ref='fixture://adjudicated-source',reason='Synthetic native verified source',operation_id='adjudicated-source-attest');tasks=ExtensionAssessmentTasks(h.store,transport=h.h.h.h.transport);job=tasks.enqueue(h.admin,h.scope,extension_id=h.key);tasks.run_one(h.admin,h.scope,job_id=job['id']);lease=h.claim();h.report(lease);api=SourceAdjudication(h.store);p=api.preview(h.admin,h.scope,source_review_job_id=lease['job_id']);api.decide(h.admin,h.scope,**(self.args|dict(source_review_job_id=lease['job_id'],expected_digest=p['preview_digest'])));before=h.business();decision=AutomaticEvidenceAppend(h.store).preview(h.agent,h.scope,extension_id=h.key);self.assertTrue(decision['eligible'],decision['reasons']);value=EvidenceAppendScanner(h.store).step(h.admin,h.scope);self.assertEqual(next(r for r in value['items'] if r['extension_id']==h.key)['action'],'applied');self.assertEqual(before['review_revisions'],h.business()['review_revisions']);self.assertEqual(before['acceptances'],h.business()['acceptances'])
 def test_policy_close_hides_decision_and_approval_preparation_becomes_stale(self):
  from seraph_platform.evidence_append_policy import DEFAULTS
  self.decide();self.h.policy.configure(self.admin,self.scope,values=DEFAULTS,expected_revision=1,reason='Synthetic close decision policy',operation_id='decision-policy-off');value=self.api.get(self.agent,self.scope,source_review_job_id=self.job);self.assertFalse(value['inputs_current']);self.assertIsNone(value['observation']);self.assertFalse(value['eligible_for_preparation'])
  with self.assertRaises(PlatformError):EvidenceReviewCommands(self.store).prepare(self.agent,self.scope,extension_id=self.h.key,job_id=self.job)

 def _verify_native_confidence(self,h):
  from seraph_platform.review import KnowledgeReview
  from seraph_platform.coalescence_candidate_semantics import CoalescenceCandidateSemantics
  from seraph_platform.coalescence_adoption_states import CoalescenceAdoptionStates
  v=h.h.get();record=h.store.get_assertion(h.admin,h.scope,v['assertion_id']);review=KnowledgeReview(h.store);old=review.get(h.admin,h.scope,v['assertion_id']);review.assess(h.admin,h.scope,v['assertion_id'],assertion_revision=record['revision'],expected_review_revision=old['review_revision'],status='verified',confidence=.95,evidence=record['evidence'],reason='Synthetic preexisting native confidence',operation_id='decided-source-native-confidence');op=h.store.db.execute('SELECT candidate_operation_id FROM coalescence_adoptions WHERE id=?',(v['adoption_id'],)).fetchone()[0];semantic=CoalescenceCandidateSemantics(h.store).preview(h.admin,h.scope,operation_id=op);CoalescenceAdoptionStates(h.store).set(h.admin,h.scope,adoption_id=v['adoption_id'],expected_revision=0,state='active',semantic_digest=semantic['semantic_digest'],reason='Synthetic verified canonical confidence baseline',operation_id='decided-source-confidence-refresh',confirm_state=True)
 def test_public_output_failure_rolls_back_canonical_and_outer_decisions(self):
  import test_evidence_review_commands as wire
  from seraph_platform.tool_outputs import validate as native
  from seraph_platform.core import fail
  def invalid(name,value,**kwargs):
   native(name,value,**kwargs)
   if name=='evidence_source_adjudicate':fail('OUTPUT_CONTRACT_INVALID','Synthetic source decision output rejection')
  with wire.ReviewCommandsTests.wire(self) as call:
   before=list(self.store.db.iterdump())
   with patch('seraph_platform.tool_outputs.validate',side_effect=invalid):self.assertTrue(call('evidence_source_adjudicate',self.args)['isError'])
   self.assertEqual(before,list(self.store.db.iterdump()));self.assertIsNone(self.api.get(self.agent,self.scope,source_review_job_id=self.job));self.assertTrue(call('evidence_source_adjudicate',self.args)['adjudication_recorded'])
 def test_legacy_report_without_server_recorded_actor_is_not_assigned_to_caller(self):
  from seraph_platform.queue import JobQueue
  native=JobQueue.complete
  def legacy(queue,*args,**kwargs):
   effect=kwargs.get('effect')
   if effect is not None:
    def old_effect():
     value=effect();value.pop('reported_by',None);value['schema']='seraph.evidence-source-observation/1';return value
    kwargs={**kwargs,'effect':old_effect}
   return native(queue,*args,**kwargs)
  h=fixtures.SourceReviewTests();self.addCleanup(h.doCleanups);h.setUp();lease=h.claim()
  with patch.object(JobQueue,'complete',legacy):h.report(lease)
  api=SourceAdjudication(h.store);p=api.preview(h.admin,h.scope,source_review_job_id=lease['job_id']);self.assertFalse(p['reporter_known']);self.assertIsNone(h.api.get(h.agent,h.scope,job_id=lease['job_id'])['reported_by'])
  with self.assertRaises(PlatformError):api.decide(h.admin,h.scope,**(self.args|dict(source_review_job_id=lease['job_id'],expected_digest=p['preview_digest'])))
