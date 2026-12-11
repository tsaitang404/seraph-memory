"""Existing identity facts and native migration plans, not model similarity."""
import json,unittest
import test_adjustment_execution as fixtures
from seraph_platform import PlatformError
from seraph_platform.adjustment_merge_preparation import AdjustmentMergePreparation,PREDICATE
from seraph_platform.adjustment_policy import AdjustmentPolicy,DEFAULTS,HIGH_IMPACT_DEFAULTS
from seraph_platform.promotion import Promotion,DEFAULTS as PROMOTION_DEFAULTS
from seraph_platform.review import KnowledgeReview
from seraph_platform.knowledge_locks import KnowledgeLocks
from seraph_platform.adjustment_tasks import AdjustmentTasks
from seraph_platform.adjustment_assessment_tasks import AdjustmentAssessmentTasks


class MergePreparationTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.AdjustmentExecutionTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f;self.api=AdjustmentMergePreparation(self.f.store)
 def build(self,*,enabled=True,confidence=.9,meaning='equivalent',predicate=PREDICATE,identity=True,reverse=False,independent=1,locked=False,hold=False,overlap=False,fact_kind='fact',polarity='positive'):
  self.h.build(count=2,identity=identity);f=self.f;self.ids=self.h.entities;self.claims=[]
  Promotion(f.store).policy_configure(f.admin,f.scope,values=dict(PROMOTION_DEFAULTS,min_independent_sources=independent),expected_revision=0,reason='Synthetic merge evidence policy',operation_id='merge-preparation-promotion-policy')
  AdjustmentPolicy(f.store).configure(f.admin,f.scope,values=dict(DEFAULTS,high_impact=dict(HIGH_IMPACT_DEFAULTS,merge=enabled)),expected_revision=0,reason='Synthetic explicit merge intent',operation_id='merge-preparation-policy')
  a,b=reversed(self.ids) if reverse else self.ids
  claim=f.store.create_assertion(f.admin,f.scope,body=dict(kind=fact_kind,polarity=polarity,text='Synthetic identity fact about two existing registrations',subject_id=a,predicate=predicate,object_entity_id=b),source_id=self.h.source['source_id'],source_revision=1,operation_id='merge-preparation-fact')['assertion_id'];self.claims.append(claim)
  KnowledgeReview(f.store).assess(f.admin,f.scope,claim,assertion_revision=1,expected_review_revision=0,status='verified',confidence=confidence,evidence=[dict(source_id=self.h.source['source_id'],source_revision=1)],reason='Synthetic independent native identity fact review',operation_id='merge-preparation-review')
  if locked:KnowledgeLocks(f.store).set(f.admin,f.scope,target_kind='assertion',target_id=claim,locked=True,expected_revision=0,reason='Synthetic human fact hold',operation_id='merge-preparation-lock')
  if hold:f.store.accept(f.admin,f.scope,claim,assertion_revision=1,expected_assertion_revision=1,expected_acceptance_revision=0,status='retracted',reason='Synthetic human acceptance hold',operation_id='merge-preparation-acceptance-hold')
  outer=self
  class Transport:
   calls=0
   def language(self,config,*,instructions,content):
    self.calls+=1;c=json.loads(content);e=[v['id'] for v in c['evidence']]
    if c['schema']=='seraph.adjustment-assessment-context/1':return json.dumps(dict(schema='seraph.adjustment-assessment-response/2',assessments=[dict(change_index=i,verdict='supported',meaning=meaning,evidence_ids=e,reason='Synthetic independent identity proposal assessment') for i in range(len(c['changes']))]))
    changes=[dict(target={k:v for k,v in t.items() if k in ('kind','id','revision')},patch=dict(merge_into_id=outer.ids[1] if t['id']==outer.ids[0] else outer.ids[0]),evidence_ids=e,reason='Synthetic identity migration proposal',confidence=.999) for t in c['targets'] if t['kind']=='entity' and (t['id']==outer.ids[0] or overlap)]
    return json.dumps(dict(schema='seraph.adjustment-proposal/1',changes=changes))
  self.transport=Transport();plans=AdjustmentTasks(f.store,transport=self.transport);job=plans.enqueue(f.agent,f.scope,entity_ids=self.ids,assertion_ids=self.claims,evidence_spans=[dict(source_id=self.h.source['source_id'],source_revision=1,start=0,end=len(f.store.get_source(f.agent,f.scope,self.h.source['source_id'],1)['content']))],model_revision=1);self.assertEqual(plans.run_one(f.agent,f.scope)['state'],'succeeded')
  tasks=AdjustmentAssessmentTasks(f.store,transport=self.transport);assessed=tasks.enqueue(f.agent,f.scope,plan_job_id=job['id']);self.assertEqual(tasks.run_one(f.agent,f.scope)['state'],'succeeded');self.key=assessed['id']
 def preview(self,session=None):return self.api.preview(session or self.f.admin,self.f.scope,assessment_job_id=self.key)

 def test_exact_verified_fact_binds_native_plan_without_bypassing_blockers(self):
  self.build();before=list(self.f.store.db.iterdump());calls=self.transport.calls;v=self.preview();self.assertEqual(v['state'],'held');self.assertTrue(v['items'][0]['identity_fact_supported']);self.assertEqual(v['items'][0]['reason'],'NATIVE_MERGE_BLOCKED');self.assertFalse(v['items'][0]['native_execution_available']);self.assertNotIn('SELF_RELATION_REVIEW_REQUIRED',v['items'][0]['native_blockers']);self.assertIn('ASSERTION_IDENTITY_COLLISION',v['items'][0]['native_blockers']);self.assertFalse(v['automatic_write_authorized']);self.assertTrue(v['explicit_native_confirmation_still_required']);self.assertFalse(v['knowledge_changed']);self.assertEqual(before,list(self.f.store.db.iterdump()));self.assertEqual(calls,self.transport.calls)
  with self.f.store.transaction(read_only=True):binding=self.api._prepare(self.f.admin,self.f.scope,self.key)
  prepared=binding['prepared'][0];self.assertEqual(prepared['support']['assertion_id'],self.claims[0]);self.assertEqual(prepared['source_entity_id'],self.ids[0]);self.assertEqual(prepared['target_entity_id'],self.ids[1]);self.assertEqual(len(prepared['native_plan_digest']),64);self.assertNotEqual(prepared['native_plan_digest'],prepared['core_plan_digest'])

 def test_reverse_same_as_fact_is_equivalent_identity_support(self):
  self.build(reverse=True);self.assertTrue(self.preview()['items'][0]['identity_fact_supported'])

 def test_similar_names_and_other_relation_cannot_substitute_identity_fact(self):
  self.build(predicate='runs');v=self.preview();self.assertEqual(v['state'],'held');self.assertEqual(v['items'][0]['reason'],'EXACT_IDENTITY_FACT_REQUIRED')

 def test_model_score_cannot_replace_low_native_confidence(self):
  self.build(confidence=.2);v=self.preview();self.assertEqual(v['items'][0]['reason'],'VERIFIED_IDENTITY_FACT_REQUIRED')

 def test_native_independent_source_policy_is_retained(self):
  self.build(independent=2);self.assertEqual(self.preview()['items'][0]['reason'],'VERIFIED_IDENTITY_FACT_REQUIRED')

 def test_changed_meaning_and_disabled_merge_are_explicit_holds(self):
  self.build(meaning='changed');self.assertEqual(self.preview()['items'][0]['reason'],'SEMANTIC_REVIEW_REQUIRED')

 def test_disabled_merge_flag_does_not_authorize_a_native_plan(self):
  self.build(enabled=False);v=self.preview();self.assertEqual(v['items'][0]['reason'],'ACTION_DISABLED')

 def test_unverified_endpoint_identity_is_held(self):
  self.build(identity=False);self.assertEqual(self.preview()['items'][0]['reason'],'IDENTITY_REVIEW_REQUIRED')

 def test_locked_supporting_fact_is_not_adopted(self):
  self.build(locked=True);self.assertEqual(self.preview()['items'][0]['reason'],'VERIFIED_IDENTITY_FACT_REQUIRED')

 def test_retracted_identity_fact_is_not_adopted(self):
  self.build(hold=True);self.assertEqual(self.preview()['items'][0]['reason'],'VERIFIED_IDENTITY_FACT_REQUIRED')

 def test_nonadmin_work_session_does_not_bypass_native_admin_census(self):
  self.build();v=self.preview(self.f.agent);self.assertEqual(v['state'],'held');self.assertEqual(v['items'][0]['reason'],'NATIVE_ADMIN_REQUIRED')

 def test_overlapping_reverse_merges_are_not_sequentially_interpreted(self):
  self.build(overlap=True);v=self.preview();self.assertEqual(v['state'],'held');self.assertEqual({i['reason'] for i in v['items']},{'OVERLAPPING_IDENTITY_ACTIONS'})

 def test_concurrent_entity_revision_rejects_original_assessment(self):
  self.build();self.preview();current=self.f.store.get_entity(self.f.admin,self.f.scope,self.ids[0]);self.f.store.revise_entity(self.f.admin,self.f.scope,self.ids[0],name='Concurrent',description=current['description'],expected_revision=current['revision'],reason='Synthetic concurrent identity metadata',operation_id='merge-preparation-concurrent')
  with self.assertRaises(PlatformError):self.preview()

 def test_hypothesis_is_not_an_identity_fact_even_with_native_score(self):
  self.build(fact_kind='hypothesis');self.assertEqual(self.preview()['items'][0]['reason'],'EXACT_IDENTITY_FACT_REQUIRED')

 def test_negative_identity_relation_cannot_support_same_entity(self):
  self.build(polarity='negative');self.assertEqual(self.preview()['items'][0]['reason'],'EXACT_IDENTITY_FACT_REQUIRED')

 def test_native_scope_and_collision_blockers_are_preserved_without_downgrading(self):
  self.build();v=self.preview();self.assertEqual(v,self.preview());self.assertIn('ASSERTION_IDENTITY_COLLISION',v['items'][0]['native_blockers']);self.assertIn('MERGE_SCOPE_UNSUPPORTED',v['items'][0]['native_blockers']);self.assertFalse(v['items'][0]['native_execution_available'])
  self.assertNotIn('Synthetic identity fact',json.dumps(v));self.assertNotIn('A host runs a service.',json.dumps(v))

 def test_original_preparation_binds_the_exact_task_census_without_exemptions(self):
  self.build()
  with self.f.store.transaction(read_only=True):value=self.api._prepare(self.f.admin,self.f.scope,self.key)['task_census']
  self.assertTrue(value['complete']);self.assertFalse(value['quiescent']);self.assertGreater(value['recoverable_count'],0);self.assertFalse(value['task_exemptions_granted']);self.assertIsNotNone(value['input_digest'])

 def test_incomplete_task_inventory_holds_before_native_impact_census(self):
  from unittest.mock import patch
  from seraph_platform.queue import JobQueue
  from seraph_platform.entity_merge_commands import EntityMergeCommands
  self.build();JobQueue(self.f.store).enqueue(self.f.admin,self.f.scope,kind='synthetic.opaque',dedupe_key='merge-prep-task-budget',payload={'opaque':'x'*262145});before=list(self.f.store.db.iterdump())
  with patch.object(EntityMergeCommands,'preview',side_effect=AssertionError('Incomplete task inventory must stop first')):v=self.preview()
  self.assertEqual(v['state'],'held');self.assertEqual(v['items'][0]['reason'],'TASK_CENSUS_UNAVAILABLE');self.assertEqual(before,list(self.f.store.db.iterdump()))

 def test_cross_scope_and_work_revocation_are_checked(self):
  self.build()
  with self.assertRaises(PlatformError):self.api.preview(self.f.agent,self.f.private,assessment_job_id=self.key)
  self.f.store.set_grants(self.f.admin,self.f.agent.principal_id,self.f.scope,['read'])
  with self.assertRaises(PlatformError):self.preview(self.f.agent)
