"""Mixed patches retain both independent native eligibility boundaries."""
import unittest
import test_adjustment_entity_execution as fixtures
from seraph_platform.adjustment_composite_preparation import AdjustmentCompositePreparation
from seraph_platform.adjustment_policy import AdjustmentPolicy,DEFAULTS,EXECUTION_DEFAULTS,HIGH_IMPACT_DEFAULTS
from seraph_platform.adjustment_execution import AdjustmentExecution
from seraph_platform.adjustment_entity_execution import EntityChangeExecution
from seraph_platform.entity_aliases import EntityAliases
from seraph_platform.knowledge_views import KnowledgeViews
from seraph_platform.knowledge_locks import KnowledgeLocks
from seraph_platform import PlatformError

class CompositePreparationTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.EntityExecutionTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f;self.api=AdjustmentCompositePreparation(self.f.store)
 def build(self,metadata_patch=None,**kw):
  self.h.two_fields(no_change=True,metadata_patch=(dict(name='Renamed host',type_key='server',description='This host runs a service.',add_tags=['production'],add_aliases=['Display host']) if metadata_patch is None else metadata_patch),**kw);self.key=self.h.h.h.key;self.entity=self.h.h.h.entities[0]
 def preview(self):return self.api.preview(self.f.agent,self.f.scope,assessment_job_id=self.key)
 def test_five_field_snapshot_is_complete_read_only_and_does_not_relax_old_executors(self):
  self.build();before=list(self.f.store.db.iterdump());value=self.preview();self.assertEqual(value['state'],'ready');self.assertEqual([i['state'] for i in value['items']],['ready','no_change','no_change']);self.assertFalse(value['automatic_write_authorized']);self.assertFalse(value['knowledge_changed']);self.assertFalse(value['model_called']);self.assertTrue(value['commit_time_recheck_required']);self.assertEqual(before,list(self.f.store.db.iterdump()))
  self.assertEqual(AdjustmentExecution(self.f.store).preview(self.f.agent,self.f.scope,assessment_job_id=self.key)['items'][0]['reason'],'ACTION_WORKFLOW_REQUIRED');self.assertEqual(EntityChangeExecution(self.f.store).preview(self.f.agent,self.f.scope,assessment_job_id=self.key)['state'],'held')
  with self.f.store.transaction(read_only=True):binding,plan=self.api._prepare(self.f.agent,self.f.scope,self.key)
  self.assertEqual(set(binding['metadata_inventories']),{0});self.assertEqual(binding['low_guards']['tag_plans'][0]['tags'],['production']);self.assertEqual(binding['low_guards']['alias_plans'][0]['aliases'][0]['display_alias'],'Display host');self.assertEqual(set(plan['proposal']['changes'][0]['patch']),{'name','type_key','description','add_tags','add_aliases'})
 def test_disabled_low_action_holds_whole_patch(self):
  self.build(execution_rules=dict(EXECUTION_DEFAULTS,auto_aliases=False));value=self.preview();self.assertEqual(value['state'],'held');self.assertEqual(value['items'][0]['reason'],'ACTION_DISABLED')
 def test_locked_native_fact_holds_both_halves(self):
  self.build();KnowledgeLocks(self.f.store).set(self.f.admin,self.f.scope,target_kind='assertion',target_id=self.h.h.h.assertions[0],locked=True,expected_revision=0,reason='Keep fact',operation_id='composite-fact-lock');self.assertEqual(self.preview()['state'],'held')
 def test_tag_change_invalidates_original_assessed_inputs(self):
  self.build();self.preview();KnowledgeViews(self.f.store).tags_set(self.f.admin,self.f.scope,entity_id=self.entity,tags=['manual'],expected_revision=0,reason='Manual label',operation_id='composite-manual-tag')
  with self.assertRaises(PlatformError):self.preview()
 def test_alias_change_invalidates_original_assessed_inputs(self):
  self.build();self.preview();EntityAliases(self.f.store).set(self.f.admin,self.f.scope,entity_id=self.entity,aliases=['Human label'],expected_revision=0,reason='Manual alias',operation_id='composite-manual-alias')
  with self.assertRaises(PlatformError):self.preview()
 def test_cross_scope_or_read_without_work_cannot_prepare(self):
  self.build()
  with self.assertRaises(PlatformError):self.api.preview(self.f.agent,self.f.private,assessment_job_id=self.key)
  self.f.store.set_grants(self.f.admin,self.f.agent.principal_id,self.f.scope,['read'])
  with self.assertRaises(PlatformError):self.preview()
