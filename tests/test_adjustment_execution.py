"""Actual native revisions require current policy, locks, provenance and review."""
import json,unittest
from unittest.mock import patch
import test_platform_core as fixtures
from test_model_transport import configuration
from seraph_platform import PlatformError
from seraph_platform.models import ModelConfiguration
from seraph_platform.adjustment_tasks import AdjustmentTasks
from seraph_platform.adjustment_assessment_tasks import AdjustmentAssessmentTasks
from seraph_platform.adjustment_execution import AdjustmentExecution
from seraph_platform.adjustment_policy import AdjustmentPolicy,DEFAULTS,EXECUTION_DEFAULTS
from seraph_platform.review import KnowledgeReview
from seraph_platform.trust import EvidenceTrust
from seraph_platform.knowledge_locks import KnowledgeLocks

class AdjustmentExecutionTests(unittest.TestCase):
 def setUp(self):
  self.f=fixtures.PlatformCase();self.f.setUp();self.addCleanup(self.f.doCleanups);self.api=AdjustmentExecution(self.f.store);self.calls=[]
 def build(self,*,confidence=.9,meaning='equivalent',identity=True,description_enabled=True,count=1,hold=False,rename=False,accepted=False,include_assertions=True,new_description='This host runs a service.',valid_until=None,tag_additions=None,initial_tags=None,tags_enabled=True,mixed=False,alias_additions=None,initial_aliases=None,aliases_enabled=True,support_field=None,support_value=None):
  f=self.f;ModelConfiguration(f.store).configure(f.admin,f.scope,values=configuration(),expected_revision=0,reason='Synthetic execution model',operation_id='execution-model')
  if not description_enabled or not tags_enabled or not aliases_enabled:AdjustmentPolicy(f.store).configure(f.admin,f.scope,values=dict(DEFAULTS,execution=dict(EXECUTION_DEFAULTS,auto_description=description_enabled,auto_tags=tags_enabled,auto_aliases=aliases_enabled)),expected_revision=0,reason='Disable description action',operation_id='execution-policy')
  original='A host runs a service.' if support_field is None else 'Verified entity '+support_field+' is '+support_value+'.';source=f.source(content=original);self.source=source;trust=EvidenceTrust(f.store)
  trust.source_attest(f.admin,f.scope,source['source_id'],source_revision=1,expected_attestation_revision=0,status='verified',origin_family='synthetic-original',origin_ref='synthetic-observation',reason='Reviewed original observation',operation_id='execution-source-proof')
  self.entities=[];self.assertions=[]
  for i in range(count):
   entity=f.store.create_entity(f.admin,f.scope,namespace='execution-fixture',external_key=str(i),type_key='host',name='Host '+str(i),operation_id='execution-entity-'+str(i))['entity_id'];self.entities.append(entity)
   f.store.revise_entity(f.admin,f.scope,entity,name='Host '+str(i),description=original,expected_revision=1,reason='Original human description',operation_id='execution-original-'+str(i))
   if identity:trust.identity_attest(f.admin,f.scope,entity,entity_revision=2,expected_attestation_revision=0,status='verified',namespace='execution-fixture',external_key=str(i),reason='Independent identity review',operation_id='execution-identity-'+str(i))
   if initial_tags is not None:
    from seraph_platform.knowledge_views import KnowledgeViews
    KnowledgeViews(f.store).tags_set(f.admin,f.scope,entity_id=entity,tags=initial_tags,expected_revision=0,reason='Synthetic existing labels',operation_id='execution-labels-'+str(i))
   if initial_aliases is not None:
    from seraph_platform.entity_aliases import EntityAliases
    EntityAliases(f.store).set(f.admin,f.scope,entity_id=entity,aliases=initial_aliases,expected_revision=0,reason='Synthetic existing aliases',operation_id='execution-aliases-'+str(i))
   claim=f.store.create_assertion(f.admin,f.scope,body=dict(text=original,subject_id=entity,predicate={'name':'seraph.entity.name','type_key':'seraph.entity.type'}.get(support_field,'runs'),object_value={'type':'string','value':support_value if support_field else 'service'},**({'valid_until':valid_until} if valid_until else {})),source_id=source['source_id'],source_revision=1,operation_id='execution-assertion-'+str(i))['assertion_id'];self.assertions.append(claim)
   KnowledgeReview(f.store).assess(f.admin,f.scope,claim,assertion_revision=1,expected_review_revision=0,status='verified',confidence=confidence,evidence=[dict(source_id=source['source_id'],source_revision=1)],reason='Independent native fact review',operation_id='execution-review-'+str(i))
   if hold:f.store.accept(f.admin,f.scope,claim,assertion_revision=1,expected_assertion_revision=1,expected_acceptance_revision=0,status='retracted',reason='Manual hold',operation_id='execution-hold-'+str(i))
   if accepted:f.store.accept(f.admin,f.scope,claim,assertion_revision=1,expected_assertion_revision=1,expected_acceptance_revision=0,status='accepted',reason='Manual accepted fixture',operation_id='execution-accepted-'+str(i))
  outer=self
  class Transport:
   def language(self,config,*,instructions,content):
    outer.assertFalse(f.store.db.in_transaction);context=json.loads(content);outer.calls.append(context['schema'])
    if context['schema']=='seraph.adjustment-context/3':
     proposed={}
     if tag_additions is not None:proposed['add_tags']=tag_additions
     if alias_additions is not None:proposed['add_aliases']=alias_additions
     if mixed or not proposed:proposed['description']=new_description
     if rename:proposed={'name':'Renamed host'}
     if support_field:proposed={support_field:support_value}
     return json.dumps(dict(schema='seraph.adjustment-proposal/1',changes=[dict(target={k:t[k] for k in ('kind','id','revision')},patch=proposed,evidence_ids=[context['evidence'][0]['id']],reason='Synthetic rewording',confidence=.999) for t in context['targets'] if t['kind']=='entity']))
    return json.dumps(dict(schema='seraph.adjustment-assessment-response/2',assessments=[dict(change_index=i,verdict='supported',meaning=meaning,evidence_ids=[context['evidence'][0]['id']],reason='Synthetic meaning assessment') for i in range(len(context['changes']))]))
  transport=Transport();self.transport=transport;tasks=AdjustmentTasks(f.store,transport=transport);plan=tasks.enqueue(f.agent,f.scope,entity_ids=self.entities,assertion_ids=self.assertions if include_assertions else [],evidence_spans=[dict(source_id=source['source_id'],source_revision=1,start=0,end=len(original))],model_revision=1);self.assertEqual(tasks.run_one(f.agent,f.scope)['state'],'succeeded')
  assessments=AdjustmentAssessmentTasks(f.store,transport=transport);job=assessments.enqueue(f.agent,f.scope,plan_job_id=plan['id']);self.assertEqual(assessments.run_one(f.agent,f.scope)['state'],'succeeded');self.key=job['id']
 def preview(self):return self.api.preview(self.f.agent,self.f.scope,assessment_job_id=self.key)
 def apply(self,preview=None,operation='native-adjustment'):
  preview=self.preview() if preview is None else preview
  return self.api.apply(self.f.agent,self.f.scope,assessment_job_id=self.key,expected_digest=preview['input_digest'],operation_id=operation)
 def test_real_description_revision_uses_native_review_not_model_score_and_replays(self):
  self.build();f=self.f;before=[tuple(r) for r in f.store.db.execute('SELECT * FROM assertion_revisions')];preview=self.preview()
  self.assertEqual(preview['items'][0]['action'],'apply');self.assertEqual(preview['items'][0]['confidence'],.9);self.assertFalse(preview['automatic_write_authorized']);self.assertEqual(len(self.calls),2)
  result=self.apply(preview);self.assertTrue(result['knowledge_changed']);self.assertFalse(result['model_called']);self.assertEqual(result['items'][0]['revision'],3)
  entity=f.store.get_entity(f.agent,f.scope,self.entities[0]);self.assertEqual(entity['description'],'This host runs a service.');self.assertEqual(entity['name'],'Host 0');self.assertEqual([tuple(r) for r in f.store.db.execute('SELECT * FROM assertion_revisions')],before);self.assertEqual(f.store.db.execute('SELECT COUNT(*) FROM acceptances').fetchone()[0],0)
  snapshot=list(f.store.db.iterdump());self.assertEqual(self.apply(preview),result);self.assertEqual(list(f.store.db.iterdump()),snapshot);self.assertEqual(len(self.calls),2)
  with self.assertRaises(PlatformError):self.apply(preview,operation='stale-native-adjustment')
 def test_confidence_below_threshold_does_not_follow_model_self_score(self):
  self.build(confidence=.8);value=self.preview();self.assertEqual(value['items'][0]['reason'],'CONFIDENCE_BELOW_THRESHOLD');self.assertFalse(self.apply(value)['knowledge_changed']);self.assertEqual(self.f.store.get_entity(self.f.agent,self.f.scope,self.entities[0])['current_revision'],2)
 def test_supported_new_meaning_is_held(self):
  self.build(meaning='changed');value=self.preview();self.assertEqual(value['items'][0]['reason'],'MEANING_EQUIVALENCE_REQUIRED');self.assertFalse(self.apply(value)['knowledge_changed'])
 def test_identity_and_action_workflows_are_not_bypassed(self):
  self.build(rename=True);value=self.preview();self.assertEqual(value['items'][0]['reason'],'ACTION_WORKFLOW_REQUIRED');self.assertFalse(self.apply(value)['knowledge_changed'])
 def test_disabled_action_is_held(self):
  self.build(description_enabled=False);self.assertEqual(self.preview()['items'][0]['reason'],'ACTION_DISABLED');self.assertFalse(self.apply()['knowledge_changed'])
 def test_unverified_identity_is_held_even_with_high_model_and_native_score(self):
  self.build(identity=False,confidence=1);self.assertEqual(self.preview()['items'][0]['reason'],'NATIVE_ELIGIBILITY_REQUIRED');self.assertFalse(self.apply()['knowledge_changed'])
 def test_lock_between_preview_and_commit_rejects_old_digest(self):
  self.build();old=self.preview();f=self.f
  KnowledgeLocks(f.store).set(f.admin,f.scope,target_kind='entity',target_id=self.entities[0],locked=True,expected_revision=0,reason='Preserve manual knowledge',operation_id='execution-lock')
  with self.assertRaises(PlatformError) as error:self.apply(old)
  self.assertEqual(error.exception.code,'REVISION_CONFLICT');new=self.preview();self.assertEqual(new['items'][0]['reason'],'MANUAL_LOCK');self.assertFalse(self.apply(new,operation='held-native-adjustment')['knowledge_changed'])
 def test_supporting_assertion_lock_is_honored(self):
  self.build();f=self.f;KnowledgeLocks(f.store).set(f.admin,f.scope,target_kind='assertion',target_id=self.assertions[0],locked=True,expected_revision=0,reason='Preserve relation',operation_id='execution-assertion-lock')
  self.assertEqual(self.preview()['items'][0]['reason'],'MANUAL_LOCK');self.assertFalse(self.apply()['knowledge_changed'])
 def test_permission_revocation_and_cross_scope_do_not_change_knowledge(self):
  self.build();f=self.f;old=self.preview();before=list(f.store.db.iterdump())
  with self.assertRaises(PlatformError):self.api.apply(f.agent,f.private,assessment_job_id=self.key,expected_digest=old['input_digest'],operation_id='private-execution')
  self.assertEqual(list(f.store.db.iterdump()),before);f.store.set_grants(f.admin,f.agent.principal_id,f.scope,['read','work']);before=list(f.store.db.iterdump())
  with self.assertRaises(PlatformError):self.apply(old)
  self.assertEqual(list(f.store.db.iterdump()),before)
 def test_native_failure_after_second_revision_rolls_back_entire_batch(self):
  self.build(count=2);old=self.preview();self.assertTrue(all(i['action']=='apply' for i in old['items']));f=self.f;before=list(f.store.db.iterdump());native=f.store.revise_entity;calls=[]
  def broken(*args,**kwargs):
   result=native(*args,**kwargs);calls.append(1)
   if len(calls)==2:raise RuntimeError('Synthetic failure after native revision')
   return result
  with patch.object(f.store,'revise_entity',side_effect=broken),self.assertRaises(RuntimeError):self.apply(old)
  self.assertEqual(list(f.store.db.iterdump()),before);self.assertTrue(self.apply(old)['knowledge_changed'])

 def test_manual_acceptance_hold_prevents_automatic_rewording(self):
  self.build(hold=True);preview=self.preview();self.assertEqual(preview['items'][0]['reason'],'MANUAL_OR_ACCEPTANCE_HOLD');self.assertFalse(self.apply(preview)['knowledge_changed'])
 def test_l3_dependent_entity_still_requires_accept_permission(self):
  self.build(accepted=True);f=self.f;preview=self.preview();before=list(f.store.db.iterdump())
  with self.assertRaises(PlatformError):self.apply(preview)
  self.assertEqual(list(f.store.db.iterdump()),before)
  f.store.set_grants(f.admin,f.agent.principal_id,f.scope,['read','write','work','accept']);result=self.apply(preview)
  self.assertTrue(result['knowledge_changed']);self.assertEqual(f.store.db.execute('SELECT COUNT(*) FROM acceptance_history').fetchone()[0],1)
 def test_entity_only_proposal_cannot_borrow_unbound_review_confidence(self):
  self.build(include_assertions=False);preview=self.preview();self.assertEqual(preview['items'][0]['reason'],'NATIVE_REVIEW_REQUIRED');self.assertFalse(self.apply(preview)['knowledge_changed'])
 def test_no_change_plan_records_no_new_entity_revision(self):
  self.build(new_description='A host runs a service.');f=self.f;preview=self.preview();self.assertEqual(preview['items'][0]['action'],'no_change');before=[tuple(r) for r in f.store.db.execute('SELECT * FROM entity_revisions')]
  self.assertFalse(self.apply(preview)['knowledge_changed']);self.assertEqual([tuple(r) for r in f.store.db.execute('SELECT * FROM entity_revisions')],before)
 def test_verification_threshold_change_invalidates_old_execution_digest(self):
  from seraph_platform.automation import AutomationPolicy
  self.build();f=self.f;old=self.preview()
  AutomationPolicy(f.store).configure(f.admin,f.scope,values=dict(auto_verify=True,verify_below=.9),expected_revision=0,reason='Stricter verification threshold',operation_id='execution-verification-policy')
  with self.assertRaises(PlatformError):self.apply(old)
  current=self.preview();self.assertEqual(current['items'][0]['reason'],'THRESHOLD_ORDER');self.assertFalse(self.apply(current,operation='execution-threshold-held')['knowledge_changed'])
 def test_source_stop_between_preview_and_apply_is_fail_closed(self):
  from seraph_platform.forgetting_requests import ForgettingRequests
  from seraph_platform.forgetting_stop import ForgettingStop
  self.build();f=self.f;old=self.preview();requests=ForgettingRequests(f.store);review=requests.plans.preview(f.admin,f.scope,source_id=self.source['source_id'])
  record=requests.record(f.admin,f.scope,review=review,reason='Synthetic original-source stop',operation_id='execution-stop-record',confirm_record_only=True)
  ForgettingStop(requests).apply(f.admin,f.scope,request_id=record['receipt']['request_id'],expected_revision=1,review=review,reason='Synthetic local stop',operation_id='execution-stop',confirm_local_stop=True)
  before=list(f.store.db.iterdump())
  with self.assertRaises(PlatformError):self.apply(old)
  self.assertEqual(list(f.store.db.iterdump()),before)

 def test_expiry_during_native_batch_rolls_back_revision_and_receipts(self):
  self.build(valid_until='1970-01-01T00:16:41Z');f=self.f;old=self.preview();self.assertEqual(old['items'][0]['action'],'apply');before=list(f.store.db.iterdump());native=f.store.revise_entity
  def crosses_boundary(*args,**kwargs):
   result=native(*args,**kwargs);f.clock.now+=2;return result
  with patch.object(f.store,'revise_entity',side_effect=crosses_boundary),self.assertRaises(PlatformError) as error:self.apply(old)
  self.assertEqual(error.exception.code,'REVISION_CONFLICT');self.assertEqual(list(f.store.db.iterdump()),before)
 def test_lock_created_inside_native_effect_rolls_back_entire_transaction(self):
  self.build();f=self.f;old=self.preview();before=list(f.store.db.iterdump());native=f.store.revise_entity
  def interrupted(*args,**kwargs):
   result=native(*args,**kwargs);KnowledgeLocks(f.store).set(f.admin,f.scope,target_kind='entity',target_id=self.entities[0],locked=True,expected_revision=0,reason='Synthetic interleaved lock',operation_id='execution-interleaved-lock');return result
  with patch.object(f.store,'revise_entity',side_effect=interrupted),self.assertRaises(PlatformError) as error:self.apply(old)
  self.assertEqual(error.exception.code,'REVISION_CONFLICT');self.assertEqual(list(f.store.db.iterdump()),before)
