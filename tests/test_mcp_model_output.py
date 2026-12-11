"""Model metadata wire contracts never claim provider availability or resolve credentials."""
import copy,unittest
from dataclasses import replace
from unittest.mock import patch
import test_mcp_knowledge_output as fixtures
import test_mcp_record_output as wire
from seraph_platform import PlatformError
from seraph_platform.tool_outputs import validate,metadata
from test_model_transport import configuration

class ModelOutputTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.KnowledgeOutputTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f
 def owner(self):return patch.object(self.f.service,'credentials',tuple(replace(c,principal_id=self.f.owner.principal_id) for c in self.f.service.credentials))
 def args(self,values=None,revision=0,operation='model-output-configure'):
  return dict(values=values or configuration(),expected_revision=revision,reason='Synthetic model metadata',operation_id=operation)
 def save(self,args):
  with self.owner():return self.h.rpc('model_configuration_configure',args)
 def snapshot(self):return list(self.f.store.db.iterdump())
 def invalid(self,value,name='model_configuration_get',args=None):
  with self.assertRaises(PlatformError) as error:validate(name,value,arguments=args)
  self.assertEqual(error.exception.code,'OUTPUT_CONTRACT_INVALID')
 def test_unconfigured_read_is_exact_readonly_in_modern_and_legacy_protocols(self):
  before=self.snapshot()
  for version in ('2025-11-25','2025-03-26'):
   self.assertEqual(self.h.rpc('model_configuration_get',version=version),dict(revision=0,embedding_generation=0,values=None))
  self.assertEqual(self.snapshot(),before);self.assertTrue(metadata('model_configuration_get')['annotations']['readOnlyHint'])
 def test_configure_and_read_keep_only_references_without_model_or_embedding_calls(self):
  values=configuration('https://provider.invalid/v1/');values['language'].update(auth='bearer',credential_ref='secret://models/language',protocol='codex-responses')
  values['embedding'].update(auth='bearer',credential_ref='secret://models/embedding')
  with patch('seraph_platform.models.ModelTransport.language',side_effect=AssertionError('Metadata must not execute language model')),patch('seraph_platform.models.ModelTransport.embedding',side_effect=AssertionError('Metadata must not embed')):
   result=self.save(self.args(values));before=self.snapshot();read=self.h.rpc('model_configuration_get');self.assertEqual(self.snapshot(),before)
  self.assertEqual(result,read);self.assertEqual(read['values']['language']['endpoint'],'https://provider.invalid/v1')
  self.assertEqual(read['values']['language']['credential_ref'],'secret://models/language')
  self.assertEqual((read['revision'],read['embedding_generation']),(1,1));self.assertNotIn('model_available',read)
  self.assertFalse(metadata('model_configuration_configure')['annotations']['readOnlyHint'])
 def test_generation_changes_only_when_embedding_space_changes(self):
  self.save(self.args());values=configuration();values['language']['max_output']=200
  second=self.save(self.args(values,1,'model-output-language'));self.assertEqual(second['embedding_generation'],1)
  values['embedding']['batch_size']=8
  third=self.save(self.args(values,2,'model-output-batch'));self.assertEqual(third['embedding_generation'],1)
  values['embedding']['model']='new-synthetic-embedding'
  fourth=self.save(self.args(values,3,'model-output-space'));self.assertEqual((fourth['revision'],fourth['embedding_generation']),(4,2))
 def test_exact_old_receipt_replay_does_not_restore_old_configuration(self):
  args=self.args();old=self.save(args);values=configuration();values['language']['model']='new-language'
  self.save(self.args(values,1,'model-output-next'));before=self.snapshot()
  with self.owner():self.assertEqual(self.h.rpc('model_configuration_configure',args,version='2025-03-26'),old)
  self.assertEqual(self.snapshot(),before);self.assertEqual(self.h.rpc('model_configuration_get')['revision'],2)
 def test_typed_wrong_generation_rolls_back_config_history_receipt_and_events(self):
  self.save(self.args());values=configuration();values['embedding']['model']='new-space';args=self.args(values,1,'model-output-rollback')
  original,description=self.f.service.tools['model_configuration_configure']
  def broken(*a,**kw):return dict(original(*a,**kw),embedding_generation=1)
  self.f.service.tools['model_configuration_configure']=(broken,description);before=self.snapshot()
  try:
   with self.owner():result=wire.RecordOutputTests.raw(self,'model_configuration_configure',args)
   self.assertTrue(result['isError']);self.assertEqual(result['content'][0]['text'],'OUTPUT_CONTRACT_INVALID');self.assertNotIn('structuredContent',result);self.assertEqual(self.snapshot(),before)
  finally:self.f.service.tools['model_configuration_configure']=(original,description)
  self.assertEqual(self.save(args)['embedding_generation'],2)
 def test_invalid_metadata_packet_fails_closed_without_returning_partial_settings(self):
  value=self.save(self.args())
  for changes in ({'revision':0},{'embedding_generation':0},{'embedding_generation':2},{'values':None}):
   bad=copy.deepcopy(value);bad.update(changes);self.invalid(bad)
  for purpose,key,new in (('language','endpoint','http://remote.invalid/v1'),('embedding','credential_ref','raw-synthetic-secret'),('language','timeout',True)):
   bad=copy.deepcopy(value);bad['values'][purpose][key]=new;self.invalid(bad)
  original,description=self.f.service.tools['model_configuration_get']
  self.f.service.tools['model_configuration_get']=(lambda *a,**kw:dict(original(*a,**kw),embedding_generation=0),description)
  try:
   result=wire.RecordOutputTests.raw(self,'model_configuration_get',{});self.assertTrue(result['isError']);self.assertNotIn('structuredContent',result)
  finally:self.f.service.tools['model_configuration_get']=(original,description)
 def test_admin_cas_and_read_permissions_preserve_state(self):
  before=self.snapshot();self.assertTrue(wire.RecordOutputTests.raw(self,'model_configuration_configure',self.args())['isError']);self.assertEqual(self.snapshot(),before)
  self.save(self.args());before=self.snapshot()
  with self.owner():self.assertTrue(wire.RecordOutputTests.raw(self,'model_configuration_configure',self.args(operation='model-output-stale'))['isError'])
  self.assertEqual(self.snapshot(),before)
  self.f.store.set_grants(self.f.owner,self.f.agent.principal_id,self.f.scope,[]);before=self.snapshot()
  self.assertTrue(wire.RecordOutputTests.raw(self,'model_configuration_get',{})['isError']);self.assertEqual(self.snapshot(),before)
