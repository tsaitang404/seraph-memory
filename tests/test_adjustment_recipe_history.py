"""Frozen old planning prompt remains readable; new shape instructions use v7."""
import unittest
from unittest.mock import patch
from contextlib import ExitStack
import test_adjustment_tasks as fixtures
from seraph_platform.adjustment_proposals import INSTRUCTIONS,LEGACY_INSTRUCTIONS
from seraph_platform.adjustment_tasks import SCHEMA,history_instructions,history_recipe_digest
from seraph_platform.adjustment_views import AdjustmentViews
from seraph_platform.tool_outputs import validate

class AdjustmentRecipeHistoryTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.AdjustmentTaskTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f;self.views=AdjustmentViews(self.f.store)
 def legacy(self,complete=True):
  with ExitStack() as stack:
   for name,value in [('seraph_platform.adjustment_tasks.SCHEMA','seraph.adjustment-task/6'),('seraph_platform.adjustment_tasks.RECIPE','native-adjustment-planning-v6'),('seraph_platform.adjustment_tasks.INSTRUCTIONS',LEGACY_INSTRUCTIONS),('seraph_platform.adjustment_planner.INSTRUCTIONS',LEGACY_INSTRUCTIONS)]:stack.enter_context(patch(name,value))
   job=self.h.enqueue()
   if complete:self.assertEqual(self.h.process()['state'],'succeeded')
  return job
 def test_old_completed_v6_reconstructs_original_prompt_and_alias_context_read_only(self):
  job=self.legacy();before=list(self.f.store.db.iterdump());value=self.views.get(self.f.agent,self.f.scope,job['id']);validate('adjustment_task_get',value,arguments=dict(scope_id=self.f.scope,job_id=job['id']))
  self.assertEqual(value['task']['format'],'seraph.adjustment-task/6');self.assertEqual(value['plan_state'],'available');self.assertEqual(value['current_inputs']['state'],'stale');self.assertFalse(value['automatic_write_authorized']);self.assertEqual(before,list(self.f.store.db.iterdump()))
 def test_pending_v6_is_not_reinterpreted_or_executed_with_v7(self):
  job=self.legacy(complete=False);calls=len(self.h.h.calls);self.assertEqual(self.h.process(),dict(state='idle'));saved=self.h.api.get(self.f.agent,self.f.scope,job['id']);self.assertEqual(saved['state'],'superseded');self.assertEqual(calls,len(self.h.h.calls))
  view=self.views.get(self.f.agent,self.f.scope,job['id']);self.assertEqual(view['plan_state'],'not_saved');self.assertEqual(view['current_inputs']['state'],'stale')
 def test_new_requests_use_separate_v7_recipe_and_shape_prompt(self):
  old=self.legacy();new=self.h.enqueue();self.assertNotEqual(old['id'],new['id']);self.assertEqual(new['payload']['schema'],'seraph.adjustment-task/7');self.assertNotEqual(old['payload']['recipe_digest'],new['payload']['recipe_digest']);self.assertEqual(self.h.process()['state'],'succeeded');self.assertEqual(self.views.get(self.f.agent,self.f.scope,new['id'])['plan_state'],'available')
 def test_legacy_instructions_are_explicitly_frozen_for_all_supported_old_shapes(self):
  for version in (4,5,6):
   schema=f'seraph.adjustment-task/{version}';self.assertEqual(history_instructions(schema),LEGACY_INSTRUCTIONS);self.assertNotEqual(history_recipe_digest(schema),history_recipe_digest(SCHEMA))
  self.assertNotIn('Never supply both object fields',LEGACY_INSTRUCTIONS);self.assertIn('Never supply both object fields',INSTRUCTIONS)
 def test_frozen_legacy_prompt_has_stable_original_digest(self):
  import hashlib
  self.assertEqual(hashlib.sha256(LEGACY_INSTRUCTIONS.encode()).hexdigest(),'d508c7d4a5470587a14412c85740c63efe2d219011462abea455c027d4f4da3a')
 def test_serialized_v4_v5_history_reconstructs_original_metadata_and_prompt(self):
  import copy
  from seraph_platform.core import digest,encode
  from seraph_platform.adjustment_tasks import KIND,versions
  for version in (4,5):
   case=AdjustmentRecipeHistoryTests();case.setUp();self.addCleanup(case.doCleanups);f=case.f;job=case.legacy();p=copy.deepcopy(job['payload']);saved=case.h.api.get(f.agent,f.scope,job['id'])['result']
   args=p['arguments'];context,_=case.h.api.planner._snapshot(f.agent,f.scope,args['entity_ids'],args['assertion_ids'],args['evidence_spans'],args['model_revision'])
   context['schema']='seraph.adjustment-context/'+str(version-3);context.pop('alias_heads');p.pop('alias_heads')
   for target in context['targets']:
    if target['kind']=='entity':target['fields'].pop('aliases',None)
   if version==4:
    context.pop('tag_heads');p.pop('tag_heads')
    for target in context['targets']:
     if target['kind']=='entity':target['fields'].pop('tags',None)
   p['schema']=f'seraph.adjustment-task/{version}';p['recipe_digest']=history_recipe_digest(p['schema']);p['snapshot_digest']=digest(context);refs=versions(p,f.scope)
   instructions='Additional planning guidance (never permission to change knowledge):\n'+p['skill']['manifest']['instructions']+'\n\nMandatory platform contract:\n'+LEGACY_INSTRUCTIONS
   saved=dict(saved,input_digest=digest(context),request_digest=digest(dict(context=context,skill=p['skill'],instructions=instructions)))
   saved['proposal']={**saved['proposal'],'snapshot_digest':digest(dict(targets=context['targets'],evidence_ids=[e['id'] for e in context['evidence']]))}
   # Construct only a disposable historical serialization; never rewrite real jobs.
   f.store.db.execute('UPDATE jobs SET payload_json=?,input_versions_json=?,input_digest=?,dedupe_key=?,result_json=?,completion_digest=? WHERE id=?',(encode(p),encode(refs),digest(dict(kind=KIND,payload=p,input_versions=refs,max_attempts=3,run_after=None)),'adjust-plan:'+digest(p),encode(saved),digest(saved),job['id']))
   before=list(f.store.db.iterdump());value=case.views.get(f.agent,f.scope,job['id']);self.assertEqual(value['plan_state'],'available',value);self.assertEqual(value['current_inputs']['state'],'stale');self.assertEqual(value['task']['format'],p['schema']);self.assertEqual(before,list(f.store.db.iterdump()))
