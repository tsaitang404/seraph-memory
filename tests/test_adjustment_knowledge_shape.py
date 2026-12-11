"""Property/relation shape replacement keeps native identity and fresh-review gates."""
import unittest
import test_adjustment_knowledge_preparation as fixtures
from seraph_platform.adjustment_knowledge_execution import AdjustmentKnowledgeExecution
from seraph_platform.review import KnowledgeReview
from seraph_platform import PlatformError

class KnowledgeShapeTests(unittest.TestCase):
 def build(self,**options):
  self.h=fixtures.KnowledgePreparationTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.h.build(**options);self.f=self.h.f;self.api=AdjustmentKnowledgeExecution(self.f.store)
 def apply(self):
  preview=self.api.preview(self.f.agent,self.f.scope,assessment_job_id=self.h.key)
  return self.api.apply(self.f.agent,self.f.scope,assessment_job_id=self.h.key,expected_digest=preview['input_digest'],operation_id='shape-candidate-apply')
 def test_property_to_existing_entity_removes_value_and_creates_only_pending_revision(self):
  self.build(count=2,accepted=True,pin_original=True,change=lambda ids:dict(object_entity_id=ids[-1],text='The host runs this existing entity.'))
  before_entities=[tuple(r) for r in self.f.store.db.execute('SELECT * FROM entities ORDER BY id')];result=self.apply();self.assertEqual(result['state'],'candidates_created');item=result['items'][0];record=self.f.store.get_assertion(self.f.agent,self.f.scope,item['target']['id']);self.assertIn('object_entity_id',record['body']);self.assertNotIn('object_value',record['body']);self.assertEqual(record['revision'],2);self.assertEqual(KnowledgeReview(self.f.store).get(self.f.agent,self.f.scope,item['target']['id'])['status'],'needs_review');self.assertIsNone(item['confidence']);self.assertFalse(result['acceptance_changed']);self.assertEqual(before_entities,[tuple(r) for r in self.f.store.db.execute('SELECT * FROM entities ORDER BY id')]);old=self.f.store.get_accepted(self.f.agent,self.f.scope,item['target']['id']);self.assertEqual(old['revision'],1);self.assertIn('object_value',old['body'])
 def test_entity_to_property_removes_endpoint_without_fabricating_new_identity(self):
  self.build(relation=True,pin_original=True,change=dict(object_value={'type':'string','value':'new-property'},text='The host has a corrected property value.'))
  result=self.apply();self.assertEqual(result['state'],'candidates_created');item=result['items'][0];record=self.f.store.get_assertion(self.f.agent,self.f.scope,item['target']['id']);self.assertIn('object_value',record['body']);self.assertNotIn('object_entity_id',record['body']);self.assertEqual(item['revision'],2);self.assertEqual(item['review_status'],'needs_review');self.assertIsNone(item['confidence'])
 def test_shape_conversion_cannot_adopt_unverified_endpoint(self):
  self.build(unverified_endpoint=True,change=lambda ids:dict(object_entity_id=ids[-1]));preview=self.h.preview();self.assertEqual(preview['state'],'held');self.assertEqual(preview['items'][0]['reason'],'IDENTITY_REVIEW_REQUIRED');before={table:[tuple(r) for r in self.f.store.db.execute('SELECT * FROM '+table+' ORDER BY rowid')] for table in ('assertions','assertion_revisions','review_revisions','jobs')};result=self.apply();self.assertEqual(result['state'],'held');self.assertEqual(result['items'],[]);self.assertEqual(before,{table:[tuple(r) for r in self.f.store.db.execute('SELECT * FROM '+table+' ORDER BY rowid')] for table in before})
 def test_existing_relation_identity_cannot_be_merged_by_shape_change(self):
  self.build(count=2,duplicate=True,change=lambda ids:dict(object_entity_id=ids[-1]))
  self.assertEqual(self.h.preview()['items'][0]['reason'],'IDENTITY_COLLISION');result=self.apply();self.assertEqual(result['state'],'held')
 def test_shape_change_still_obeys_explicit_high_impact_switch(self):
  self.build(count=2,enabled=False,change=lambda ids:dict(object_entity_id=ids[-1]));self.assertEqual(self.h.preview()['items'][0]['reason'],'ACTION_DISABLED');self.assertEqual(self.apply()['state'],'held')
 def test_relation_to_existing_property_identity_is_held_instead_of_merged(self):
  self.build(relation=True,change=dict(object_value={'type':'string','value':'service'}));self.assertEqual(self.h.preview()['items'][0]['reason'],'IDENTITY_COLLISION');self.assertEqual(self.apply()['state'],'held')
 def test_removed_object_pin_is_not_carried_to_property_revision(self):
  self.build(relation=True,pin_original=True,change=dict(object_value={'type':'string','value':'unique-property'}));result=self.apply();self.assertEqual(result['state'],'candidates_created');aid=result['items'][0]['target']['id']
  fields=lambda revision:[r[0] for r in self.f.store.db.execute('SELECT field FROM assertion_interpretations WHERE scope_id=? AND assertion_id=? AND assertion_revision=? ORDER BY field',(self.f.scope,aid,revision))]
  self.assertEqual(fields(1),['object_entity_id','subject_id']);self.assertEqual(fields(2),['subject_id'])
