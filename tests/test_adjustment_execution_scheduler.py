"""Default worker performs native edits, with bounded scan and atomic event recovery."""
import unittest,json
from unittest.mock import patch
import test_adjustment_execution as fixtures
from seraph_platform import PlatformStore,PlatformError
from seraph_platform.adjustment_execution_scheduler import AdjustmentExecutionScheduler,SCAN,CONSUMER,EVENT
from seraph_platform.adjustment_execution_tasks import KIND
from seraph_platform.adjustment_tasks import AdjustmentTasks
from seraph_platform.adjustment_assessment_tasks import AdjustmentAssessmentTasks
from seraph_platform.knowledge_locks import KnowledgeLocks
from seraph_platform.worker import PipelineWorker

class ExecutionSchedulerTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.AdjustmentExecutionTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f;self.api=AdjustmentExecutionScheduler(self.f.store)
 def prepare(self,legacy=False,count=1):
  if not legacy:self.h.build(count=count);return
  native=self.f.store._event
  def old_producer(*args):
   if args[4]!=EVENT:native(*args)
  with patch.object(self.f.store,'_event',side_effect=old_producer):self.h.build(count=count)
 def second_assessment(self,run=True):
  f=self.f;tasks=AdjustmentTasks(f.store,transport=self.h.transport);source=self.h.source
  job=tasks.enqueue(f.agent,f.scope,entity_ids=self.h.entities[:1],assertion_ids=[],evidence_spans=[dict(source_id=source['source_id'],source_revision=1,start=0,end=21)],model_revision=1);self.assertEqual(tasks.run_one(f.agent,f.scope)['state'],'succeeded')
  assess=AdjustmentAssessmentTasks(f.store,transport=self.h.transport);queued=assess.enqueue(f.agent,f.scope,plan_job_id=job['id'])
  if run:self.assertEqual(assess.run_one(f.agent,f.scope)['state'],'succeeded')
  return assess,queued
 def jobs(self,kind=KIND):return self.f.store.db.execute('SELECT id,state,attempts FROM jobs WHERE scope_id=? AND kind=? ORDER BY id',(self.f.scope,kind)).fetchall()
 def dispatch(self,**kw):return self.api.dispatch(self.f.agent,self.f.scope,**kw)
 def test_completion_event_and_scan_deduplicate_one_actual_revision(self):
  self.prepare();f=self.f;self.assertEqual(f.store.db.execute('SELECT COUNT(*) FROM outbox WHERE event_type=?',(EVENT,)).fetchone()[0],1)
  self.dispatch();self.api.scan_one(f.agent,f.scope);self.assertEqual(len(self.jobs()),1)
  done=self.api.run_one(f.agent,f.scope);self.assertEqual(done['state'],'succeeded');self.assertTrue(done['knowledge_changed']);self.assertNotIn('This host runs',json.dumps(done));self.assertNotIn('result',done)
  self.dispatch();self.api.scan_one(f.agent,f.scope);self.assertEqual(self.api.run_one(f.agent,f.scope)['state'],'idle');self.assertEqual(f.store.get_entity(f.agent,f.scope,self.h.entities[0])['current_revision'],3);self.assertEqual(len(self.h.calls),2)
 def test_real_default_worker_auto_executes_saved_assessment_once(self):
  self.prepare();f=self.f
  class Transport:
   def language(self,*args,**kwargs):raise AssertionError('Existing planning and assessment should be reused')
   def embedding(self,config,*,texts):return [[1.,0.] for _ in texts]
  worker=PipelineWorker(f.store,transport=Transport(),refresh_resident_summary=False);result=worker.step(f.agent,f.scope)
  self.assertEqual(result['execution']['state'],'succeeded');self.assertTrue(result['execution']['knowledge_changed']);self.assertFalse(result['execution']['model_called']);self.assertEqual(f.store.get_entity(f.agent,f.scope,self.h.entities[0])['description'],'This host runs a service.')
  self.assertFalse(worker.step(f.agent,f.scope)['execution']['knowledge_changed']);self.assertEqual(f.store.get_entity(f.agent,f.scope,self.h.entities[0])['current_revision'],3);self.assertEqual(len(self.h.calls),2)
 def test_legacy_missing_completion_events_use_paginated_scan_and_reopen(self):
  self.prepare(legacy=True);self.second_assessment();f=self.f;self.dispatch();first=self.api.scan_one(f.agent,f.scope,limit=1);self.assertIsNotNone(first['result']['next_job_id'])
  other=PlatformStore(f.store.path,clock=f.clock)
  try:
   scheduler=AdjustmentExecutionScheduler(other);second=scheduler.scan_one(f.agent,f.scope,limit=1);self.assertEqual(second['state'],'succeeded');self.assertIsNone(second['result']['next_job_id'])
  finally:other.close()
  self.assertEqual(len(self.jobs()),2)
 def test_dispatch_failure_rolls_back_child_and_cursor(self):
  self.prepare();native=self.api._select
  def broken(*args):native(*args);raise RuntimeError('Synthetic event dispatch interruption')
  with patch.object(self.api,'_select',side_effect=broken),self.assertRaises(RuntimeError):self.dispatch()
  self.assertEqual(self.jobs(),[]);self.assertIsNone(self.f.store.db.execute('SELECT 1 FROM pipeline_cursors WHERE consumer=?',(CONSUMER,)).fetchone());self.dispatch();self.assertEqual(len(self.jobs()),1)
 def test_scan_failure_keeps_attempt_and_recovers_without_duplicate_children(self):
  self.prepare(legacy=True);self.dispatch();native=self.api._select;f=self.f
  def broken(*args):native(*args);raise RuntimeError('Synthetic scan after enqueue')
  with patch.object(self.api,'_select',side_effect=broken),self.assertRaises(RuntimeError):self.api.scan_one(f.agent,f.scope)
  self.assertEqual(self.jobs(),[]);root=self.jobs(SCAN)[0];self.assertEqual((root['state'],root['attempts']),('running',1));f.clock.now+=601
  done=self.api.scan_one(f.agent,f.scope);self.assertEqual((done['state'],done['attempts']),('succeeded',2));self.assertEqual(len(self.jobs()),1)
 def test_unlock_reassesses_existing_held_generation_and_does_not_repeat_edit(self):
  self.prepare();f=self.f;locks=KnowledgeLocks(f.store)
  locks.set(f.admin,f.scope,target_kind='entity',target_id=self.h.entities[0],locked=True,expected_revision=0,reason='Preserve content',operation_id='scheduler-execution-lock');self.dispatch();self.api.scan_one(f.agent,f.scope);self.assertFalse(self.api.run_one(f.agent,f.scope)['knowledge_changed'])
  locks.set(f.admin,f.scope,target_kind='entity',target_id=self.h.entities[0],locked=False,expected_revision=1,reason='Resume equivalent edits',operation_id='scheduler-execution-unlock');self.dispatch();self.api.scan_one(f.agent,f.scope);self.assertTrue(self.api.run_one(f.agent,f.scope)['knowledge_changed']);self.assertEqual(len(self.jobs()),2)
 def test_pending_scan_chain_coalesces_multiple_content_events(self):
  self.prepare(legacy=True);self.second_assessment();self.dispatch();first=self.api.scan_one(self.f.agent,self.f.scope,limit=1);child=first['result']['next_job_id'];self.assertIsNotNone(child)
  f=self.f;f.store.record_source(f.admin,f.scope,system='fixture',external_id='unrelated-event',content='A synthetic new observation.',operation_id='execution-new-scan-epoch')
  self.dispatch();self.assertEqual(len(self.jobs(SCAN)),2);self.assertEqual(self.jobs(SCAN)[0]['attempts']+self.jobs(SCAN)[1]['attempts'],1)
 def test_completion_event_failure_rolls_back_and_recovers_same_assessment(self):
  self.prepare();assess,queued=self.second_assessment(run=False);f=self.f;native=f.store._event
  def broken(*args):
   native(*args)
   if args[4]==EVENT:raise RuntimeError('Synthetic assessment completion interruption')
  with patch.object(f.store,'_event',side_effect=broken),self.assertRaises(RuntimeError):assess.run_one(f.agent,f.scope)
  saved=assess.get(f.agent,f.scope,queued['id']);self.assertEqual((saved['state'],saved['attempts']),('running',1));self.assertIsNone(saved['result']);f.clock.now+=601
  self.assertEqual(assess.run_one(f.agent,f.scope)['state'],'succeeded');self.assertEqual(f.store.db.execute('SELECT COUNT(*) FROM outbox WHERE event_type=? AND aggregate_id=?',(EVENT,queued['id'])).fetchone()[0],1)
 def test_processing_job_events_do_not_invalidate_trilium_document_watermark(self):
  from seraph_platform.trilium_mapping import TriliumMapping
  self.prepare();f=self.f;mapping=TriliumMapping(f.store);before=mapping.snapshot(f.admin,f.scope,self.h.entities[0])
  with f.store.transaction():f.store._event(f.scope,'job',self.h.key,1,EVENT,'synthetic-processing-event')
  self.assertEqual(mapping.snapshot(f.admin,f.scope,self.h.entities[0]),before)

 def test_new_planning_assessment_and_actual_edit_flow_in_one_default_worker_step(self):
  from seraph_platform.trust import EvidenceTrust
  self.prepare();f=self.f;entity=self.h.entities[0]
  f.store.revise_entity(f.admin,f.scope,entity,name='Host 0',description='A host runs a service.',expected_revision=2,reason='New independently reviewed baseline',operation_id='execution-worker-baseline')
  EvidenceTrust(f.store).identity_attest(f.admin,f.scope,entity,entity_revision=3,expected_attestation_revision=1,status='verified',namespace='execution-fixture',external_key='0',reason='Current baseline identity review',operation_id='execution-worker-identity')
  base=self.h.transport
  class Transport:
   def language(self,*args,**kwargs):return base.language(*args,**kwargs)
   def embedding(self,config,*,texts):return [[1.,0.] for _ in texts]
  worker=PipelineWorker(f.store,transport=Transport(),refresh_resident_summary=False);result=worker.step(f.agent,f.scope)
  self.assertEqual(result['adjustment']['state'],'succeeded');self.assertEqual(result['assessment']['state'],'succeeded');self.assertTrue(result['execution']['knowledge_changed']);self.assertEqual(len(self.h.calls),4)
  self.assertEqual(f.store.get_entity(f.agent,f.scope,entity)['current_revision'],4);self.assertEqual(f.store.db.execute('SELECT COUNT(*) FROM acceptances').fetchone()[0],0)
  self.assertFalse(worker.step(f.agent,f.scope)['execution']['knowledge_changed']);self.assertEqual(len(self.h.calls),4)
 def test_policy_change_and_permission_removal_do_not_bypass_scan_guards(self):
  from seraph_platform.automation import AutomationPolicy
  self.prepare();self.dispatch();f=self.f;root=self.jobs(SCAN)[0]['id']
  AutomationPolicy(f.store).configure(f.admin,f.scope,values=dict(auto_verify=True,verify_below=.7),expected_revision=0,reason='New verify threshold',operation_id='execution-scan-policy')
  self.assertEqual(self.api.scan_one(f.agent,f.scope)['state'],'idle');self.assertEqual(self.api.queue.get(f.agent,f.scope,root)['state'],'superseded')
  self.dispatch();self.assertGreater(len(self.jobs(SCAN)),1);f.store.set_grants(f.admin,f.agent.principal_id,f.scope,['read']);before=list(f.store.db.iterdump())
  with self.assertRaises(PlatformError):self.dispatch()
  with self.assertRaises(PlatformError):self.api.scan_one(f.agent,f.scope)
  self.assertEqual(list(f.store.db.iterdump()),before)
