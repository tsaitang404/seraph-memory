"""Separate synthetic evaluation never turns a model verdict into permission."""
import copy,json,unittest
from seraph_platform import PlatformError
from seraph_platform.adjustment_assessment import AdjustmentAssessment,validate
import test_adjustment_views as fixtures

class AdjustmentAssessmentTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.AdjustmentViewTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f
  self.key=self.h.complete();self.calls=[];self.hook=None;outer=self
  class Transport:
   def language(self,config,*,instructions,content):
    outer.assertFalse(outer.f.store.db.in_transaction);context=json.loads(content);outer.calls.append(context)
    if outer.hook:outer.hook()
    return json.dumps(dict(schema='seraph.adjustment-assessment-response/2',assessments=[dict(change_index=i,verdict='supported',meaning='changed',evidence_ids=[context['evidence'][0]['id']],reason='The supplied quote supports this description.') for i in range(len(context['changes']))]))
  self.api=AdjustmentAssessment(self.f.store,transport=Transport())
 def assess(self):return self.api.assess(self.f.agent,self.f.scope,self.key)
 def test_separate_request_excludes_proposer_judgments_and_is_read_only(self):
  before=list(self.f.store.db.iterdump());result=self.assess()
  self.assertEqual(result['assessments'][0]['verdict'],'supported');self.assertFalse(result['automatic_write_authorized']);self.assertFalse(result['knowledge_changed']);self.assertTrue(result['commit_time_recheck_required'])
  self.assertEqual(list(self.f.store.db.iterdump()),before);self.assertEqual(len(self.calls),1)
  change=self.calls[0]['changes'][0];self.assertEqual(set(change),{'target','patch'});self.assertNotIn('Synthetic proposal',json.dumps(self.calls));self.assertNotIn('confidence_hint',json.dumps(self.calls))
 def test_stale_target_refused_before_model(self):
  f=self.f;f.store.revise_entity(f.admin,f.scope,self.h.h.h.entity,name='Changed',description='',expected_revision=1,reason='Concurrent edit',operation_id='assessment-stale')
  with self.assertRaises(PlatformError) as error:self.assess()
  self.assertEqual(error.exception.code,'REVISION_CONFLICT');self.assertEqual(self.calls,[])
 def test_concurrent_target_change_refuses_model_result(self):
  f=self.f;self.hook=lambda:f.store.revise_entity(f.admin,f.scope,self.h.h.h.entity,name='Changed',description='',expected_revision=1,reason='Concurrent edit',operation_id='assessment-race')
  with self.assertRaises(PlatformError):self.assess()
  self.assertEqual(len(self.calls),1);self.assertEqual(f.store.get_entity(f.admin,f.scope,self.h.h.h.entity)['description'],'')
 def test_stopped_source_before_and_during_call_refused(self):
  self.hook=lambda:self.h.stop(self.h.h.h.source['source_id'])
  with self.assertRaises(PlatformError):self.assess()
  self.assertEqual(len(self.calls),1)
  with self.assertRaises(PlatformError):self.assess()
  self.assertEqual(len(self.calls),1)
 def test_permission_revocation_is_rechecked(self):
  f=self.f;self.hook=lambda:f.store.set_grants(f.admin,f.agent.principal_id,f.scope,['read'])
  with self.assertRaises(PlatformError):self.assess()
  self.assertEqual(len(self.calls),1)
 def test_outer_transaction_cross_scope_and_disabled_transport(self):
  with self.f.store.transaction(),self.assertRaises(PlatformError):self.assess()
  with self.assertRaises(PlatformError):self.api.assess(self.f.agent,self.f.private,self.key)
  self.assertEqual(self.calls,[])
  self.api=AdjustmentAssessment(self.f.store)
  with self.assertRaises(PlatformError) as error:self.assess()
  self.assertEqual(error.exception.code,'MODEL_DISABLED')
 def test_policy_change_invalidates_assessment(self):
  from seraph_platform.adjustment_policy import AdjustmentPolicy
  f=self.f;self.hook=lambda:AdjustmentPolicy(f.store).configure(f.admin,f.scope,values=dict(enabled=False,skill_id='memory.adjust'),expected_revision=0,reason='Suspend proposals',operation_id='assessment-off')
  with self.assertRaises(PlatformError):self.assess()
  self.assertEqual(len(self.calls),1)
 def test_closed_response_requires_exact_changes_and_real_evidence(self):
  self.assess();context=self.calls[0];good=dict(schema='seraph.adjustment-assessment-response/2',assessments=[dict(change_index=0,verdict='supported',meaning='changed',evidence_ids=[context['evidence'][0]['id']],reason='Supported by the supplied quote.')])
  mutations=[lambda v:v.update(automatic_write_authorized=True),lambda v:v['assessments'].clear(),lambda v:v['assessments'].append(copy.deepcopy(v['assessments'][0])),lambda v:v['assessments'][0].update(change_index=True),lambda v:v['assessments'][0].update(evidence_ids=['invented']),lambda v:v['assessments'][0].update(evidence_ids=[]),lambda v:v['assessments'][0].update(confidence=1),lambda v:v['assessments'][0].update(verdict='approved'),lambda v:v['assessments'][0].update(reason='password=synthetic-secret')]
  for mutate in mutations:
   value=copy.deepcopy(good);mutate(value)
   with self.assertRaises(PlatformError):validate(json.dumps(value),context)
  for raw in ('{"schema":1,"schema":2}', 'x'*65537,'{"schema":NaN}'):
   with self.assertRaises(PlatformError):validate(raw,context)
  for verdict in ('unsupported','uncertain'):
   value=copy.deepcopy(good);value['assessments'][0].update(verdict=verdict,evidence_ids=[])
   self.assertEqual(validate(json.dumps(value),context)[0]['verdict'],verdict)

 def test_model_configuration_change_during_assessment_refuses_result(self):
  from seraph_platform.models import ModelConfiguration
  from test_model_transport import configuration
  f=self.f;self.hook=lambda:ModelConfiguration(f.store).configure(f.admin,f.scope,values=configuration(),expected_revision=1,reason='Concurrent model setting',operation_id='assessment-model-change')
  with self.assertRaises(PlatformError) as error:self.assess()
  self.assertEqual(error.exception.code,'REVISION_CONFLICT');self.assertEqual(len(self.calls),1)
 def test_invalid_provider_response_does_not_write_knowledge_or_receipts(self):
  class Broken:
   def language(self,*args,**kwargs):return '{"schema":"seraph.adjustment-assessment-response/2","assessments":[]}'
  self.api=AdjustmentAssessment(self.f.store,transport=Broken());before=list(self.f.store.db.iterdump())
  with self.assertRaises(PlatformError) as error:self.assess()
  self.assertEqual(error.exception.code,'ADJUSTMENT_ASSESSMENT_INVALID');self.assertEqual(list(self.f.store.db.iterdump()),before)

 def test_support_does_not_imply_equivalent_meaning(self):
  self.assess();context=self.calls[0]
  value=dict(schema='seraph.adjustment-assessment-response/2',assessments=[dict(change_index=0,verdict='supported',meaning='changed',evidence_ids=[context['evidence'][0]['id']],reason='The quote supports adding information, not mere rewording.')])
  result=validate(json.dumps(value),context);self.assertEqual(result[0]['meaning'],'changed');self.assertFalse(result[0]['automatic_write_authorized'])
  value['assessments'][0]['meaning']='equivalent'
  with self.assertRaises(PlatformError):validate(json.dumps(value),context)
  value['assessments'][0]['meaning']='uncertain'
  self.assertEqual(validate(json.dumps(value),context)[0]['meaning'],'uncertain')
 def test_meaning_is_required_and_legacy_responses_are_not_upgraded(self):
  self.assess();context=self.calls[0];good=dict(schema='seraph.adjustment-assessment-response/2',assessments=[dict(change_index=0,verdict='supported',meaning='changed',evidence_ids=[context['evidence'][0]['id']],reason='Grounded added information.')])
  for mutate in (lambda v:v['assessments'][0].pop('meaning'),lambda v:v['assessments'][0].update(meaning=True),lambda v:v['assessments'][0].update(meaning='approved'),lambda v:v.update(schema='seraph.adjustment-assessment-response/1')):
   value=copy.deepcopy(good);mutate(value)
   with self.assertRaises(PlatformError):validate(json.dumps(value),context)
 def test_equivalence_can_be_reported_for_nonempty_original_without_write_authority(self):
  self.assess();context=copy.deepcopy(self.calls[0]);context['targets'][0]['fields']['description']='A host runs one service.'
  raw=json.dumps(dict(schema='seraph.adjustment-assessment-response/2',assessments=[dict(change_index=0,verdict='supported',meaning='equivalent',evidence_ids=[context['evidence'][0]['id']],reason='Synthetic equivalent wording observation.')]))
  value=validate(raw,context)[0];self.assertEqual(value['meaning'],'equivalent');self.assertFalse(value['automatic_write_authorized'])
