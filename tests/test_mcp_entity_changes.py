"""Actual protocol corrections retain atomic output and native receipt checks."""
import unittest
import test_mcp_adjustment_execution as fixtures
from seraph_platform.adjustment_policy import AdjustmentPolicy,DEFAULTS,HIGH_IMPACT_DEFAULTS
from seraph_platform.promotion import Promotion,DEFAULTS as PROMOTION_DEFAULTS

class EntityChangeWireTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.AdjustmentExecutionWireTests()
  def prepare():
   f=self.h.h.f
   AdjustmentPolicy(f.store).configure(f.admin,f.scope,values=dict(DEFAULTS,high_impact=dict(HIGH_IMPACT_DEFAULTS,rename=True)),expected_revision=0,reason='Synthetic intent',operation_id='wire-high-policy')
   Promotion(f.store).policy_configure(f.admin,f.scope,values=dict(PROMOTION_DEFAULTS,min_independent_sources=1),expected_revision=0,reason='Synthetic review policy',operation_id='wire-source-policy')
   self.h.h.build(support_field='name',support_value='Renamed host')
  self.h.prepare=prepare;self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f
 def preview(self):return self.h.rpc('adjustment_entity_preview',dict(assessment_job_id=self.h.h.key))
 def args(self,p):return dict(assessment_job_id=self.h.h.key,expected_digest=p['input_digest'],operation_id='wire-native-entity-change')
 def test_three_protocols_preview_then_real_revision_and_exact_retry(self):
  before=self.h.snapshot();packets=[self.h.rpc('adjustment_entity_preview',dict(assessment_job_id=self.h.h.key),version=v) for v in ('2025-11-25','2025-06-18','2025-03-26')];self.assertEqual(packets,[packets[0]]*3);self.assertEqual(self.h.snapshot(),before)
  value=self.h.rpc('adjustment_entity_apply',self.args(packets[0]));self.assertTrue(value['knowledge_changed']);self.assertEqual(value['items'][0]['revision'],3);saved=self.h.snapshot();self.assertEqual(self.h.rpc('adjustment_entity_apply',self.args(packets[0]),version='2025-03-26'),value);self.assertEqual(self.h.snapshot(),saved)
 def test_modified_write_output_rolls_back_revisions_and_receipts(self):
  p=self.preview();name='adjustment_entity_apply';original,description=self.h.service.tools[name];before=self.h.snapshot()
  def broken(*a,**kw):
   value=original(*a,**kw);value['items'][0]['target']['id']='wrong';return value
  self.h.service.tools[name]=(broken,description)
  try:
   result=self.h.raw(name,self.args(p));self.assertTrue(result['isError']);self.assertEqual(result['content'][0]['text'],'OUTPUT_CONTRACT_INVALID');self.assertEqual(self.h.snapshot(),before)
  finally:self.h.service.tools[name]=(original,description)
 def test_write_permission_revocation_rejects_without_revision(self):
  p=self.preview();f=self.f;f.store.set_grants(f.admin,f.agent.principal_id,f.scope,['read','work']);before=self.h.snapshot();self.assertTrue(self.h.raw('adjustment_entity_apply',self.args(p))['isError']);self.assertEqual(self.h.snapshot(),before)
 def test_catalog_capabilities_and_preview_authority_contract(self):
  credential=self.h.service.authenticate('Bearer '+self.h.token);rows={r['name']:r for r in self.h.service.native_descriptors(credential,scope_id=self.f.scope)}
  self.assertTrue(rows['adjustment_entity_preview']['annotations']['readOnlyHint']);self.assertFalse(rows['adjustment_entity_apply']['annotations']['readOnlyHint'])
  caps=self.h.rpc('memory_capabilities');self.assertIn('adjustment_entity_apply',{r['name'] for r in caps['groups']['L2']})
 def test_forged_preview_authority_and_scope_are_rejected(self):
  name='adjustment_entity_preview';original,description=self.h.service.tools[name];before=self.h.snapshot()
  for extra in ({'automatic_write_authorized':True},{'scope_id':self.f.private},{'assessment_job_id':'wrong'}):
   self.h.service.tools[name]=(lambda *a,**kw:{**original(*a,**kw),**extra},description)
   try:self.assertTrue(self.h.raw(name,dict(assessment_job_id=self.h.h.key))['isError'])
   finally:self.h.service.tools[name]=(original,description)
  self.assertEqual(self.h.snapshot(),before)
 def test_wrong_input_digest_never_writes_or_records_success(self):
  p=self.preview();args=self.args(p);args['expected_digest']='0'*64;before=self.h.snapshot();self.assertTrue(self.h.raw('adjustment_entity_apply',args)['isError']);self.assertEqual(self.h.snapshot(),before)
