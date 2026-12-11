"""Synthetic source observations do not change facts or inherit source instructions."""
import json,unittest
from unittest.mock import patch
from seraph_platform import PlatformError
from seraph_platform.core import request_authority
from seraph_platform.models import ModelConfiguration
from seraph_platform.coalescence_extension_assessment import ExtensionAssessment,validate
from test_model_transport import configuration
import test_coalescence_evidence_extensions as fixtures

class ExtensionAssessmentTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.PendingExtensionsTests();self.addCleanup(self.h.doCleanups);self.h.setUp();self.store=self.h.store;self.admin=self.h.admin;self.agent=self.h.agent;self.scope=self.h.scope;self.calls=[];self.hook=None;self.raw=None
  self.source=self.store.record_source(self.admin,self.scope,system='synthetic.source-assessment',external_id='current',content='The host state is ready. It is reachable.',operation_id='assessment-new-source')['source_id'];self.entry=self.h.api.record(self.agent,self.scope,body=self.h.body,source_id=self.source,source_revision=1,reason='Synthetic source pending review',operation_id='assessment-new-extension');self.store.set_grants(self.admin,self.agent.principal_id,self.scope,['read','write','work']);outer=self
  class Transport:
   def language(self,values,*,instructions,content):
    outer.assertFalse(outer.store.db.in_transaction);context=json.loads(content);outer.calls.append(context)
    if outer.hook:outer.hook()
    return outer.raw if outer.raw is not None else json.dumps(outer.response(context))
  self.transport=Transport();self.api=ExtensionAssessment(self.store,transport=self.transport)
 def response(self,context):return dict(schema='seraph.extension-assessment-response/1',extension_id=context['extension_id'],source_id=context['source']['source_id'],source_revision=context['source']['source_revision'],verdict='supports',quotes=['The host state is ready.'],reason='Synthetic exact source support only')
 def assess(self):return self.api.assess(self.agent,self.scope,extension_id=self.entry['extension_id'])
 def snapshot(self):return list(self.store.db.iterdump())
 def test_source_support_observation_is_read_only_and_never_an_approval(self):
  before=self.snapshot();value=self.assess();self.assertEqual(value['observation']['verdict'],'supports');self.assertFalse(value['evidence_approved']);self.assertFalse(value['evidence_appended']);self.assertFalse(value['independent_support_created']);self.assertFalse(value['provider_execution_proven']);self.assertEqual(before,self.snapshot());self.assertEqual(len(self.calls),1)
 def test_response_rejects_invented_source_quote_or_confidence_and_duplicate_json(self):
  self.assess();context=self.calls[0]
  mutations=[dict(source_id='invented'),dict(extension_id='invented'),dict(source_revision=True),dict(quotes=['not in the source']),dict(quotes=[]),dict(confidence=1),dict(reason='password=synthetic-private')]
  for change in mutations:
   with self.subTest(change=change),self.assertRaises(PlatformError):validate(json.dumps(self.response(context)|change),context)
  with self.assertRaises(PlatformError):validate('{"schema":1,"schema":2}',context)
 def test_contradiction_and_insufficiency_are_observations_not_actions(self):
  self.assess();context=self.calls[0]
  for verdict in ('contradicts','insufficient'):
   value=self.response(context)|dict(verdict=verdict)
   if verdict=='insufficient':value['quotes']=[]
   self.assertEqual(validate(json.dumps(value),context)['verdict'],verdict)
 def test_model_change_during_request_refuses_result(self):
  self.hook=lambda:ModelConfiguration(self.store).configure(self.admin,self.scope,values=configuration(),expected_revision=1,reason='Synthetic model change',operation_id='extension-model-change')
  with self.assertRaises(PlatformError):self.assess()
  self.assertEqual(len(self.calls),1)
 def test_adoption_pause_during_request_refuses_result(self):
  from seraph_platform.coalescence_adoption_states import CoalescenceAdoptionStates
  self.hook=lambda:CoalescenceAdoptionStates(self.store).set(self.admin,self.scope,adoption_id=self.entry['adoption_id'],expected_revision=0,state='paused',reason='Synthetic source review hold',operation_id='assessment-pause-adoption',confirm_state=True)
  with self.assertRaises(PlatformError):self.assess()
  self.assertEqual(len(self.calls),1)
 def test_scope_read_and_work_are_checked_without_admin_impersonation(self):
  before=self.snapshot()
  with request_authority([self.scope],['read']),self.assertRaises(PlatformError):self.assess()
  with self.store.transaction(),self.assertRaises(PlatformError):self.assess()
  self.assertEqual(before,self.snapshot());self.assertEqual(self.calls,[])
 def test_source_limit_and_disabled_default_never_make_provider_call(self):
  before=self.snapshot()
  with patch('seraph_platform.coalescence_extension_assessment.MAX_SOURCE_BYTES',1),self.assertRaises(PlatformError):self.assess()
  with self.assertRaises(PlatformError) as caught:ExtensionAssessment(self.store).assess(self.agent,self.scope,extension_id=self.entry['extension_id'])
  self.assertEqual(caught.exception.code,'MODEL_DISABLED');self.assertEqual(self.calls,[]);self.assertEqual(before,self.snapshot())
