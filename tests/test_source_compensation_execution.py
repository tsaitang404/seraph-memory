"""Exact root compensation is one native transaction, never partial rollback."""
import unittest
from unittest.mock import patch
from seraph_platform import PlatformError,Session
from seraph_platform.core import request_authority,fail
from seraph_platform.source_compensation_execution import SourceCompensationExecution
from seraph_platform.source_adjudication_withdrawal import SourceAdjudicationWithdrawal
from seraph_platform.source_review_adjudication import SourceAdjudication
from seraph_platform.coalescence_adoption_states import CoalescenceAdoptionStates
from seraph_platform.tool_outputs import validate
import test_source_adjudication_compensation as fixtures
class ExecutionTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.CompensationTests();self.addCleanup(self.h.doCleanups);self.h.setUp();self.applied=self.h.consume();self.store=self.h.store;self.admin=self.h.admin;self.agent=self.h.agent;self.scope=self.h.scope;self.job=self.h.job;self.api=SourceCompensationExecution(self.store)
 def args(self):
  p=self.api.preview(self.admin,self.scope,source_review_job_id=self.job);return dict(source_review_job_id=self.job,expected_digest=p['preview_digest'],reason='Synthetic atomic consumed-source compensation',operation_id='execute-source-compensation',confirm_compensate=True)
 def apply(self,**changes):return self.api.apply(self.admin,self.scope,**(self.args()|changes))
 def test_atomic_root_hold_adoption_pause_decision_marker_and_historical_receipt_replay(self):
  args=self.args();physical=list(self.store.db.execute('SELECT * FROM assertion_evidence'));bodies=list(self.store.db.execute('SELECT * FROM assertion_revisions'));receipt=self.api.apply(self.admin,self.scope,**args);self.assertTrue(receipt['root_withdrawn']);self.assertEqual(receipt['contribution_id'],self.applied['contribution_id']);self.assertTrue(receipt['holds']);self.assertTrue(all(h['status']=='needs_review' and h['confidence'] is None for h in receipt['holds']));self.assertTrue(receipt['adoptions_paused']);self.assertEqual(physical,list(self.store.db.execute('SELECT * FROM assertion_evidence')));self.assertEqual(bodies,list(self.store.db.execute('SELECT * FROM assertion_revisions')));self.assertNotIn(self.h.h.plan['source_id'],[e['source_id'] for e in self.store.get_assertion(self.agent,self.scope,self.applied['assertion_id'],self.applied['assertion_revision'])['evidence']])
  status=SourceAdjudication(self.store).get(self.agent,self.scope,source_review_job_id=self.job);self.assertFalse(status['eligible_for_preparation']);self.assertIsNone(status['observation']);saved=self.api.get(self.agent,self.scope,source_review_job_id=self.job);self.assertEqual(saved['receipt'],receipt);self.assertFalse(saved['current_state_checked']);validate('evidence_source_compensation_get',saved,arguments=dict(scope_id=self.scope,source_review_job_id=self.job));self.assertEqual(CoalescenceAdoptionStates(self.store).get(self.admin,self.scope,adoption_id=self.h.h.plan['adoption_id'])['state'],'paused');snapshot=list(self.store.db.iterdump());self.assertEqual(receipt,self.api.apply(self.admin,self.scope,**args));self.assertEqual(snapshot,list(self.store.db.iterdump()));self.assertFalse(self.store.db.execute('PRAGMA foreign_key_check').fetchall())
 def test_late_final_event_failure_rolls_back_root_holds_adoption_and_both_receipts(self):
  args=self.args();before=list(self.store.db.iterdump());event=self.store._event
  def refuse(*a,**kw):
   event(*a,**kw)
   if a[4]=='assertion.evidence_source_compensated':raise RuntimeError('Synthetic failure after final compensated decision marker')
  with patch.object(self.store,'_event',side_effect=refuse),self.assertRaises(RuntimeError):self.api.apply(self.admin,self.scope,**args)
  self.assertEqual(before,list(self.store.db.iterdump()));self.assertIsNone(self.api.get(self.agent,self.scope,source_review_job_id=self.job));self.assertTrue(self.api.apply(self.admin,self.scope,**args)['root_withdrawn'])
 def test_exact_actual_owner_scope_admin_and_fresh_plan_are_required(self):
  other=Session(self.store.provision_principal(self.admin,'Synthetic other compensation administrator',admin=True));args=self.args();before=list(self.store.db.iterdump())
  with self.assertRaises(PlatformError):self.api.apply(other,self.scope,**args)
  for missing in ('admin','read','write','accept','work'):
   with request_authority([self.scope],{'admin','read','write','accept','work'}-{missing}),self.assertRaises(PlatformError):self.api.apply(self.admin,self.scope,**args)
  with self.assertRaises(PlatformError):self.api.apply(self.admin,self.scope,**(args|dict(expected_digest='0'*64)))
  with self.assertRaises(PlatformError):self.api.apply(self.admin,self.scope,**(args|dict(confirm_compensate=False)))
  self.assertEqual(before,list(self.store.db.iterdump()))
 def test_accepted_consumed_version_disputes_only_affected_l3(self):
  key=self.applied['assertion_id'];version=self.applied['assertion_revision'];old=self.store.db.execute('SELECT revision FROM acceptances WHERE scope_id=? AND assertion_id=?',(self.scope,key)).fetchone();self.store.accept(self.admin,self.scope,key,assertion_revision=version,expected_assertion_revision=version,expected_acceptance_revision=0 if old is None else old[0],reason='Synthetic L3 before atomic compensation',operation_id='compensation-accepted-current');receipt=self.apply();self.assertEqual(receipt['acceptance_disputed'][0]['accepted_revision'],version);self.assertEqual(self.store.db.execute('SELECT status FROM acceptances WHERE scope_id=? AND assertion_id=?',(self.scope,key)).fetchone()[0],'disputed');self.assertEqual(self.api.get(self.agent,self.scope,source_review_job_id=self.job)['receipt'],receipt)
 def test_public_output_rejection_rolls_back_and_read_only_recovery_returns_exact_receipt(self):
  import test_evidence_review_commands as wire
  args=self.args();self.agent_permissions=frozenset({'read'})
  def refuse(name,value,**kwargs):
   validate(name,value,**kwargs)
   if name=='evidence_source_compensate':fail('OUTPUT_CONTRACT_INVALID','Synthetic compensation output rejection')
  with wire.ReviewCommandsTests.wire(self) as call:
   before=list(self.store.db.iterdump())
   with patch('seraph_platform.tool_outputs.validate',side_effect=refuse):self.assertTrue(call('evidence_source_compensate',args)['isError'])
   self.assertEqual(before,list(self.store.db.iterdump()));r=call('evidence_source_compensate',args);self.assertTrue(r['root_withdrawn']);self.assertEqual(call('evidence_source_compensation_get',dict(source_review_job_id=self.job),agent=True)['receipt'],r);self.assertTrue(call('evidence_source_compensate',args,agent=True)['isError'])
 def test_running_version_job_is_fenced_and_existing_high_confidence_is_cleared(self):
  from seraph_platform.review import KnowledgeReview
  from seraph_platform.evidence_tasks import enqueue
  from seraph_platform.queue import JobQueue
  key=self.applied['assertion_id'];version=self.applied['assertion_revision'];record=self.store.get_assertion(self.admin,self.scope,key);review=KnowledgeReview(self.store);old=review.get(self.admin,self.scope,key);review.assess(self.admin,self.scope,key,assertion_revision=version,expected_review_revision=old['review_revision'],status='verified',confidence=.95,evidence=record['evidence'],reason='Synthetic prior verified confidence',operation_id='pre-compensation-confidence');current=review.get(self.admin,self.scope,key)
  with self.store.transaction():job=enqueue(self.store,self.scope,kind='knowledge.verify',dedupe_key='running-before-source-compensation',payload=dict(assertion_id=key,assertion_revision=version,review_revision=current['review_revision']),input_versions=[])
  queue=JobQueue(self.store);lease=queue.claim(self.admin,self.scope,job_id=job['id']);self.assertIsNotNone(lease);receipt=self.apply();self.assertGreaterEqual(receipt['fenced_jobs'],1);self.assertEqual(queue.get(self.admin,self.scope,job['id'])['state'],'superseded')
  with self.assertRaises(PlatformError):queue.complete(self.admin,self.scope,lease['id'],lease['fencing_token'],result={'late':True})
  selected=review.get(self.admin,self.scope,key);self.assertEqual(selected['status'],'needs_review');self.assertIsNone(selected['confidence']);self.assertTrue(receipt['holds'][0]['verification_job_id'])
 def test_raw_plan_change_and_partial_hold_failure_never_consume_contribution(self):
  from seraph_platform.review import KnowledgeReview
  from seraph_platform.evidence_propagation import EvidencePropagation
  args=self.args();key=self.applied['assertion_id'];version=self.applied['assertion_revision'];KnowledgeReview(self.store).feedback(self.admin,self.scope,key,assertion_revision=version,kind='uncertain',reason='Synthetic changed review before compensation',operation_id='changed-compensation-review');before=list(self.store.db.iterdump())
  with self.assertRaises(PlatformError):self.api.apply(self.admin,self.scope,**args)
  self.assertEqual(before,list(self.store.db.iterdump()));args=self.args();hold=EvidencePropagation._hold
  def refuse(*a,**kw):hold(*a,**kw);raise RuntimeError('Synthetic failure after native hold')
  with patch.object(EvidencePropagation,'_hold',refuse),self.assertRaises(RuntimeError):self.api.apply(self.admin,self.scope,**args)
  self.assertEqual(before,list(self.store.db.iterdump()));self.assertIsNone(self.api.get(self.agent,self.scope,source_review_job_id=self.job))
 def native_descendant(self,*,label="compensation-descendant",actor=None):
  actor=actor or self.admin
  import json
  from seraph_platform.core import encode
  from seraph_platform.assertion_coalescence import AssertionCoalescence
  from seraph_platform.assertion_coalescence_preparation import AssertionCoalescencePreparation
  from seraph_platform.assertion_coalescence_assessment_tasks import CoalescenceAssessmentTasks
  from seraph_platform.assertion_coalescence_decision import CoalescenceDecision,FAMILY
  from seraph_platform.assertion_coalescence_submission import CoalescenceSubmission
  from seraph_platform.assertion_coalescence_candidates import CoalescenceCandidates
  from seraph_platform.trust import EvidenceTrust
  key=self.applied['assertion_id'];document=CoalescenceDecision(self.store).template(actor,self.scope,assertion_id=key);source=self.store.record_source(actor,self.scope,system='manual.knowledge-review',external_id=label,content=encode(document),operation_id=label+'-source')['source_id'];EvidenceTrust(self.store).source_attest(actor,self.scope,source,source_revision=1,expected_attestation_revision=0,status='verified',origin_family=FAMILY,origin_ref='review://compensation-descendant',reason='Synthetic explicit descendant review',operation_id=label+'-attest');p=AssertionCoalescence(self.store).evidence_plan(actor,self.scope,assertion_id=key);prepared=AssertionCoalescencePreparation(self.store).prepare(actor,self.scope,assertion_id=key,preview_digest=p['plan_digest'],reason='Synthetic exact descendant preparation',operation_id=label+'-preparation',confirm_prepare=True)
  class Transport:
   def language(_,config,*,instructions,content):
    context=json.loads(content);by_id={s['assertion_id']:s for s in context['statements']};canonical=context['canonical_id'];return json.dumps(dict(schema='seraph.coalescence-assessment-response/1',assessments=[dict(assertion_id=aid,verdict='equivalent',evidence_ids=sorted(set(by_id[aid]['evidence_ids']+by_id[canonical]['evidence_ids'])),reason='Synthetic new candidate semantic comparison') for aid in sorted(set(by_id)-{canonical})]))
  tasks=CoalescenceAssessmentTasks(self.store,transport=Transport());job=tasks.enqueue(actor,self.scope,preparation_operation_id=prepared['operation_id'],confirm_enqueue=True);result=tasks.run_one(actor,self.scope,job_id=job['id']);self.assertEqual(result['state'],'succeeded');args=dict(assertion_id=key,preparation_operation_id=prepared['operation_id'],assessment_job_id=job['id'],decision_source_id=source,decision_source_revision=1);submission=CoalescenceSubmission(self.store).preview(actor,self.scope,**args);return CoalescenceCandidates(self.store).create(actor,self.scope,**args,submission_digest=submission['input_digest'],reason='Synthetic native descendant creation',operation_id=label+'-candidate',confirm_candidate=True)
 def test_native_coalescence_descendant_pauses_historical_l3_and_current_l2_together(self):
  key=self.applied['assertion_id'];version=self.applied['assertion_revision'];old=self.store.db.execute('SELECT revision FROM acceptances WHERE scope_id=? AND assertion_id=?',(self.scope,key)).fetchone();self.store.accept(self.admin,self.scope,key,assertion_revision=version,expected_assertion_revision=version,expected_acceptance_revision=0 if old is None else old[0],reason='Synthetic historical L3 before native descendant',operation_id='compensation-descendant-old-l3');child=self.native_descendant();p=self.api.preview(self.admin,self.scope,source_review_job_id=self.job);self.assertGreater(p['impact']['derived_contributions'],0);self.assertGreater(p['impact'].get('cross_assertion_descendants',0),0);self.assertEqual([t['assertion_revision'] for t in p['targets']],[version,child['revision']]);self.assertTrue(p['executable']);physical=list(self.store.db.execute('SELECT * FROM assertion_evidence'));receipt=self.apply();self.assertEqual([h['assertion_revision'] for h in receipt['holds']],[version,child['revision']]);self.assertIsNone(receipt['holds'][0]['verification_job_id']);self.assertIsNotNone(receipt['holds'][1]['verification_job_id']);self.assertEqual(receipt['acceptance_disputed'][0]['accepted_revision'],version);self.assertEqual(physical,list(self.store.db.execute('SELECT * FROM assertion_evidence')))
  for hold in receipt['holds']:self.assertNotIn(self.h.h.plan['source_id'],[e['source_id'] for e in self.store.get_assertion(self.agent,self.scope,hold['assertion_id'],hold['assertion_revision'])['evidence']]);self.assertEqual(self.api.get(self.agent,self.scope,source_review_job_id=self.job)['receipt'],receipt)
 def test_independent_later_manual_version_keeps_its_score_source_and_l3(self):
  from seraph_platform.review import KnowledgeReview
  key=self.applied['assertion_id'];child=self.native_descendant();sid=self.h.h.plan['source_id'];new=self.store.revise_assertion(self.admin,self.scope,key,body={'text':'Synthetic independent later manual knowledge'},source_id=sid,source_revision=1,expected_revision=child['revision'],reason='Synthetic independent candidate with fresh explicit evidence',operation_id='compensation-independent-current');version=new['revision'];record=self.store.get_assertion(self.admin,self.scope,key);review=KnowledgeReview(self.store);old=review.get(self.admin,self.scope,key);review.assess(self.admin,self.scope,key,assertion_revision=version,expected_review_revision=old['review_revision'],status='verified',confidence=.83,evidence=record['evidence'],reason='Synthetic independent current assessment',operation_id='compensation-independent-confidence');accepted=self.store.db.execute('SELECT revision FROM acceptances WHERE scope_id=? AND assertion_id=?',(self.scope,key)).fetchone();self.store.accept(self.admin,self.scope,key,assertion_revision=version,expected_assertion_revision=version,expected_acceptance_revision=0 if accepted is None else accepted[0],reason='Synthetic explicit independent current acceptance',operation_id='compensation-independent-l3');before_evidence=self.store.get_assertion(self.agent,self.scope,key)['evidence'];r=self.apply();self.assertNotIn(version,[h['assertion_revision'] for h in r['holds']]);self.assertEqual(r['acceptance_disputed'],[]);self.assertEqual(self.store.get_assertion(self.agent,self.scope,key)['evidence'],before_evidence);current=review.get(self.admin,self.scope,key);self.assertEqual((current['status'],current['confidence']),('verified',.83));self.assertEqual(self.store.get_accepted(self.agent,self.scope,key)['revision'],version)
 def test_lost_success_recovers_after_reopen_and_receipt_is_not_current_review_truth(self):
  from contextlib import closing
  from seraph_platform import PlatformStore
  from seraph_platform.review import KnowledgeReview
  args=self.args();receipt=self.api.apply(self.admin,self.scope,**args)
  with closing(PlatformStore(self.store.path,clock=self.store.clock)) as reopened:
   saved=SourceCompensationExecution(reopened).get(self.agent,self.scope,source_review_job_id=self.job);self.assertEqual(saved['receipt'],receipt);self.assertFalse(saved['current_state_checked'])
  key=self.applied['assertion_id'];record=self.store.get_assertion(self.admin,self.scope,key);review=KnowledgeReview(self.store);old=review.get(self.admin,self.scope,key);review.assess(self.admin,self.scope,key,assertion_revision=record['revision'],expected_review_revision=old['review_revision'],status='verified',confidence=.81,evidence=record['evidence'],reason='Synthetic later explicit reassessment',operation_id='compensation-later-review');saved=self.api.get(self.agent,self.scope,source_review_job_id=self.job);self.assertEqual(saved['receipt'],receipt);self.assertEqual(saved['receipt']['holds'][0]['status'],'needs_review');self.assertEqual(review.get(self.admin,self.scope,key)['status'],'verified');self.assertFalse(saved['current_state_checked'])
