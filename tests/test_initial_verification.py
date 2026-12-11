"""Initial checks preserve unknown confidence and require fresh scheduling inputs."""
import unittest
from unittest.mock import patch
import test_pipeline_worker as fixtures
from seraph_platform.automation import AutomationPolicy,DEFAULTS
from seraph_platform.initial_verification import enqueue,TRIGGER
from seraph_platform.review import KnowledgeReview
from seraph_platform.verification import Verification
from seraph_platform import PlatformError

class InitialVerificationTests(unittest.TestCase):
 def setUp(self):
  self.f=fixtures.WorkerTests();self.addCleanup(self.f.doCleanups);self.f.setUp();self.store=self.f.store;self.scope=self.f.scope
 def drain(self):self.f.drain()
 def jobs(self):return self.store.db.execute("SELECT id FROM jobs WHERE kind='knowledge.verify'").fetchall()
 def job(self):return self.f.worker.queue.get(self.f.agent,self.scope,self.jobs()[0][0])
 def test_native_extraction_schedules_unknown_candidate_once_without_assessment_or_acceptance(self):
  self.drain();self.assertEqual(len(self.jobs()),1);job=self.job();self.assertEqual(job['payload']['trigger'],TRIGGER);self.assertEqual(job['payload']['review_revision'],0)
  state=KnowledgeReview(self.store).get(self.f.agent,self.scope,job['payload']['assertion_id']);self.assertEqual((state['status'],state['confidence'],state['review_revision']),('unassessed',None,0))
  self.assertEqual(self.store.db.execute('SELECT count(*) FROM acceptances').fetchone()[0],0)
  self.drain();self.assertEqual(len(self.jobs()),1)
  task=Verification(self.store).claim(self.f.agent,self.scope);self.assertEqual(task['id'],job['id'])
  self.assertTrue(Verification(self.store).context(self.f.agent,self.scope,job['id'])['task_versions_current'])
 def test_auto_verify_off_prevents_initial_scheduling(self):
  AutomationPolicy(self.store).configure(self.f.admin,self.scope,values=dict(DEFAULTS,auto_verify=False),expected_revision=0,reason='Synthetic disable',operation_id='initial-disable')
  self.drain();self.assertEqual(self.jobs(),[])
  self.assertEqual(self.store.db.execute('SELECT count(*) FROM assertions').fetchone()[0],1)
 def test_policy_change_fences_pending_initial_task_without_altering_review(self):
  self.drain();job=self.job()
  AutomationPolicy(self.store).configure(self.f.admin,self.scope,values=dict(DEFAULTS,auto_verify=False),expected_revision=0,reason='Synthetic pause',operation_id='initial-pause')
  self.assertIsNone(Verification(self.store).claim(self.f.agent,self.scope))
  self.assertEqual(self.f.worker.queue.get(self.f.agent,self.scope,job['id'])['state'],'superseded')
  self.assertEqual(self.store.db.execute('SELECT count(*) FROM review_revisions').fetchone()[0],0)
 def test_feedback_review_created_after_enqueue_supersedes_initial_request(self):
  self.drain();job=self.job();key=job['payload']['assertion_id']
  feedback=KnowledgeReview(self.store).feedback(self.f.agent,self.scope,key,assertion_revision=1,kind='uncertain',reason='Synthetic actual feedback',operation_id='initial-feedback')
  task=Verification(self.store).claim(self.f.agent,self.scope);self.assertEqual(task['id'],feedback['verification_job_id'])
  self.assertIsNone(self.f.worker.queue.claim(self.f.agent,self.scope,kinds=['knowledge.verify'],job_id=job['id']))
  self.assertEqual(self.f.worker.queue.get(self.f.agent,self.scope,job['id'])['state'],'superseded')
 def test_initial_schedule_failure_rolls_back_dispatch_and_cursor(self):
  self.f.worker.dispatch(self.f.agent,self.scope);self.f.worker.extraction.run_one(self.f.agent,self.scope)
  before=list(self.store.db.iterdump())
  with patch('seraph_platform.initial_verification.enqueue',side_effect=RuntimeError('Synthetic initial queue failure')):
   with self.assertRaises(RuntimeError):self.f.worker.dispatch(self.f.agent,self.scope)
  self.assertEqual(list(self.store.db.iterdump()),before)
  self.f.worker.dispatch(self.f.agent,self.scope);self.assertEqual(len(self.jobs()),1)
 def test_manual_assertion_without_extraction_claim_is_not_initial_model_work(self):
  key=self.store.create_assertion(self.f.agent,self.scope,body=dict(text='Manual separate observation.'),source_id=self.f.source['source_id'],source_revision=1,operation_id='initial-manual')['assertion_id']
  with self.store.transaction():self.assertIsNone(enqueue(self.store,self.f.agent,self.scope,key))
  self.assertEqual(self.jobs(),[])
 def test_initial_schedule_requires_authorized_native_transaction(self):
  self.drain();key=self.job()['payload']['assertion_id']
  with self.assertRaises(PlatformError) as caught:enqueue(self.store,self.f.agent,self.scope,key)
  self.assertEqual(caught.exception.code,'INITIAL_REVIEW_CONTEXT')

 def test_report_is_only_a_proposal_until_privileged_adjudication(self):
  self.drain();api=Verification(self.store);task=api.claim(self.f.agent,self.scope);key=task['payload']['assertion_id']
  record=self.store.get_assertion(self.f.agent,self.scope,key)
  args=dict(outcome='verified',confidence=.9,evidence=record['evidence'],reason='Synthetic source inspection')
  proposed=api.report(self.f.agent,self.scope,task['id'],task['fencing_token'],**args)
  self.assertFalse(proposed['result']['applied']);self.assertEqual(self.store.db.execute('SELECT count(*) FROM review_revisions').fetchone()[0],0)
  adjudicate=api.claim(self.f.admin,self.scope,stage='adjudicate');self.assertEqual(adjudicate['id'],proposed['result']['adjudication_job_id'])
  done=api.report(self.f.admin,self.scope,adjudicate['id'],adjudicate['fencing_token'],apply_assessment=True,**args)
  self.assertTrue(done['result']['applied']);self.assertEqual(KnowledgeReview(self.store).get(self.f.agent,self.scope,key)['confidence'],.9)
  self.assertEqual(self.store.db.execute('SELECT count(*) FROM acceptances').fetchone()[0],0)
 def test_manual_acceptance_before_claim_cancels_initial_automatic_request(self):
  self.drain();job=self.job();key=job['payload']['assertion_id']
  self.store.accept(self.f.admin,self.scope,key,assertion_revision=1,expected_assertion_revision=1,expected_acceptance_revision=0,reason='Synthetic manual acceptance',operation_id='initial-manual-accept')
  self.assertIsNone(Verification(self.store).claim(self.f.agent,self.scope))
  self.assertEqual(self.f.worker.queue.get(self.f.agent,self.scope,job['id'])['state'],'superseded')
 def test_policy_pause_after_claim_rejects_late_report_without_partial_writes(self):
  self.drain();api=Verification(self.store);task=api.claim(self.f.agent,self.scope)
  record=self.store.get_assertion(self.f.agent,self.scope,task['payload']['assertion_id'])
  AutomationPolicy(self.store).configure(self.f.admin,self.scope,values=dict(DEFAULTS,auto_verify=False),expected_revision=0,reason='Synthetic in-flight pause',operation_id='initial-running-pause')
  tables=('review_revisions','acceptances','operations','outbox')
  before={t:list(self.store.db.execute('SELECT * FROM '+t)) for t in tables}
  self.assertFalse(api.context(self.f.agent,self.scope,task['id'])['task_versions_current'])
  result=api.report(self.f.agent,self.scope,task['id'],task['fencing_token'],outcome='verified',confidence=.9,evidence=record['evidence'],reason='Synthetic late report')
  self.assertEqual(result['state'],'superseded');self.assertIsNone(result['result'])
  self.assertEqual({t:list(self.store.db.execute('SELECT * FROM '+t)) for t in tables},before)

 def test_explicit_existing_policy_scan_can_schedule_after_reenable_without_guessing_score(self):
  policy=AutomationPolicy(self.store)
  policy.configure(self.f.admin,self.scope,values=dict(DEFAULTS,auto_verify=False),expected_revision=0,reason='Synthetic disable before import',operation_id='initial-scan-disable')
  self.drain();self.assertEqual(self.jobs(),[])
  policy.configure(self.f.admin,self.scope,values=dict(DEFAULTS),expected_revision=1,reason='Synthetic reenable',operation_id='initial-scan-enable')
  result=policy.evaluate(self.f.agent,self.scope);row=result['items'][0]
  self.assertEqual(row['action'],'initial_verify');self.assertIsNone(row['review']['confidence']);self.assertEqual(len(self.jobs()),1)
  policy.evaluate(self.f.agent,self.scope);self.assertEqual(len(self.jobs()),1)
 def test_task_listing_retains_initial_reason_and_closed_contract(self):
  from seraph_platform.tool_outputs import validate
  self.drain();value=Verification(self.store).list(self.f.agent,self.scope)
  self.assertEqual(value['items'][0]['trigger'],TRIGGER);validate('verification_list',value)

 def test_reopen_reuses_exact_initial_task_instead_of_resetting_attempts(self):
  from seraph_platform import PlatformStore
  self.drain();job=self.job()
  reopened=PlatformStore(self.store.path,clock=self.store.clock)
  try:
   with reopened.transaction():again=enqueue(reopened,self.f.agent,self.scope,job['payload']['assertion_id'])
   self.assertEqual(again['id'],job['id']);self.assertEqual(again['attempts'],job['attempts'])
  finally:reopened.close()
  self.assertEqual(len(self.jobs()),1)
