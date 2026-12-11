"""Automatic proposal assessment through events, catch-up, transactions and worker."""
import json,unittest
from unittest.mock import patch
import test_adjustment_assessment_tasks as fixtures
from seraph_platform import PlatformError,PlatformStore
from seraph_platform.adjustment_assessment_scheduler import AdjustmentAssessmentScheduler,CONSUMER,SCAN,EVENT
from seraph_platform.adjustment_assessment_tasks import KIND
from seraph_platform.adjustment_tasks import KIND as PLAN_KIND
from seraph_platform.adjustment_policy import AdjustmentPolicy,DEFAULTS
from seraph_platform.worker import PipelineWorker

class AssessmentSchedulerTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.AssessmentTaskTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f;self.api=AdjustmentAssessmentScheduler(self.f.store,transport=self.h.h.api.transport)
 def dispatch(self,**kw):return self.api.dispatch(self.f.agent,self.f.scope,**kw)
 def jobs(self,kind=KIND):return self.f.store.db.execute('SELECT id,state,attempts FROM jobs WHERE scope_id=? AND kind=? ORDER BY id',(self.f.scope,kind)).fetchall()
 def legacy_plan(self,name,*,eventful=False):
  f=self.f;tasks=self.h.h.h.h.api
  entity=f.store.create_entity(f.admin,f.scope,namespace='assessment-fixture',external_key=name,type_key='host',name='Host',operation_id='assessment-history-entity-'+name)['entity_id']
  job=tasks.enqueue(f.agent,f.scope,entity_ids=[entity],assertion_ids=[],evidence_spans=[dict(source_id=self.h.h.h.h.h.source['source_id'],source_revision=1,start=0,end=21)],model_revision=1)
  if eventful:return tasks.run_one(f.agent,f.scope)['id']
  lease=tasks.queue.claim(f.agent,f.scope,kinds=[PLAN_KIND],job_id=job['id'])
  result=tasks.planner._plan(f.agent,f.scope,**job['payload']['arguments'],_expected_digest=job['payload']['snapshot_digest'],_skill=job['payload']['skill'])
  return tasks.queue.complete(f.agent,f.scope,job['id'],lease['fencing_token'],result=result)['id']
 def test_completion_event_dispatch_deduplicates_scan_and_stays_out_of_status(self):
  key=self.h.h.key;events=self.f.store.db.execute('SELECT * FROM outbox WHERE event_type=?',(EVENT,)).fetchall();self.assertEqual(len(events),1);self.assertEqual(events[0]['aggregate_id'],key)
  result=self.dispatch();self.assertTrue(any(i['state']=='task' for i in result['items']));self.api.scan_one(self.f.agent,self.f.scope)
  self.assertEqual(len(self.jobs()),1);done=self.api.run_one(self.f.agent,self.f.scope);self.assertEqual(done['state'],'succeeded');self.assertTrue(done['assessment_saved']);self.assertNotIn('reason',done);self.assertNotIn('A host runs',json.dumps(done))
  self.dispatch();self.assertEqual(self.api.run_one(self.f.agent,self.f.scope)['state'],'idle');self.assertEqual(len(self.h.h.calls),1)
 def test_historical_plans_without_events_are_paginated_and_reopen(self):
  keys=[self.legacy_plan('one'),self.legacy_plan('two')];self.dispatch();first=self.api.scan_one(self.f.agent,self.f.scope,limit=1)
  self.assertIsNotNone(first['result']['next_job_id']);f=self.f;other=PlatformStore(f.store.path,clock=f.clock)
  try:
   api=AdjustmentAssessmentScheduler(other,transport=self.h.h.api.transport)
   while api.scan_one(f.agent,f.scope,limit=1)['state']!='idle':pass
  finally:other.close()
  bindings={json.loads(r[0])['binding']['job_id'] for r in f.store.db.execute('SELECT payload_json FROM jobs WHERE kind=?',(KIND,))}
  self.assertTrue(set(keys).issubset(bindings));self.assertEqual(len(self.jobs()),3);self.assertEqual(self.h.h.calls,[])
 def test_dispatch_failure_rolls_back_child_and_cursor(self):
  native=self.api._select
  def broken(*args):native(*args);raise RuntimeError('Synthetic transaction interruption')
  with patch.object(self.api,'_select',side_effect=broken),self.assertRaises(RuntimeError):self.dispatch()
  self.assertEqual(self.jobs(),[]);self.assertIsNone(self.f.store.db.execute('SELECT last_sequence FROM pipeline_cursors WHERE consumer=?',(CONSUMER,)).fetchone())
  self.dispatch();self.assertEqual(len(self.jobs()),1)
 def test_scan_failure_retains_attempt_but_rolls_back_children(self):
  self.legacy_plan('scan-recovery');self.dispatch();f=self.f;before={r['id'] for r in self.jobs()};native=self.api._select
  def broken(*args):native(*args);raise RuntimeError('Synthetic interruption after enqueue')
  with patch.object(self.api,'_select',side_effect=broken),self.assertRaises(RuntimeError):self.api.scan_one(f.agent,f.scope)
  root=self.jobs(SCAN)[0];self.assertEqual((root['state'],root['attempts']),('running',1));self.assertEqual({r['id'] for r in self.jobs()},before)
  f.clock.now+=601;done=self.api.scan_one(f.agent,f.scope);self.assertEqual((done['state'],done['attempts']),('succeeded',2));self.assertEqual(len(self.jobs()),2)
 def test_disabled_and_reenabled_policy_does_not_revive_stale_old_plan(self):
  f=self.f;policy=AdjustmentPolicy(f.store)
  policy.configure(f.admin,f.scope,values=dict(DEFAULTS,enabled=False),expected_revision=0,reason='Suspend automatic planning',operation_id='assess-scheduler-off')
  self.assertFalse(self.dispatch()['enabled']);self.assertEqual(self.jobs(),[])
  policy.configure(f.admin,f.scope,values=dict(DEFAULTS,enabled=True),expected_revision=1,reason='Resume automatic planning',operation_id='assess-scheduler-on')
  self.dispatch();scan=self.api.scan_one(f.agent,f.scope);self.assertEqual(scan['state'],'succeeded');self.assertEqual(self.jobs(),[]);self.assertEqual(scan['result']['items'][0]['state'],'held')
 def test_unbound_scan_and_read_only_caller_rejected(self):
  f=self.f;job=self.api.queue.enqueue(f.agent,f.scope,kind=SCAN,dedupe_key='unbound-assessment-scan',payload={},input_versions=[]);self.assertEqual(job['state'],'superseded')
  f.store.set_grants(f.admin,f.agent.principal_id,f.scope,['read']);before=list(f.store.db.iterdump())
  with self.assertRaises(PlatformError):self.dispatch()
  with self.assertRaises(PlatformError):self.api.scan_one(f.agent,f.scope)
  self.assertEqual(list(f.store.db.iterdump()),before)
 def test_real_worker_automatically_assesses_saved_plan_without_knowledge_change(self):
  f=self.f;base=self.h.h.api.transport
  class Transport:
   def language(self,*args,**kwargs):return base.language(*args,**kwargs)
   def embedding(self,config,*,texts):return [[1.,0.] for _ in texts]
  worker=PipelineWorker(f.store,transport=Transport(),refresh_resident_summary=False)
  before=[tuple(r) for r in f.store.db.execute('SELECT * FROM entity_revisions')];result=worker.step(f.agent,f.scope)
  self.assertEqual(result['assessment']['state'],'succeeded');self.assertFalse(result['assessment']['automatic_write_authorized']);self.assertEqual(len(self.h.h.calls),1)
  self.assertEqual([tuple(r) for r in f.store.db.execute('SELECT * FROM entity_revisions')],before);self.assertEqual(f.store.db.execute('SELECT COUNT(*) FROM acceptances').fetchone()[0],0)
  self.assertEqual(worker.step(f.agent,f.scope)['assessment']['state'],'idle');self.assertEqual(len(self.h.h.calls),1)

 def test_completion_event_failure_rolls_back_result_and_recovers_same_job(self):
  f=self.f;native=f.store._event
  def broken(*args):
   native(*args)
   if args[4]==EVENT:raise RuntimeError('Synthetic completion event interruption')
  with patch.object(f.store,'_event',side_effect=broken),self.assertRaises(RuntimeError):self.legacy_plan('atomic-event',eventful=True)
  pending=f.store.db.execute("SELECT id,state,attempts,result_json FROM jobs WHERE kind=? AND state='running'",(PLAN_KIND,)).fetchone()
  self.assertEqual((pending['state'],pending['attempts']),('running',1));self.assertIsNone(pending['result_json']);self.assertEqual(f.store.db.execute('SELECT COUNT(*) FROM outbox WHERE event_type=?',(EVENT,)).fetchone()[0],1)
  f.clock.now+=601;done=self.h.h.h.h.api.run_one(f.agent,f.scope)
  self.assertEqual(done['id'],pending['id']);self.assertEqual((done['state'],done['attempts']),('succeeded',2));self.assertEqual(f.store.db.execute('SELECT COUNT(*) FROM outbox WHERE event_type=? AND aggregate_id=?',(EVENT,pending['id'])).fetchone()[0],1)
 def test_unsupported_historical_plan_is_held_without_hiding_other_results(self):
  f=self.f;queue=self.api.queue;legacy=queue.enqueue(f.agent,f.scope,kind=PLAN_KIND,dedupe_key='historical-unsupported-plan',payload={'schema':'seraph.adjustment-task/1'},input_versions=[])
  # Unsupported native planning input is deliberately superseded, never adopted.
  self.assertEqual(legacy['state'],'superseded');self.dispatch();scan=self.api.scan_one(f.agent,f.scope)
  self.assertEqual(scan['state'],'succeeded');self.assertEqual(len(self.jobs()),1);self.assertEqual(self.h.h.calls,[])

 def test_scan_binds_exact_assessment_recipe_and_rejects_old_format(self):
  from seraph_platform.adjustment_assessment_tasks import recipe_digest
  from seraph_platform.adjustment_assessment_scheduler import scan_current
  self.dispatch();f=self.f;root=self.api.queue.get(f.agent,f.scope,self.jobs(SCAN)[0]['id'])
  self.assertEqual(root['payload']['assessment_recipe_digest'],recipe_digest());self.assertTrue(scan_current(f.store,f.scope,root['payload'],root['input_versions']))
  for payload in (dict(root['payload'],schema='seraph.adjustment-assessment-scan/1'),dict(root['payload'],assessment_recipe_digest='0'*64)):
   self.assertFalse(scan_current(f.store,f.scope,payload,root['input_versions']))
   old=self.api.queue.enqueue(f.agent,f.scope,kind=SCAN,dedupe_key='old-meaning-scan:'+payload['schema']+payload['assessment_recipe_digest'],payload=payload,input_versions=root['input_versions'])
   self.assertEqual(old['state'],'superseded')
  self.assertEqual(self.api.scan_one(f.agent,f.scope)['state'],'succeeded')
