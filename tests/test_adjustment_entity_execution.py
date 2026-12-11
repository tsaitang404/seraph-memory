"""Real atomic metadata revisions, historical retry and native boundary rollback."""
import unittest
from unittest.mock import patch
import test_adjustment_entity_support as fixtures
from seraph_platform.adjustment_entity_execution import EntityChangeExecution
from seraph_platform import PlatformError

class EntityExecutionTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.EntitySupportTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f;self.api=EntityChangeExecution(self.f.store)
 def preview(self):return self.api.preview(self.f.agent,self.f.scope,assessment_job_id=self.h.h.key)
 def apply(self,p=None):
  p=p or self.preview();return self.api.apply(self.f.agent,self.f.scope,assessment_job_id=self.h.h.key,expected_digest=p['input_digest'],operation_id='native-entity-change')
 def test_native_rename_preserves_identity_keys_description_and_exact_retry(self):
  self.h.build();f=self.f;key=self.h.h.entities[0];before=f.store.get_entity(f.agent,f.scope,key);keys=[tuple(r) for r in f.store.db.execute('SELECT * FROM entity_keys')];p=self.preview();self.assertEqual(p['state'],'ready');value=self.apply(p);after=f.store.get_entity(f.agent,f.scope,key);self.assertTrue(value['knowledge_changed']);self.assertEqual(after['name'],'Renamed host');self.assertEqual(after['description'],before['description']);self.assertEqual(keys,[tuple(r) for r in f.store.db.execute('SELECT * FROM entity_keys')]);self.assertEqual(self.apply(p),value);self.assertEqual(after['current_revision'],3)
 def test_retype_uses_original_native_history(self):
  self.h.build(field='type_key');f=self.f;key=self.h.h.entities[0];value=self.apply();self.assertTrue(value['knowledge_changed']);self.assertEqual(f.store.get_entity(f.agent,f.scope,key)['type_key'],'server');self.assertEqual(f.store.get_entity(f.agent,f.scope,key,entity_revision=2)['type_key'],'host')
 def test_disabled_action_only_records_held_disposition(self):
  self.h.build(enabled=False);p=self.preview();self.assertEqual(p['state'],'held');value=self.apply(p);self.assertFalse(value['knowledge_changed']);self.assertEqual(self.f.store.get_entity(self.f.agent,self.f.scope,self.h.h.entities[0])['current_revision'],2)
 def test_new_conflict_after_preview_rejects_stale_input(self):
  self.h.build();p=self.preview();f=self.f;source=f.source(external_id='later-conflict',operation_id='later-conflict-source',content='Different name');f.store.create_assertion(f.admin,f.scope,body=dict(text='Different name',subject_id=self.h.h.entities[0],predicate='seraph.entity.name',object_value={'type':'string','value':'Other'}),source_id=source['source_id'],source_revision=1,operation_id='later-conflict')
  with self.assertRaises(PlatformError):self.apply(p)
 def test_injected_error_after_revision_rolls_back_all_changes(self):
  self.h.build();p=self.preview();f=self.f;before=list(f.store.db.iterdump());native=f.store.revise_entity
  def broken(*a,**kw):native(*a,**kw);raise RuntimeError('synthetic correction failure')
  with patch.object(f.store,'revise_entity',side_effect=broken):
   with self.assertRaises(RuntimeError):self.apply(p)
  self.assertEqual(list(f.store.db.iterdump()),before)
 def test_read_only_identity_cannot_apply(self):
  self.h.build();p=self.preview();f=self.f;f.store.set_grants(f.admin,f.agent.principal_id,f.scope,['read','work'])
  with self.assertRaises(PlatformError):self.apply(p)

 def test_l3_requires_accept_permission_and_preserves_original_acceptance(self):
  self.h.build(accepted=True);f=self.f;p=self.preview();before=list(f.store.db.iterdump())
  with self.assertRaises(PlatformError):self.apply(p)
  self.assertEqual(list(f.store.db.iterdump()),before);f.store.set_grants(f.admin,f.agent.principal_id,f.scope,['read','write','work','accept']);acceptance=[tuple(r) for r in f.store.db.execute('SELECT * FROM acceptances')];self.assertTrue(self.apply()['knowledge_changed']);self.assertEqual([tuple(r) for r in f.store.db.execute('SELECT * FROM acceptances')],acceptance)
 def test_error_on_second_entity_rolls_back_first_entity_and_receipts(self):
  self.h.build(count=2);p=self.preview();f=self.f;before=list(f.store.db.iterdump());native=f.store.revise_entity;calls=[]
  def broken(*a,**kw):
   result=native(*a,**kw);calls.append(1)
   if len(calls)==2:raise RuntimeError('synthetic second target failure')
   return result
  with patch.object(f.store,'revise_entity',side_effect=broken):
   with self.assertRaises(RuntimeError):self.apply(p)
  self.assertEqual(len(calls),2);self.assertEqual(list(f.store.db.iterdump()),before)
 def test_permission_mutation_inside_native_effect_is_rolled_back(self):
  self.h.build();p=self.preview();f=self.f;before=list(f.store.db.iterdump());native=f.store.revise_entity
  def changed(*a,**kw):
   result=native(*a,**kw);f.store.set_grants(f.admin,f.agent.principal_id,f.scope,['read']);return result
  with patch.object(f.store,'revise_entity',side_effect=changed):
   with self.assertRaises(PlatformError):self.apply(p)
  self.assertEqual(list(f.store.db.iterdump()),before)

 def test_fact_expiry_inside_native_effect_aborts_and_rolls_back(self):
  self.h.build(valid_until='1970-01-01T00:20:00+00:00');p=self.preview();f=self.f;before=list(f.store.db.iterdump());native=f.store.revise_entity
  def expired(*a,**kw):
   result=native(*a,**kw);f.clock.now=1300;return result
  with patch.object(f.store,'revise_entity',side_effect=expired):
   with self.assertRaises(PlatformError):self.apply(p)
  self.assertEqual(list(f.store.db.iterdump()),before)
 def test_source_mutation_inside_effect_does_not_survive_guard_failure(self):
  self.h.build();p=self.preview();f=self.f;before=list(f.store.db.iterdump());native=f.store.revise_entity
  def changed(*a,**kw):
   result=native(*a,**kw);f.source(external_id='injected',operation_id='injected-source',content='Injected state');return result
  with patch.object(f.store,'revise_entity',side_effect=changed):
   with self.assertRaises(PlatformError):self.apply(p)
  self.assertEqual(list(f.store.db.iterdump()),before)

 def two_fields(self,no_change=False,metadata_patch=None,execution_rules=None,base_kwargs=None):
  import json
  from seraph_platform.adjustment_policy import AdjustmentPolicy,DEFAULTS,HIGH_IMPACT_DEFAULTS
  from seraph_platform.adjustment_tasks import AdjustmentTasks
  from seraph_platform.adjustment_assessment_tasks import AdjustmentAssessmentTasks
  from seraph_platform.trust import EvidenceTrust
  from seraph_platform.review import KnowledgeReview
  self.h.build(**(base_kwargs or {}));f=self.f;key=self.h.h.entities[0]
  AdjustmentPolicy(f.store).configure(f.admin,f.scope,values=dict(DEFAULTS,high_impact=dict(HIGH_IMPACT_DEFAULTS,rename=True,retype=True),**({'execution':execution_rules} if execution_rules is not None else {})),expected_revision=1,reason='Synthetic combined intent',operation_id='combined-policy')
  source=f.source(external_id='type-original',operation_id='type-original-source',content='The entity type is server.')
  EvidenceTrust(f.store).source_attest(f.admin,f.scope,source['source_id'],source_revision=1,expected_attestation_revision=0,status='verified',origin_family='type-original',origin_ref='synthetic-type',reason='Independent original',operation_id='type-proof')
  claim=f.store.create_assertion(f.admin,f.scope,body=dict(text='The entity type is server.',subject_id=key,predicate='seraph.entity.type',object_value={'type':'string','value':'server'}),source_id=source['source_id'],source_revision=1,operation_id='type-fact')['assertion_id']
  KnowledgeReview(f.store).assess(f.admin,f.scope,claim,assertion_revision=1,expected_review_revision=0,status='verified',confidence=.9,evidence=[dict(source_id=source['source_id'],source_revision=1)],reason='Independent fact review',operation_id='type-review')
  class Transport:
   def language(self,values,*,instructions,content):
    c=json.loads(content);e=[v['id'] for v in c['evidence']]
    if c['schema']=='seraph.adjustment-assessment-context/1':return json.dumps(dict(schema='seraph.adjustment-assessment-response/2',assessments=[dict(change_index=i,verdict='supported',meaning='equivalent',evidence_ids=e,reason='Independent synthetic comparison') for i in range(len(c['changes']))]))
    return json.dumps(dict(schema='seraph.adjustment-proposal/1',changes=[dict(target={k:target[k] for k in ('kind','id','revision')},patch=({'name':'Renamed host','type_key':'server'} if metadata_patch is None else metadata_patch),evidence_ids=e,reason='Synthetic metadata correction',confidence=.99) for target in c['targets'] if target['kind']=='entity']+([dict(target={k:t[k] for k in ('kind','id','revision')},patch={},evidence_ids=e,reason='Keep original fact',confidence=.99) for t in c['targets'] if t['kind']=='assertion'] if no_change else [])))
  transport=Transport();plans=AdjustmentTasks(f.store,transport=transport)
  evidence=[dict(source_id=s['source_id'],source_revision=1,start=0,end=len(f.store.get_source(f.agent,f.scope,s['source_id'],1)['content'])) for s in (self.h.h.source,source)]
  plan=plans.enqueue(f.agent,f.scope,entity_ids=self.h.h.entities,assertion_ids=[*self.h.h.assertions,claim],evidence_spans=evidence,model_revision=1);self.assertEqual(plans.run_one(f.agent,f.scope)['state'],'succeeded')
  assessments=AdjustmentAssessmentTasks(f.store,transport=transport);job=assessments.enqueue(f.agent,f.scope,plan_job_id=plan['id']);self.assertEqual(assessments.run_one(f.agent,f.scope)['state'],'succeeded');self.h.h.key=job['id']
 def test_combined_name_and_type_use_both_native_revisions(self):
  self.two_fields();value=self.apply();entity=self.f.store.get_entity(self.f.agent,self.f.scope,self.h.h.entities[0]);self.assertTrue(value['knowledge_changed']);self.assertEqual((entity['name'],entity['type_key'],entity['current_revision']),('Renamed host','server',4))
 def test_combined_type_failure_rolls_back_prior_name_revision(self):
  self.two_fields();p=self.preview();before=list(self.f.store.db.iterdump())
  with patch.object(self.f.store,'retype_entity',side_effect=RuntimeError('synthetic type failure')):
   with self.assertRaises(RuntimeError):self.apply(p)
  self.assertEqual(list(self.f.store.db.iterdump()),before)

 def test_unrelated_queue_insertion_does_not_invalidate_preview(self):
  from seraph_platform.queue import JobQueue
  self.h.build();p=self.preview();f=self.f;JobQueue(f.store).enqueue(f.agent,f.scope,kind='synthetic.unrelated',dedupe_key='unrelated',payload={},input_versions=[]);self.assertTrue(self.apply(p)['knowledge_changed'])

 def test_no_change_facts_do_not_block_combined_metadata_revision(self):
  self.two_fields(no_change=True);before=[tuple(r) for r in self.f.store.db.execute('SELECT * FROM assertions')];p=self.preview();self.assertEqual([i['state'] for i in p['items']],['supported','no_change','no_change']);self.assertEqual(p['state'],'ready');value=self.apply(p);self.assertEqual(len(value['items']),1);self.assertTrue(value['knowledge_changed']);self.assertEqual(before,[tuple(r) for r in self.f.store.db.execute('SELECT * FROM assertions')])
