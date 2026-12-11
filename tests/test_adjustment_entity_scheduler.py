"""Default dispatch and historical scan select the separate native metadata task."""
import unittest
from unittest.mock import patch
import test_adjustment_entity_tasks as fixtures
from seraph_platform.adjustment_execution_scheduler import AdjustmentExecutionScheduler,CONSUMER
from seraph_platform.adjustment_entity_tasks import KIND
from seraph_platform.worker import PipelineWorker
from seraph_platform import PlatformStore

class EntitySchedulerTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.EntityTaskTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f;self.api=AdjustmentExecutionScheduler(self.f.store)
 def jobs(self):return self.f.store.db.execute('SELECT id,state FROM jobs WHERE scope_id=? AND kind=? ORDER BY id',(self.f.scope,KIND)).fetchall()
 def test_completion_dispatch_and_scan_reuse_one_entity_job(self):
  f=self.f;self.api.dispatch(f.agent,f.scope);self.api.scan_one(f.agent,f.scope);self.assertEqual(len(self.jobs()),1);done=self.api.run_one(f.worker,f.scope);self.assertEqual(done['state'],'succeeded');self.assertTrue(done['knowledge_changed']);self.assertEqual(done['schema'],'seraph.adjustment-entity-worker-status/1');self.assertFalse(done['model_called']);self.assertEqual(self.api.run_one(f.worker,f.scope)['state'],'idle')
 def test_historical_assessment_is_caught_up_when_event_cursor_has_advanced(self):
  f=self.f
  with f.store.transaction():
   end=f.store.db.execute('SELECT MAX(sequence) FROM outbox WHERE scope_id=?',(f.scope,)).fetchone()[0];f.store.db.execute('INSERT INTO pipeline_cursors VALUES (?,?,?)',(f.scope,CONSUMER,end))
  self.api.dispatch(f.agent,f.scope);self.assertEqual(self.jobs(),[]);self.api.scan_one(f.agent,f.scope);self.assertEqual(len(self.jobs()),1)
 def test_real_default_pipeline_executes_metadata_without_more_language_calls(self):
  f=self.f;calls=list(self.h.h.h.h.calls);language=self.h.h.h.h.transport
  class Transport:
   def language(self,*args,**kwargs):return language.language(*args,**kwargs)
   def embedding(self,config,*,texts):return [[1.,0.] for _ in texts]
  worker=PipelineWorker(f.store,transport=Transport());result=worker.step(f.worker,f.scope);self.assertEqual(result['execution']['state'],'succeeded');self.assertTrue(result['execution']['knowledge_changed']);self.assertEqual(f.store.get_entity(f.agent,f.scope,self.h.h.h.h.entities[0])['name'],'Renamed host');self.assertEqual(self.h.h.h.h.calls,calls)
 def test_scan_and_child_creation_rollback_together_on_completion_error(self):
  f=self.f
  with f.store.transaction():
   end=f.store.db.execute('SELECT MAX(sequence) FROM outbox WHERE scope_id=?',(f.scope,)).fetchone()[0];f.store.db.execute('INSERT INTO pipeline_cursors VALUES (?,?,?)',(f.scope,CONSUMER,end))
  self.api.dispatch(f.agent,f.scope);native=self.api.queue.complete
  def broken(*a,**kw):
   def effect():kw['effect']();raise RuntimeError('synthetic scan page failure')
   return native(*a,**{**kw,'effect':effect})
  with patch.object(self.api.queue,'complete',side_effect=broken):
   with self.assertRaises(RuntimeError):self.api.scan_one(f.agent,f.scope)
  self.assertEqual(self.jobs(),[])
 def test_disabled_high_policy_does_not_route_or_modify_old_assessment(self):
  from seraph_platform.adjustment_policy import AdjustmentPolicy,DEFAULTS,HIGH_IMPACT_DEFAULTS
  f=self.f;AdjustmentPolicy(f.store).configure(f.admin,f.scope,values=dict(DEFAULTS,high_impact=dict(HIGH_IMPACT_DEFAULTS)),expected_revision=1,reason='Disable high actions',operation_id='disable-high-scheduler');self.api.dispatch(f.agent,f.scope);self.api.scan_one(f.agent,f.scope);self.assertEqual(self.jobs(),[]);self.assertFalse(self.api.run_one(f.worker,f.scope)['knowledge_changed']);self.assertEqual(f.store.get_entity(f.agent,f.scope,self.h.h.h.h.entities[0])['current_revision'],2)
 def test_second_dispatch_does_not_create_another_native_revision(self):
  f=self.f;self.api.dispatch(f.agent,f.scope);self.api.scan_one(f.agent,f.scope);self.assertTrue(self.api.run_one(f.worker,f.scope)['knowledge_changed']);self.api.dispatch(f.agent,f.scope);self.api.scan_one(f.agent,f.scope);self.assertFalse(self.api.run_one(f.worker,f.scope)['knowledge_changed']);self.assertEqual(f.store.get_entity(f.agent,f.scope,self.h.h.h.h.entities[0])['current_revision'],3)
 def test_scan_root_context_binds_both_native_execution_recipes(self):
  from seraph_platform.adjustment_execution_scheduler import context,scan_current,references
  f=self.f;value=context(f.store,f.scope)
  with f.store.transaction(read_only=True):
   payload=dict(schema='seraph.adjustment-execution-scan/1',context=value,epoch=0,after='');self.assertTrue(scan_current(f.store,f.scope,payload,references(value,f.scope)))
   old={**payload,'context':{**value,'execution_recipe_digest':'0'*64}};self.assertFalse(scan_current(f.store,f.scope,old,references(value,f.scope)))

 def test_bounded_high_preparation_failure_is_reported_as_metadata_hold(self):
  from seraph_platform import PlatformError
  f=self.f
  with patch.object(self.api.entity_tasks,'enqueue',side_effect=PlatformError('ADJUSTMENT_INPUT_LIMIT','synthetic private diagnostic')):
   value=self.api.dispatch(f.agent,f.scope)
  holds=[i for i in value['items'] if i.get('assessment_job_id')==self.h.h.h.h.key];self.assertEqual(holds[0]['state'],'held');self.assertEqual(holds[0]['reason'],'ADJUSTMENT_INPUT_LIMIT');self.assertNotIn('synthetic private diagnostic',str(value));self.assertEqual(self.jobs(),[])

class EntityNoChangeSchedulerTests(unittest.TestCase):
 def setUp(self):
  import test_adjustment_entity_execution
  self.h=test_adjustment_entity_execution.EntityExecutionTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f;self.api=AdjustmentExecutionScheduler(self.f.store)
 def high_jobs(self):return list(self.f.store.db.execute('SELECT id FROM jobs WHERE scope_id=? AND kind=?',(self.f.scope,KIND)))
 def test_empty_assertion_patches_route_combined_metadata_once(self):
  self.h.two_fields(no_change=True);self.api.dispatch(self.f.agent,self.f.scope);self.api.scan_one(self.f.agent,self.f.scope);self.assertEqual(len(self.high_jobs()),1)
  before=[tuple(r) for r in self.f.store.db.execute('SELECT * FROM assertions')];done=self.api.run_one(self.f.worker,self.f.scope);self.assertEqual(done['state'],'succeeded');self.assertTrue(done['knowledge_changed']);entity=self.f.store.get_entity(self.f.agent,self.f.scope,self.h.h.h.entities[0]);self.assertEqual((entity['name'],entity['type_key'],entity['current_revision']),('Renamed host','server',4));self.assertEqual(before,[tuple(r) for r in self.f.store.db.execute('SELECT * FROM assertions')]);self.assertFalse(self.api.run_one(self.f.worker,self.f.scope)['knowledge_changed'])
 def test_all_empty_patches_stay_low_impact_without_revisions(self):
  self.h.two_fields(no_change=True,metadata_patch={});before=[tuple(r) for r in self.f.store.db.execute('SELECT * FROM entities')];self.api.dispatch(self.f.agent,self.f.scope);self.api.scan_one(self.f.agent,self.f.scope);self.assertEqual(self.high_jobs(),[]);self.assertFalse(self.api.run_one(self.f.worker,self.f.scope)['knowledge_changed']);self.assertEqual(before,[tuple(r) for r in self.f.store.db.execute('SELECT * FROM entities')])
 def test_supported_mixed_patch_routes_to_atomic_composite_not_old_entity_task(self):
  self.h.two_fields(no_change=True,metadata_patch={'name':'Renamed host','description':'This host runs a service.'});self.api.dispatch(self.f.agent,self.f.scope);self.api.scan_one(self.f.agent,self.f.scope);self.assertEqual(self.high_jobs(),[]);done=self.api.run_one(self.f.worker,self.f.scope);self.assertTrue(done['knowledge_changed']);self.assertEqual(done['schema'],'seraph.adjustment-composite-worker-status/1');entity=self.f.store.get_entity(self.f.agent,self.f.scope,self.h.h.h.entities[0]);self.assertEqual((entity['name'],entity['description'],entity['current_revision']),('Renamed host','This host runs a service.',3))
