"""The existing default pipeline dispatches one fenced composite batch."""
import unittest
from unittest.mock import patch
import test_adjustment_composite_tasks as fixtures
from seraph_platform.adjustment_composite_tasks import KIND
from seraph_platform.adjustment_execution_scheduler import AdjustmentExecutionScheduler,CONSUMER,context,scan_current,references
from seraph_platform.adjustment_policy import AdjustmentPolicy,DEFAULTS,HIGH_IMPACT_DEFAULTS
from seraph_platform.worker import PipelineWorker
from seraph_platform import PlatformError

class CompositeSchedulerTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.CompositeTaskTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f;self.api=AdjustmentExecutionScheduler(self.f.store)
 def jobs(self):return list(self.f.store.db.execute('SELECT id,state FROM jobs WHERE scope_id=? AND kind=? ORDER BY id',(self.f.scope,KIND)))
 def test_event_dispatch_and_catchup_share_one_task_and_native_batch(self):
  self.api.dispatch(self.f.agent,self.f.scope);self.api.scan_one(self.f.agent,self.f.scope);self.assertEqual(len(self.jobs()),1);done=self.api.run_one(self.f.worker,self.f.scope);self.assertEqual(done['schema'],'seraph.adjustment-composite-worker-status/1');self.assertEqual(done['state'],'succeeded');self.assertTrue(all(done[k] for k in ('knowledge_changed','labels_changed','aliases_changed')));self.api.dispatch(self.f.agent,self.f.scope);self.api.scan_one(self.f.agent,self.f.scope);self.assertFalse(self.api.run_one(self.f.worker,self.f.scope)['knowledge_changed']);self.assertEqual(self.f.store.get_entity(self.f.agent,self.f.scope,self.h.h.entity)['current_revision'],4)
 def test_historical_parent_is_discovered_after_old_event_cursor(self):
  with self.f.store.transaction():
   end=self.f.store.db.execute('SELECT MAX(sequence) FROM outbox WHERE scope_id=?',(self.f.scope,)).fetchone()[0];self.f.store.db.execute('INSERT INTO pipeline_cursors VALUES (?,?,?)',(self.f.scope,CONSUMER,end))
  self.api.dispatch(self.f.agent,self.f.scope);self.assertEqual(self.jobs(),[]);self.api.scan_one(self.f.agent,self.f.scope);self.assertEqual(len(self.jobs()),1)
 def test_scan_recipe_binds_composite_without_reusing_older_scan_context(self):
  from seraph_platform.core import digest
  from seraph_platform.adjustment_execution_tasks import recipe_digest as low_recipe
  from seraph_platform.adjustment_entity_tasks import recipe_digest as entity_recipe
  c=context(self.f.store,self.f.scope)
  with self.f.store.transaction(read_only=True):
   payload=dict(schema='seraph.adjustment-execution-scan/1',context=c,epoch=0,after='');self.assertTrue(scan_current(self.f.store,self.f.scope,payload,references(c,self.f.scope)));old={**payload,'context':{**c,'execution_recipe_digest':digest(dict(low_impact=low_recipe(),entity_metadata=entity_recipe()))}};self.assertFalse(scan_current(self.f.store,self.f.scope,old,references(c,self.f.scope)))
 def test_default_pipeline_step_executes_all_fields_with_no_language_requests(self):
  class Transport:
   def language(self,*args,**kwargs):raise AssertionError('No extra language request')
   def embedding(self,config,*,texts):return [[1.,0.] for _ in texts]
  done=PipelineWorker(self.f.store,transport=Transport()).step(self.f.worker,self.f.scope);self.assertEqual(done['execution']['state'],'succeeded');self.assertTrue(all(done['execution'][k] for k in ('knowledge_changed','labels_changed','aliases_changed')))
 def test_scan_completion_failure_rolls_back_child_creation(self):
  with self.f.store.transaction():
   end=self.f.store.db.execute('SELECT MAX(sequence) FROM outbox WHERE scope_id=?',(self.f.scope,)).fetchone()[0];self.f.store.db.execute('INSERT INTO pipeline_cursors VALUES (?,?,?)',(self.f.scope,CONSUMER,end))
  self.api.dispatch(self.f.agent,self.f.scope);self.assertEqual(self.jobs(),[]);native=self.api.queue.complete;snapshots=[]
  def broken(*a,**kw):
   snapshots.append(list(self.f.store.db.iterdump()))
   def effect():kw['effect']();raise RuntimeError('Synthetic page failure')
   return native(*a,**{**kw,'effect':effect})
  with patch.object(self.api.queue,'complete',side_effect=broken),self.assertRaises(RuntimeError):self.api.scan_one(self.f.agent,self.f.scope)
  # The earlier durable lease claim remains; page effects, child creation and
  # the scan receipt all roll back to the exact pre-effect database state.
  self.assertEqual(self.jobs(),[]);self.assertEqual(len(snapshots),1);self.assertTrue(snapshots[0]==list(self.f.store.db.iterdump()))
 def test_bounded_preparation_failure_is_a_safe_hold(self):
  with patch.object(self.api.composite_tasks,'enqueue',side_effect=PlatformError('ADJUSTMENT_INPUT_LIMIT','Synthetic private detail')):value=self.api.dispatch(self.f.agent,self.f.scope)
  holds=[i for i in value['items'] if i.get('assessment_job_id')==self.h.h.key];self.assertEqual(holds[0]['state'],'held');self.assertEqual(holds[0]['reason'],'ADJUSTMENT_INPUT_LIMIT');self.assertNotIn('Synthetic private detail',str(value));self.assertEqual(self.jobs(),[])

 def test_old_low_and_entity_jobs_are_not_adopted_as_composite_effects(self):
  old_low=self.api.tasks.enqueue(self.f.agent,self.f.scope,assessment_job_id=self.h.h.key);old_high=self.api.entity_tasks.enqueue(self.f.agent,self.f.scope,assessment_job_id=self.h.h.key);self.api.dispatch(self.f.agent,self.f.scope);self.assertEqual(len(self.jobs()),1);done=self.api.run_one(self.f.worker,self.f.scope);self.assertEqual(done['schema'],'seraph.adjustment-composite-worker-status/1');self.assertTrue(done['knowledge_changed']);self.assertFalse(self.api.run_one(self.f.worker,self.f.scope)['knowledge_changed']);self.assertEqual(self.api.tasks.get(self.f.agent,self.f.scope,old_low['id'])['state'],'superseded');self.assertEqual(self.api.entity_tasks.get(self.f.agent,self.f.scope,old_high['id'])['state'],'superseded')
