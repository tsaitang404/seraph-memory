"""Default worker creates candidates without claiming independent verification."""
import unittest
from unittest.mock import patch
import test_adjustment_knowledge_tasks as fixtures
from seraph_platform.adjustment_execution_scheduler import AdjustmentExecutionScheduler,CONSUMER,context,references,scan_current
from seraph_platform.adjustment_knowledge_tasks import KIND
from seraph_platform.worker import PipelineWorker
from seraph_platform import PlatformError

class KnowledgeSchedulerTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.KnowledgeTaskTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f;self.api=AdjustmentExecutionScheduler(self.f.store)
 def jobs(self):return list(self.f.store.db.execute('SELECT id,state FROM jobs WHERE scope_id=? AND kind=?',(self.f.scope,KIND)))
 def test_event_and_scan_create_one_candidate_task_and_do_not_repeat_revision(self):
  self.api.dispatch(self.f.agent,self.f.scope);self.api.scan_one(self.f.agent,self.f.scope);self.assertEqual(len(self.jobs()),1);done=self.api.run_one(self.f.worker,self.f.scope);self.assertEqual(done['schema'],'seraph.adjustment-knowledge-worker-status/1');self.assertEqual(done['state'],'succeeded');self.assertTrue(done['candidate_creation_only']);self.assertTrue(done['candidate_revisions_created']);self.assertFalse(done['verification_completion_proven']);self.assertFalse(done['acceptance_changed']);self.assertFalse(done['model_called']);self.api.dispatch(self.f.agent,self.f.scope);self.api.scan_one(self.f.agent,self.f.scope);self.assertFalse(self.api.run_one(self.f.worker,self.f.scope)['knowledge_changed']);self.assertEqual(self.f.store.get_assertion(self.f.agent,self.f.scope,self.h.h.h.assertions[0])['current_revision'],2)
 def test_historical_assessment_is_caught_up_after_event_cursor(self):
  with self.f.store.transaction():
   end=self.f.store.db.execute('SELECT MAX(sequence) FROM outbox WHERE scope_id=?',(self.f.scope,)).fetchone()[0];self.f.store.db.execute('INSERT INTO pipeline_cursors VALUES (?,?,?)',(self.f.scope,CONSUMER,end))
  self.api.dispatch(self.f.agent,self.f.scope);self.assertEqual(self.jobs(),[]);self.api.scan_one(self.f.agent,self.f.scope);self.assertEqual(len(self.jobs()),1)
 def test_old_scan_recipe_without_candidate_workflow_is_not_current(self):
  from seraph_platform.core import digest
  from seraph_platform.adjustment_execution_tasks import recipe_digest as low
  from seraph_platform.adjustment_entity_tasks import recipe_digest as entity
  from seraph_platform.adjustment_composite_tasks import recipe_digest as composite
  c=context(self.f.store,self.f.scope)
  with self.f.store.transaction(read_only=True):
   value=dict(schema='seraph.adjustment-execution-scan/1',context=c,epoch=0,after='');self.assertTrue(scan_current(self.f.store,self.f.scope,value,references(c,self.f.scope)));old={**value,'context':{**c,'execution_recipe_digest':digest(dict(low_impact=low(),entity_metadata=entity(),composite=composite()))}};self.assertFalse(scan_current(self.f.store,self.f.scope,old,references(c,self.f.scope)))
 def test_default_pipeline_step_exposes_candidate_not_completed_verification(self):
  class Transport:
   def language(self,*a,**kw):raise AssertionError('Prepared parent should not need another language request')
   def embedding(self,config,*,texts):return [[1.,0.] for _ in texts]
  done=PipelineWorker(self.f.store,transport=Transport()).step(self.f.worker,self.f.scope);self.assertEqual(done['execution']['state'],'succeeded');self.assertTrue(done['execution']['candidate_creation_only']);self.assertFalse(done['execution']['verification_completion_proven']);self.assertFalse(done['execution']['acceptance_changed'])
 def test_bounded_candidate_preparation_error_is_a_safe_hold(self):
  with patch.object(self.api.knowledge_tasks,'enqueue',side_effect=PlatformError('ADJUSTMENT_INPUT_LIMIT','Synthetic private details')):value=self.api.dispatch(self.f.agent,self.f.scope)
  holds=[i for i in value['items'] if i.get('assessment_job_id')==self.h.h.key];self.assertEqual(holds[0]['state'],'held');self.assertEqual(holds[0]['reason'],'ADJUSTMENT_INPUT_LIMIT');self.assertNotIn('Synthetic private details',str(value));self.assertEqual(self.jobs(),[])
 def test_scan_page_failure_rolls_back_candidate_creation_but_keeps_prior_claim(self):
  with self.f.store.transaction():
   end=self.f.store.db.execute('SELECT MAX(sequence) FROM outbox WHERE scope_id=?',(self.f.scope,)).fetchone()[0];self.f.store.db.execute('INSERT INTO pipeline_cursors VALUES (?,?,?)',(self.f.scope,CONSUMER,end))
  self.api.dispatch(self.f.agent,self.f.scope);native=self.api.queue.complete;snapshots=[]
  def broken(*a,**kw):
   snapshots.append(list(self.f.store.db.iterdump()))
   def effect():kw['effect']();raise RuntimeError('Synthetic page failure')
   return native(*a,**{**kw,'effect':effect})
  with patch.object(self.api.queue,'complete',side_effect=broken),self.assertRaises(RuntimeError):self.api.scan_one(self.f.agent,self.f.scope)
  self.assertEqual(self.jobs(),[]);self.assertEqual(len(snapshots),1);self.assertTrue(snapshots[0]==list(self.f.store.db.iterdump()))

 def replace_fixture(self,**options):
  from seraph_platform.adjustment_knowledge_tasks import AdjustmentKnowledgeTasks
  self.h=fixtures.KnowledgeTaskTests();self.h.setUp();self.addCleanup(self.h.doCleanups)
  # A separate native fixture keeps the earlier original task history intact.
  import test_adjustment_knowledge_preparation as preparation
  c=preparation.KnowledgePreparationTests();c.setUp();self.addCleanup(c.doCleanups);c.build(**options);self.h.h=c;self.h.f=c.f;self.f=c.f;self.h.api=AdjustmentKnowledgeTasks(self.f.store);self.api=AdjustmentExecutionScheduler(self.f.store)
 def test_knowledge_switch_does_not_enable_disabled_entity_metadata_workflow(self):
  self.replace_fixture(change={},entity_patch={'name':'Unapproved automatic name'});self.api.dispatch(self.f.agent,self.f.scope);self.assertEqual(self.jobs(),[]);self.assertEqual(self.f.store.db.execute("SELECT count(*) FROM jobs WHERE kind='knowledge.adjust-entity'").fetchone()[0],0);self.assertFalse(self.api.run_one(self.f.worker,self.f.scope)['knowledge_changed'])
 def test_mixed_entity_assertion_batch_is_held_whole_until_supported(self):
  self.replace_fixture(entity_patch={'description':'This host runs a service.'});old=self.f.store.get_entity(self.f.agent,self.f.scope,self.h.h.h.entities[0]);self.api.dispatch(self.f.agent,self.f.scope);self.assertEqual(len(self.jobs()),1);done=self.api.run_one(self.f.worker,self.f.scope);self.assertFalse(done['candidate_revisions_created']);self.assertFalse(done['knowledge_changed']);self.assertEqual(old,self.f.store.get_entity(self.f.agent,self.f.scope,self.h.h.h.entities[0]));self.assertEqual(self.f.store.get_assertion(self.f.agent,self.f.scope,self.h.h.h.assertions[0])['current_revision'],1)
 def test_disabled_knowledge_revision_does_not_route_to_new_task(self):
  self.replace_fixture(enabled=False);self.api.dispatch(self.f.agent,self.f.scope);self.assertEqual(self.jobs(),[]);self.assertFalse(self.api.run_one(self.f.worker,self.f.scope)['knowledge_changed'])
 def test_old_low_task_is_not_reinterpreted_as_new_candidate_creation(self):
  old=self.api.tasks.enqueue(self.f.agent,self.f.scope,assessment_job_id=self.h.h.key);self.api.dispatch(self.f.agent,self.f.scope);self.assertEqual(len(self.jobs()),1);self.assertTrue(self.api.run_one(self.f.worker,self.f.scope)['candidate_revisions_created']);self.assertFalse(self.api.run_one(self.f.worker,self.f.scope)['knowledge_changed']);self.assertEqual(self.api.tasks.get(self.f.agent,self.f.scope,old['id'])['state'],'superseded')
