"""Atomic administrator propagation, using native synthetic extraction and inheritance."""
import unittest
from unittest.mock import patch
from seraph_platform import PlatformError
from seraph_platform.evidence_propagation import EvidencePropagation
from seraph_platform.evidence_tasks import enqueue,epoch
from seraph_platform.queue import JobQueue
from seraph_platform.review import KnowledgeReview
import test_evidence_runtime as fixtures

class EvidencePropagationTests(unittest.TestCase):
 def setUp(self):
  self.fixture=fixtures.EvidenceRuntimeTests();self.fixture.setUp();self.addCleanup(self.fixture.doCleanups)
  self.f=self.fixture.f;self.fixture.inherit();self.api=EvidencePropagation(self.f.store);self.queue=JobQueue(self.f.store)
 def plan(self):return self.api.preview(self.f.admin,self.f.scope,contribution_id=self.fixture.root)
 def apply(self,plan=None,operation='propagate'):
  return self.api.apply(self.f.admin,self.f.scope,contribution_id=self.fixture.root,preview_digest=(plan or self.plan())['preview_digest'],reason='Synthetic incorrect original support',operation_id=operation,confirm_withdraw=True)
 def task(self,version):
  f=self.f
  with f.store.transaction():return enqueue(f.store,f.scope,kind='knowledge.verify',dedupe_key='synthetic-before-'+str(version),payload=dict(assertion_id=self.fixture.key,assertion_revision=version,review_revision=0),input_versions=[])
 def accept(self,version,current=2):
  f=self.f;return f.store.accept(f.admin,f.scope,self.fixture.key,assertion_revision=version,expected_assertion_revision=current,expected_acceptance_revision=0,reason='Synthetic acceptance',operation_id='propagation-accept')
 def assess(self,version,confidence=.95):
  f=self.f;api=KnowledgeReview(f.store)
  return api.assess(f.admin,f.scope,self.fixture.key,assertion_revision=version,expected_review_revision=self.review(version)['review_revision'],status='verified',confidence=confidence,evidence=[dict(source_id=f.source['source_id'],source_revision=1)],reason='Synthetic verified current revision',operation_id='assessment-'+str(version))
 def review(self,version):return KnowledgeReview(self.f.store).get(self.f.admin,self.f.scope,self.fixture.key,assertion_revision=version)
 def snapshot(self):
  return {t:[tuple(r) for r in self.f.store.db.execute('SELECT * FROM '+t+' ORDER BY rowid')] for t in ('operations','evidence_contribution_withdrawals','outbox','jobs','review_revisions','review_heads','knowledge_feedback','acceptances','acceptance_history')}
 def test_fences_every_affected_version_holds_confidence_and_disputes_l3_atomically(self):
  f=self.f;self.assess(2);self.assertEqual(self.review(2)['confidence'],.95);self.accept(2);old1=self.task(1);old2=self.task(2);running=self.queue.claim(f.agent,f.scope,job_id=old2['id'])
  before=[epoch(f.store,f.scope,self.fixture.key,v) for v in (1,2)];calls=f.transport.calls
  plan=self.plan();self.assertTrue(plan['executable']);self.assertEqual([t['assertion_revision'] for t in plan['targets']],[1,2])
  receipt=self.apply(plan);self.assertEqual(f.transport.calls,calls)
  for old in (old1,old2):self.assertEqual(self.queue.get(f.admin,f.scope,old['id'])['state'],'superseded')
  self.assertGreater(epoch(f.store,f.scope,self.fixture.key,1),before[0]);self.assertGreater(epoch(f.store,f.scope,self.fixture.key,2),before[1])
  for version in (1,2):self.assertEqual(self.review(version)['status'],'needs_review');self.assertIsNone(self.review(version)['confidence'])
  self.assertIsNone(receipt['holds'][0]['verification_job_id']);self.assertIsNotNone(receipt['holds'][1]['verification_job_id'])
  self.assertEqual(f.store.db.execute('SELECT status FROM acceptances WHERE assertion_id=?',(self.fixture.key,)).fetchone()[0],'disputed')
  self.assertEqual(self.fixture.evidence(),[]);self.assertTrue(receipt['public_tool_registered'])
  with self.assertRaises(PlatformError):self.queue.complete(f.agent,f.scope,running['id'],running['fencing_token'],result={'late':True})
 def test_replay_is_exact_and_does_not_repeat_holds_events_or_jobs(self):
  plan=self.plan();receipt=self.apply(plan);after=self.snapshot();self.assertEqual(self.apply(plan),receipt);self.assertEqual(self.snapshot(),after)
 def test_existing_current_hold_gets_fresh_global_token_after_historical_hold(self):
  f=self.f;key=self.fixture.key
  old=KnowledgeReview(f.store).feedback(f.admin,f.scope,key,assertion_revision=2,kind='uncertain',reason='Synthetic existing hold',operation_id='already-pending')
  receipt=self.apply();current=receipt['holds'][-1]
  self.assertGreater(current['review_revision'],old['review']['review_revision'])
  self.assertEqual(current['review_revision'],self.review(2)['review_revision'])
  job=self.queue.get(f.admin,f.scope,current['verification_job_id'])
  self.assertTrue(self.queue._input_current(f.scope,job['kind'],job['payload'],job['input_versions']))
  self.assertEqual(self.queue.get(f.admin,f.scope,old['verification_job_id'])['state'],'superseded')
 def test_unrelated_current_revision_review_jobs_and_acceptance_remain_unchanged(self):
  f=self.f;key=self.fixture.key
  f.store.revise_assertion(f.admin,f.scope,key,body={'text':'Independent current fact'},source_id=f.source['source_id'],source_revision=1,expected_revision=2,reason='Synthetic independent revision',operation_id='independent-third')
  self.assess(3,.93);self.accept(3,current=3);task=self.task(3)
  before=self.review(3);acceptance=tuple(f.store.db.execute('SELECT * FROM acceptances WHERE assertion_id=?',(key,)).fetchone())
  plan=self.plan();self.assertFalse(plan['pause_acceptance']);self.assertEqual([t['assertion_revision'] for t in plan['targets']],[1,2]);receipt=self.apply(plan)
  after=self.review(3);self.assertEqual(after['status'],before['status']);self.assertEqual(after['confidence'],before['confidence'])
  self.assertEqual(tuple(f.store.db.execute('SELECT * FROM acceptances WHERE assertion_id=?',(key,)).fetchone()),acceptance)
  self.assertEqual(self.queue.get(f.admin,f.scope,task['id']),task);self.assertIsNone(receipt['acceptance_disputed'])
  self.assertTrue(all(h['verification_job_id'] is None for h in receipt['holds']))
  self.assertEqual(after['confidence'],.93)
 def test_stale_review_or_independent_evidence_invalidates_complete_preview(self):
  plan=self.plan();f=self.f
  f.store.create_assertion(f.admin,f.scope,body={**self.fixture.body,'subject_id':self.fixture.endpoint},source_id=f.source['source_id'],source_revision=1,operation_id='new-independent-support')
  before=self.snapshot()
  with self.assertRaises(PlatformError) as error:self.apply(plan)
  self.assertEqual(error.exception.code,'REVISION_CONFLICT');self.assertEqual(self.snapshot(),before)
 def test_historical_l3_is_paused_without_replacing_independent_current_review(self):
  f=self.f;key=self.fixture.key
  f.store.revise_assertion(f.admin,f.scope,key,body={'text':'Independent current fact'},source_id=f.source['source_id'],source_revision=1,expected_revision=2,reason='Synthetic independent revision',operation_id='independent-third')
  self.assess(3,.93);self.accept(1,current=3);task=self.task(3)
  plan=self.plan();self.assertTrue(plan['pause_acceptance']);receipt=self.apply(plan)
  self.assertIsNotNone(receipt['acceptance_disputed']);self.assertEqual(self.review(3)['confidence'],.93)
  self.assertEqual(self.review(3)['status'],'verified');self.assertEqual(self.queue.get(f.admin,f.scope,task['id']),task)
  for version in (1,2):self.assertEqual(self.review(version)['status'],'needs_review')
 def test_late_hold_failure_rolls_back_every_fence_event_and_withdrawal(self):
  self.accept(2);self.task(1);self.task(2);plan=self.plan();before=self.snapshot();native=self.api._hold;calls=[]
  def fail_late(*args,**kwargs):
   calls.append(1)
   if len(calls)==2:raise RuntimeError('Synthetic late hold failure')
   return native(*args,**kwargs)
  with patch.object(self.api,'_hold',fail_late),self.assertRaises(RuntimeError):self.apply(plan)
  self.assertEqual(len(calls),2);self.assertEqual(self.snapshot(),before);self.assertEqual(len(self.fixture.evidence()),1)
 def test_acceptance_failure_after_all_holds_rolls_back_every_effect(self):
  self.accept(2);self.task(1);self.task(2);plan=self.plan();before=self.snapshot()
  with patch.object(self.f.store,'accept',side_effect=RuntimeError('Synthetic acceptance failure')),self.assertRaises(RuntimeError):self.apply(plan)
  self.assertEqual(self.snapshot(),before);self.assertEqual(len(self.fixture.evidence()),1)
 def test_existing_internal_receipt_cannot_be_adopted(self):
  from seraph_platform.core import digest
  f=self.f;leaf='evidence-propagation:'+digest('propagate')+':hold:2'
  with f.store.transaction():f.store._command(f.admin,f.scope,'accept',leaf,'synthetic.preexisting',{},lambda:{'synthetic':True})
  plan=self.plan();before=self.snapshot()
  with self.assertRaises(PlatformError) as error:self.apply(plan)
  self.assertEqual(error.exception.code,'EVIDENCE_WITHDRAWAL_REUSED');self.assertEqual(self.snapshot(),before)
 def test_scope_authority_confirmation_and_public_boundary(self):
  f=self.f
  with self.assertRaises(PlatformError):self.api.preview(f.agent,f.scope,contribution_id=self.fixture.root)
  other=f.store.create_scope(f.admin,'Propagation other')
  with self.assertRaises(PlatformError) as error:self.api.preview(f.admin,other,contribution_id=self.fixture.root)
  self.assertEqual(error.exception.code,'NOT_FOUND')
  plan=self.plan()
  with self.assertRaises(PlatformError) as error:self.api.apply(f.admin,f.scope,contribution_id=self.fixture.root,preview_digest=plan['preview_digest'],reason='Synthetic',operation_id='no-confirm')
  self.assertEqual(error.exception.code,'REVIEW_CONFIRMATION_REQUIRED')
  from seraph_platform.evidence_withdrawals import EvidenceWithdrawals
  ordinary=EvidenceWithdrawals(f.store).preview(f.admin,f.scope,contribution_id=self.fixture.root)
  self.assertFalse(ordinary['executable']);self.assertIn('INHERITED_EVIDENCE_RUNTIME_REQUIRED',ordinary['blockers'])
