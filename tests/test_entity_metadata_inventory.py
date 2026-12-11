"""Same-subject metadata conflicts cannot be hidden by a selected model context."""
import unittest
import test_adjustment_entity_support as fixtures
from seraph_platform.entity_metadata_inventory import inventory

class MetadataInventoryTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.EntitySupportTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.h.build();self.f=self.h.f;self.entity=self.h.h.entities[0]
 def add(self,value='Different name',**extra):
  f=self.f;index=f.store.db.execute('SELECT count(*) FROM assertions').fetchone()[0];source=f.source(external_id='metadata-'+str(index),operation_id='metadata-source-'+str(index),content='Synthetic alternative metadata '+str(value))
  return f.store.create_assertion(f.admin,f.scope,body=dict(text='Alternative metadata',subject_id=extra.pop('subject_id',self.entity),predicate='seraph.entity.name',object_value={'type':'string','value':value},**extra),source_id=source['source_id'],source_revision=1,operation_id='metadata-'+str(value)+str(extra))['assertion_id']
 def get(self):
  with self.f.store.transaction(read_only=True):return inventory(self.f.store,self.f.agent,self.f.scope,self.entity,{'name':'Renamed host'})
 def test_matching_complete_inventory_is_read_only_and_support_remains_eligible(self):
  before=list(self.f.store.db.iterdump());value=self.get();self.assertEqual(value['state'],'ready');self.assertTrue(value['complete']);self.assertEqual(value['matched'],1);self.assertEqual(list(self.f.store.db.iterdump()),before);self.assertEqual(self.h.get()['items'][0]['state'],'supported')
 def test_new_conflict_outside_original_context_blocks_preparation(self):
  before=self.h.get()['input_digest'];self.add();value=self.h.get();self.assertEqual(value['items'][0]['reason'],'METADATA_CONFLICT');self.assertNotEqual(value['input_digest'],before)
 def test_negative_and_conditional_claims_are_not_silently_treated_as_agreement(self):
  self.add(value='Renamed host',polarity='negative');self.assertEqual(self.get()['state'],'conflict')
 def test_expired_alternative_is_recorded_but_not_a_current_conflict(self):
  self.add(valid_until='1970-01-01T00:01:00+00:00');self.assertEqual(self.get()['state'],'ready')
 def test_retracted_alternative_is_kept_in_digest_but_not_active(self):
  key=self.add();before=self.get();f=self.f;f.store.accept(f.admin,f.scope,key,assertion_revision=1,expected_assertion_revision=1,expected_acceptance_revision=0,status='retracted',reason='Synthetic alternative withdrawal',operation_id='metadata-retract');after=self.get();self.assertEqual(after['state'],'ready');self.assertNotEqual(after['binding_digest'],before['binding_digest'])
 def test_inventory_limit_is_not_empty_success(self):
  for n in range(100):self.add(value='Alternative '+str(n))
  value=self.get();self.assertFalse(value['complete']);self.assertEqual(value['state'],'unavailable');self.assertIsNone(value['binding_digest']);self.assertEqual(self.h.get()['items'][0]['reason'],'METADATA_INVENTORY_UNAVAILABLE')

 def alias(self):
  f=self.f
  return f.store.create_entity(f.admin,f.scope,namespace='metadata',external_key='alias',type_key='host',name='Alias object',operation_id='metadata-alias')['entity_id']
 def link(self,alias,state='active'):
  from seraph_platform.entity_redirects import EntityRedirects
  f=self.f
  with f.store.transaction():EntityRedirects(f.store)._append_in_transaction(f.admin,f.scope,source_id=alias,target_id=self.entity if state=='active' else None,state=state,expected_redirect_revision=0 if state=='active' else 1,expected_source_revision=1,expected_target_revision=2 if state=='active' else None,reason='Synthetic identity history',operation_id='metadata-link-'+state)
 def test_live_alias_subject_is_included_in_conflict_inventory(self):
  alias=self.alias();self.add(subject_id=alias);self.link(alias);self.assertEqual(self.get()['state'],'conflict')
 def test_retained_subject_is_included_after_live_alias_is_released(self):
  from seraph_platform.assertion_interpretation import AssertionInterpretation
  from seraph_platform.core import digest
  alias=self.alias();key=self.add(subject_id=alias);self.link(alias);f=self.f
  with f.store.transaction():
   body=f.store.get_assertion(f.admin,f.scope,key)['body'];AssertionInterpretation(f.store)._capture_in_transaction(f.admin,f.scope,assertion_id=key,assertion_revision=1,expected_body_fingerprint=digest(body),basis_digest='metadata-fixture',operation_id='metadata-retained')
  self.link(alias,'released');self.assertEqual(self.get()['state'],'conflict')
 def test_future_fact_transition_changes_inventory_digest(self):
  self.add(valid_from='1970-01-01T00:20:00+00:00');before=self.get();self.assertEqual(before['state'],'ready');self.f.clock.now=1300;after=self.get();self.assertEqual(after['state'],'conflict');self.assertNotEqual(before['binding_digest'],after['binding_digest'])

 def test_retained_original_subject_is_not_reinterpreted_by_a_later_alias(self):
  from seraph_platform.assertion_interpretation import AssertionInterpretation
  from seraph_platform.core import digest
  alias=self.alias();key=self.add(subject_id=alias);f=self.f
  with f.store.transaction():
   body=f.store.get_assertion(f.admin,f.scope,key)['body'];AssertionInterpretation(f.store)._capture_in_transaction(f.admin,f.scope,assertion_id=key,assertion_revision=1,expected_body_fingerprint=digest(body),basis_digest='metadata-original',operation_id='metadata-original-retained')
  self.link(alias);self.assertEqual(self.get()['state'],'ready')
