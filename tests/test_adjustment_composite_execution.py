"""Five-field native changes commit together, or leave the entire database intact."""
import unittest
from unittest.mock import patch
import test_adjustment_composite_preparation as fixtures
from seraph_platform.adjustment_composite_execution import AdjustmentCompositeExecution
from seraph_platform.knowledge_views import KnowledgeViews
from seraph_platform.entity_aliases import EntityAliases
from seraph_platform import PlatformError

class CompositeExecutionTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.CompositePreparationTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.h.build();self.f=self.h.f;self.api=AdjustmentCompositeExecution(self.f.store)
 def apply(self,p=None):
  p=p or self.h.preview();return self.api.apply(self.f.agent,self.f.scope,assessment_job_id=self.h.key,expected_digest=p['input_digest'],operation_id='native-composite')
 def test_five_field_native_atomic_effect_and_original_retry(self):
  p=self.h.preview();assertions=[tuple(r) for r in self.f.store.db.execute('SELECT * FROM assertions')];value=self.apply(p);self.assertEqual(value['state'],'completed');self.assertTrue(value['knowledge_changed']);self.assertTrue(value['labels_changed']);self.assertTrue(value['aliases_changed']);entity=self.f.store.get_entity(self.f.agent,self.f.scope,self.h.entity);self.assertEqual((entity['name'],entity['type_key'],entity['description'],entity['current_revision']),('Renamed host','server','This host runs a service.',4));self.assertEqual(KnowledgeViews(self.f.store).tags_get(self.f.agent,self.f.scope,entity_id=self.h.entity)['tags'],['production']);self.assertEqual(EntityAliases(self.f.store).get(self.f.agent,self.f.scope,entity_id=self.h.entity)['aliases'][0]['display_alias'],'Display host');self.assertEqual(assertions,[tuple(r) for r in self.f.store.db.execute('SELECT * FROM assertions')]);before=list(self.f.store.db.iterdump());self.assertEqual(self.apply(p),value);self.assertEqual(before,list(self.f.store.db.iterdump()))
 def test_failure_after_alias_write_rolls_back_entities_tags_sources_and_receipts(self):
  p=self.h.preview();before=list(self.f.store.db.iterdump());native=EntityAliases.append
  def broken(api,*a,**kw):native(api,*a,**kw);raise RuntimeError('Synthetic final append failure')
  with patch.object(EntityAliases,'append',new=broken),self.assertRaises(RuntimeError):self.apply(p)
  self.assertEqual(before,list(self.f.store.db.iterdump()))
 def test_injected_original_source_write_is_not_an_allowed_metadata_write(self):
  p=self.h.preview();before=list(self.f.store.db.iterdump());native=EntityAliases.append
  def injected(api,*a,**kw):
   value=native(api,*a,**kw);self.f.source(external_id='unexpected',operation_id='unexpected-source',content='Unexpected evidence');return value
  with patch.object(EntityAliases,'append',new=injected),self.assertRaises(PlatformError):self.apply(p)
  self.assertEqual(before,list(self.f.store.db.iterdump()))
 def test_no_write_permission_aborts_without_changes(self):
  p=self.h.preview();self.f.store.set_grants(self.f.admin,self.f.agent.principal_id,self.f.scope,['read','work']);before=list(self.f.store.db.iterdump())
  with self.assertRaises(PlatformError):self.apply(p)
  self.assertEqual(before,list(self.f.store.db.iterdump()))

 def replace_fixture(self,**kw):
  self.h=fixtures.CompositePreparationTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.h.build(**kw);self.f=self.h.f;self.api=AdjustmentCompositeExecution(self.f.store)
 def test_existing_tag_and_alias_sources_are_extended_without_losing_history(self):
  self.replace_fixture(base_kwargs=dict(initial_tags=['existing'],initial_aliases=['Old display']));value=self.apply();self.assertTrue(value['labels_changed']);self.assertTrue(value['aliases_changed']);tags=KnowledgeViews(self.f.store);aliases=EntityAliases(self.f.store);self.assertEqual(tags.tags_get(self.f.agent,self.f.scope,entity_id=self.h.entity)['tags'],['existing','production']);self.assertEqual(tags.tags_get(self.f.agent,self.f.scope,entity_id=self.h.entity,tags_revision=1)['tags'],['existing']);self.assertEqual(aliases.get(self.f.agent,self.f.scope,entity_id=self.h.entity,aliases_revision=1)['aliases'][0]['display_alias'],'Old display');self.assertEqual(len(aliases.get(self.f.agent,self.f.scope,entity_id=self.h.entity)['aliases']),2)
 def test_already_present_metadata_does_not_create_new_metadata_revisions(self):
  self.replace_fixture(base_kwargs=dict(initial_tags=['production'],initial_aliases=['Display host']));value=self.apply();self.assertTrue(value['knowledge_changed']);self.assertFalse(value['labels_changed']);self.assertFalse(value['aliases_changed']);self.assertEqual(KnowledgeViews(self.f.store).tags_get(self.f.agent,self.f.scope,entity_id=self.h.entity)['revision'],1);self.assertEqual(EntityAliases(self.f.store).get(self.f.agent,self.f.scope,entity_id=self.h.entity)['revision'],1)
 def test_disabled_alias_action_holds_all_other_fields(self):
  from seraph_platform.adjustment_policy import EXECUTION_DEFAULTS
  self.replace_fixture(execution_rules=dict(EXECUTION_DEFAULTS,auto_aliases=False));before=[tuple(r) for r in self.f.store.db.execute('SELECT * FROM entity_revisions')];value=self.apply();self.assertEqual(value['state'],'held');self.assertEqual(value['items'],[]);self.assertFalse(value['knowledge_changed']);self.assertFalse(value['labels_changed']);self.assertFalse(value['aliases_changed']);self.assertEqual(before,[tuple(r) for r in self.f.store.db.execute('SELECT * FROM entity_revisions')])
 def test_type_failure_rolls_back_prior_name_and_description(self):
  p=self.h.preview();before=list(self.f.store.db.iterdump())
  with patch.object(self.f.store,'retype_entity',side_effect=RuntimeError('Synthetic type failure')),self.assertRaises(RuntimeError):self.apply(p)
  self.assertEqual(before,list(self.f.store.db.iterdump()))
 def test_permission_change_inside_native_effect_is_rolled_back(self):
  p=self.h.preview();before=list(self.f.store.db.iterdump());native=EntityAliases.append
  def revoke(api,*a,**kw):
   value=native(api,*a,**kw);self.f.store.set_grants(self.f.admin,self.f.agent.principal_id,self.f.scope,['read']);return value
  with patch.object(EntityAliases,'append',new=revoke),self.assertRaises(PlatformError):self.apply(p)
  self.assertEqual(before,list(self.f.store.db.iterdump()))
 def test_tag_tampering_after_append_aborts_entire_composite(self):
  p=self.h.preview();before=list(self.f.store.db.iterdump());native=EntityAliases.append
  def tamper(api,*a,**kw):
   value=native(api,*a,**kw);KnowledgeViews(self.f.store).tags_set(self.f.agent,self.f.scope,entity_id=self.h.entity,tags=['unexpected'],expected_revision=1,reason='Synthetic interference',operation_id='unexpected-tag');return value
  with patch.object(EntityAliases,'append',new=tamper),self.assertRaises(PlatformError):self.apply(p)
  self.assertEqual(before,list(self.f.store.db.iterdump()))
 def test_l3_knowledge_requires_accept_permission(self):
  self.replace_fixture(base_kwargs=dict(accepted=True));p=self.h.preview();before=list(self.f.store.db.iterdump())
  with self.assertRaises(PlatformError):self.apply(p)
  self.assertEqual(before,list(self.f.store.db.iterdump()));self.f.store.set_grants(self.f.admin,self.f.agent.principal_id,self.f.scope,['read','write','work','accept']);self.assertTrue(self.apply()['knowledge_changed'])
 def test_expiring_fact_during_last_append_rolls_back_all_writes(self):
  self.replace_fixture(base_kwargs=dict(valid_until='1970-01-01T00:20:00+00:00'));p=self.h.preview();before=list(self.f.store.db.iterdump());native=EntityAliases.append
  def expire(api,*a,**kw):
   value=native(api,*a,**kw);self.f.clock.now=1300;return value
  with patch.object(EntityAliases,'append',new=expire),self.assertRaises(PlatformError):self.apply(p)
  self.assertEqual(before,list(self.f.store.db.iterdump()))

 def test_one_held_entity_prevents_changes_to_other_supported_entities(self):
  self.replace_fixture(base_kwargs=dict(count=2));p=self.h.preview();self.assertEqual(p['state'],'held');self.assertCountEqual([i['state'] for i in p['items']][:2],['ready','held']);before=[tuple(r) for r in self.f.store.db.execute('SELECT * FROM entity_revisions')];value=self.apply(p);self.assertEqual(value['state'],'held');self.assertFalse(value['knowledge_changed']);self.assertEqual(before,[tuple(r) for r in self.f.store.db.execute('SELECT * FROM entity_revisions')])
 def test_two_supported_entities_commit_one_batch(self):
  self.replace_fixture(base_kwargs=dict(count=2),metadata_patch=dict(name='Renamed host',description='This host runs a service.',add_tags=['production'],add_aliases=['Display host']));value=self.apply();self.assertEqual(len(value['items']),2);self.assertTrue(all(i['changed'] for i in value['items']));self.assertTrue(value['labels_changed']);self.assertTrue(value['aliases_changed']);self.assertEqual([self.f.store.get_entity(self.f.agent,self.f.scope,key)['current_revision'] for key in self.h.h.h.h.entities],[3,3])
 def test_second_entity_failure_rolls_back_first_entity_and_its_metadata_sources(self):
  self.replace_fixture(base_kwargs=dict(count=2),metadata_patch=dict(name='Renamed host',description='This host runs a service.',add_tags=['production'],add_aliases=['Display host']));p=self.h.preview();before=list(self.f.store.db.iterdump());native=EntityAliases.append;calls=[]
  def broken(api,*a,**kw):
   value=native(api,*a,**kw);calls.append(kw['entity_id'])
   if len(calls)==2:raise RuntimeError('Synthetic second target failure')
   return value
  with patch.object(EntityAliases,'append',new=broken),self.assertRaises(RuntimeError):self.apply(p)
  self.assertEqual(len(calls),2);self.assertEqual(before,list(self.f.store.db.iterdump()))
