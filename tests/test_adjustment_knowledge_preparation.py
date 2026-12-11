"""Assertion proposals become only native unverified candidate preparations."""
import json,unittest
import test_adjustment_execution as fixtures
from seraph_platform.adjustment_knowledge_preparation import AdjustmentKnowledgePreparation
from seraph_platform.adjustment_policy import AdjustmentPolicy,DEFAULTS,HIGH_IMPACT_DEFAULTS
from seraph_platform.adjustment_tasks import AdjustmentTasks
from seraph_platform.adjustment_assessment_tasks import AdjustmentAssessmentTasks
from seraph_platform.knowledge_locks import KnowledgeLocks
from seraph_platform import PlatformError

class KnowledgePreparationTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.AdjustmentExecutionTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f;self.api=AdjustmentKnowledgePreparation(self.f.store)
 def build(self,*,change=None,enabled=True,meaning='changed',extra_source=False,duplicate=False,unverified_endpoint=False,all_targets=False,relation=False,pin_original=False,uncited_original_source=False,entity_patch=None,entity_meaning=None,policy_values=None,**base):
  if relation:base.setdefault('count',3)
  self.h.build(**base);f=self.f;ids=self.h.entities;targets=self.h.assertions if all_targets else [self.h.assertions[0]]
  if relation:
   from seraph_platform.review import KnowledgeReview
   value=f.store.create_assertion(f.admin,f.scope,body=dict(text='A host runs a service.',subject_id=ids[0],predicate='runs',object_entity_id=ids[1]),source_id=self.h.source['source_id'],source_revision=1,operation_id='candidate-original-relation');targets=[value['assertion_id']]
   KnowledgeReview(f.store).assess(f.admin,f.scope,targets[0],assertion_revision=1,expected_review_revision=0,status='verified',confidence=.9,evidence=[dict(source_id=self.h.source['source_id'],source_revision=1)],reason='Synthetic original relation review',operation_id='candidate-original-relation-review')
  if unverified_endpoint:
   extra=f.store.create_entity(f.admin,f.scope,namespace='knowledge-candidate',external_key='unverified',type_key='host',name='Unverified',operation_id='candidate-unverified-entity')['entity_id'];ids=[*ids,extra]
  if uncited_original_source:
   from seraph_platform.trust import EvidenceTrust
   extra=f.source(external_id='uncited-old-evidence',content='Synthetic old evidence not cited by the correction',operation_id='uncited-old-evidence');EvidenceTrust(f.store).source_attest(f.admin,f.scope,extra['source_id'],source_revision=1,expected_attestation_revision=0,status='verified',origin_family='uncited-original',origin_ref='synthetic-uncited',reason='Reviewed old original',operation_id='uncited-old-proof')
   for aid in targets:
    body=f.store.get_assertion(f.admin,f.scope,aid)['body'];f.store.create_assertion(f.admin,f.scope,body=body,source_id=extra['source_id'],source_revision=1,operation_id='uncited-old-edge:'+aid)
  if pin_original:
   from seraph_platform.assertion_interpretation import AssertionInterpretation
   from seraph_platform.core import digest
   with f.store.transaction():
    for aid in targets:
     body=f.store.get_assertion(f.admin,f.scope,aid)['body'];AssertionInterpretation(f.store)._capture_in_transaction(f.admin,f.scope,assertion_id=aid,assertion_revision=1,expected_body_fingerprint=digest(body),basis_digest='synthetic-candidate-original',operation_id='candidate-capture:'+aid)
  patch=change(ids) if callable(change) else change if change is not None else dict(text='A host runs a corrected service.',object_value={'type':'string','value':'corrected'})
  if duplicate:
   old=f.store.get_assertion(f.agent,f.scope,self.h.assertions[0])['body'];from seraph_platform.adjustment_assertion_patch import apply as apply_assertion_patch
   f.store.create_assertion(f.admin,f.scope,body=apply_assertion_patch(old,patch),source_id=self.h.source['source_id'],source_revision=1,operation_id='reserved-corrected-identity')
  sources=[self.h.source]
  if extra_source:
   extra=f.source(external_id='extra-candidate-reference',content='Synthetic additional candidate reference',operation_id='extra-candidate-reference');sources.append(extra)
   if extra_source=='verified':
    from seraph_platform.trust import EvidenceTrust
    EvidenceTrust(f.store).source_attest(f.admin,f.scope,extra['source_id'],source_revision=1,expected_attestation_revision=0,status='verified',origin_family='extra-original',origin_ref='synthetic-extra-observation',reason='Reviewed additional original',operation_id='extra-original-proof')
  AdjustmentPolicy(f.store).configure(f.admin,f.scope,values=policy_values or dict(DEFAULTS,high_impact=dict(HIGH_IMPACT_DEFAULTS,knowledge_revision=enabled)),expected_revision=0,reason='Synthetic candidate intent',operation_id='knowledge-candidate-policy')
  class Transport:
   calls=0
   def language(self,values,*,instructions,content):
    self.calls+=1;c=json.loads(content);e=[v['id'] for v in c['evidence']]
    if c['schema']=='seraph.adjustment-assessment-context/1':return json.dumps(dict(schema='seraph.adjustment-assessment-response/2',assessments=[dict(change_index=i,verdict='supported',meaning=(entity_meaning if entity_meaning is not None and change['target']['kind']=='entity' else meaning) if change['patch'] else 'equivalent',evidence_ids=e,reason='Synthetic independent candidate support') for i,change in enumerate(c['changes'])]))
    return json.dumps(dict(schema='seraph.adjustment-proposal/1',changes=[dict(target={k:t[k] for k in ('kind','id','revision')},patch=patch,evidence_ids=e,reason='Synthetic candidate proposal',confidence=.999) for t in c['targets'] if t['kind']=='assertion']+([dict(target={k:t[k] for k in ('kind','id','revision')},patch=entity_patch,evidence_ids=e,reason='Synthetic combined entity proposal',confidence=.99) for t in c['targets'] if t['kind']=='entity'] if entity_patch is not None else [])))
  self.transport=Transport();plans=AdjustmentTasks(f.store,transport=self.transport);evidence=[dict(source_id=s['source_id'],source_revision=1,start=0,end=len(f.store.get_source(f.agent,f.scope,s['source_id'],1)['content'])) for s in sources];plan=plans.enqueue(f.agent,f.scope,entity_ids=ids,assertion_ids=targets,evidence_spans=evidence,model_revision=1);self.assertEqual(plans.run_one(f.agent,f.scope)['state'],'succeeded');assess=AdjustmentAssessmentTasks(f.store,transport=self.transport);job=assess.enqueue(f.agent,f.scope,plan_job_id=plan['id']);self.assertEqual(assess.run_one(f.agent,f.scope)['state'],'succeeded');self.key=job['id']
 def preview(self):return self.api.preview(self.f.agent,self.f.scope,assessment_job_id=self.key)
 def test_changed_meaning_prepares_only_unverified_candidate_without_any_writes(self):
  self.build();before=list(self.f.store.db.iterdump());value=self.preview();self.assertEqual(value['state'],'ready_candidate');self.assertTrue(value['candidate_creation_only']);self.assertTrue(value['independent_review_required']);self.assertFalse(value['automatic_write_authorized']);self.assertFalse(value['knowledge_changed']);self.assertFalse(value['acceptance_changed']);self.assertEqual(self.transport.calls,2);self.assertEqual(before,list(self.f.store.db.iterdump()));self.assertNotIn('corrected service',str(value))
  with self.f.store.transaction(read_only=True):binding=self.api._prepare(self.f.agent,self.f.scope,self.key)
  self.assertEqual(binding['candidates'][0]['body']['object_value']['value'],'corrected');self.assertNotIn('confidence',binding['candidates'][0]);self.assertEqual(len(binding['candidates'][0]['evidence']),1)
 def test_equivalent_text_still_requires_fresh_independent_revision_review(self):
  self.build(change=dict(text='This host runs a service.'),meaning='equivalent');value=self.preview();self.assertEqual(value['state'],'ready_candidate');self.assertTrue(value['independent_review_required'])
 def test_disabled_policy_holds_candidate(self):
  self.build(enabled=False);self.assertEqual(self.preview()['items'][0]['reason'],'ACTION_DISABLED')
 def test_high_model_score_cannot_replace_low_native_confidence(self):
  self.build(confidence=.2);self.assertEqual(self.preview()['items'][0]['reason'],'NATIVE_REVIEW_REQUIRED')
 def test_manual_assertion_lock_is_preserved(self):
  self.build();KnowledgeLocks(self.f.store).set(self.f.admin,self.f.scope,target_kind='assertion',target_id=self.h.assertions[0],locked=True,expected_revision=0,reason='Keep human correction',operation_id='candidate-manual-lock');self.assertEqual(self.preview()['items'][0]['reason'],'MANUAL_LOCK')
 def test_reserved_identity_of_another_assertion_holds_instead_of_merging(self):
  self.build(duplicate=True);self.assertEqual(self.preview()['items'][0]['reason'],'IDENTITY_COLLISION')
 def test_planned_cross_target_collision_holds_both_candidates(self):
  self.build(count=2,all_targets=True,change=lambda ids:dict(subject_id=ids[0],object_value={'type':'string','value':'shared'}));value=self.preview();self.assertEqual(value['state'],'held');self.assertEqual([i['reason'] for i in value['items']],['PLANNED_IDENTITY_COLLISION']*2)
 def test_new_endpoint_must_have_its_own_native_identity_review(self):
  self.build(unverified_endpoint=True,change=lambda ids:dict(subject_id=ids[-1]));self.assertEqual(self.preview()['items'][0]['reason'],'IDENTITY_REVIEW_REQUIRED')
 def test_new_verified_endpoint_uses_existing_native_identity_without_new_entity(self):
  self.build(count=2,change=lambda ids:dict(subject_id=ids[-1],object_value={'type':'string','value':'new'}));self.assertEqual(self.preview()['state'],'ready_candidate')
 def test_unverified_cited_source_cannot_be_dropped_from_proposal_support(self):
  self.build(extra_source=True);self.assertEqual(self.preview()['items'][0]['reason'],'REVIEWED_ORIGINAL_EVIDENCE_REQUIRED')
 def test_invalid_time_interval_remains_candidate_body_hold(self):
  self.build(change=dict(valid_from='2030-01-02T00:00:00Z',valid_until='2030-01-01T00:00:00Z'));self.assertEqual(self.preview()['items'][0]['reason'],'CANDIDATE_BODY_REVIEW_REQUIRED')
 def test_uncertain_meaning_does_not_create_candidate_readiness(self):
  self.build(meaning='uncertain');self.assertEqual(self.preview()['items'][0]['reason'],'SEMANTIC_REVIEW_REQUIRED')
 def test_scope_and_work_permission_are_current_checks(self):
  self.build()
  with self.assertRaises(PlatformError):self.api.preview(self.f.agent,self.f.private,assessment_job_id=self.key)
  self.f.store.set_grants(self.f.admin,self.f.agent.principal_id,self.f.scope,['read'])
  with self.assertRaises(PlatformError):self.preview()

 def test_relation_endpoint_change_uses_existing_verified_entity_and_native_body(self):
  self.build(relation=True,change=lambda ids:dict(object_entity_id=ids[2]));self.assertEqual(self.preview()['state'],'ready_candidate')
  with self.f.store.transaction(read_only=True):binding=self.api._prepare(self.f.agent,self.f.scope,self.key)
  self.assertEqual(binding['candidates'][0]['identity_body']['object_entity_id'],self.h.entities[2]);self.assertNotIn('object_value',binding['candidates'][0]['body'])
 def test_kind_predicate_polarity_qualifiers_episode_and_time_use_core_schema(self):
  self.build(change=dict(kind='hypothesis',predicate='may_run',polarity='negative',qualifiers={'environment':'staging'},episode_id='synthetic-episode',valid_from='2030-01-01T00:00:00Z',valid_until='2030-01-02T00:00:00Z'));self.assertEqual(self.preview()['state'],'ready_candidate')
  with self.f.store.transaction(read_only=True):binding=self.api._prepare(self.f.agent,self.f.scope,self.key)
  body=binding['candidates'][0]['body'];self.assertEqual((body['kind'],body['predicate'],body['polarity'],body['qualifiers'],body['episode_id']),('hypothesis','may_run','negative',{'environment':'staging'},'synthetic-episode'));self.assertEqual(body['valid_from'],'2030-01-01T00:00:00Z')
 def test_accepted_l3_and_original_review_are_unchanged_by_candidate_preparation(self):
  from seraph_platform.review import KnowledgeReview
  self.build(accepted=True);before=[tuple(r) for r in self.f.store.db.execute('SELECT * FROM acceptances')];original=KnowledgeReview(self.f.store).get(self.f.agent,self.f.scope,self.h.assertions[0]);value=self.preview();self.assertEqual(value['state'],'ready_candidate');self.assertFalse(value['acceptance_changed']);self.assertEqual(before,[tuple(r) for r in self.f.store.db.execute('SELECT * FROM acceptances')]);self.assertEqual(original,KnowledgeReview(self.f.store).get(self.f.agent,self.f.scope,self.h.assertions[0]))
