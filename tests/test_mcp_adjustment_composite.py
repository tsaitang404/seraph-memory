"""Actual MCP composite calls retain role ceilings, closed outputs and atomicity."""
import copy,unittest
from dataclasses import replace
import test_mcp_adjustment_execution as wire
import test_adjustment_composite_preparation as fixtures
from seraph_platform.tool_outputs import validate
from seraph_platform import PlatformError

class CompositeWireTests(unittest.TestCase):
 def setUp(self):
  self.h=wire.AdjustmentExecutionWireTests()
  def prepare():
   self.c=fixtures.CompositePreparationTests();self.c.setUp();self.addCleanup(self.c.doCleanups);self.c.build(**getattr(self,'prepare_options',{}));self.h.h=self.c.h.h.h
  self.h.prepare=prepare;self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f
 def preview(self):return self.h.rpc('adjustment_composite_preview',dict(assessment_job_id=self.c.key))
 def args(self,p):return dict(assessment_job_id=self.c.key,expected_digest=p['input_digest'],operation_id='wire-native-composite')
 def test_three_protocols_preview_commit_and_exact_retry(self):
  before=self.h.snapshot();packets=[self.h.rpc('adjustment_composite_preview',dict(assessment_job_id=self.c.key),version=v) for v in ('2025-11-25','2025-06-18','2025-03-26')];self.assertEqual(packets,[packets[0]]*3);self.assertEqual(before,self.h.snapshot());p=packets[0];self.assertEqual(p['state'],'ready');self.assertFalse(p['automatic_write_authorized']);self.assertNotIn('Renamed host',str(p));value=self.h.rpc('adjustment_composite_apply',self.args(p));self.assertTrue(all(value[k] for k in ('knowledge_changed','labels_changed','aliases_changed')));self.assertEqual(value['items'][0]['revision'],4);before=self.h.snapshot();self.assertEqual(self.h.rpc('adjustment_composite_apply',self.args(p),version='2025-03-26'),value);self.assertEqual(before,self.h.snapshot())
 def test_forged_write_result_rolls_back_every_native_effect(self):
  p=self.preview();name='adjustment_composite_apply';original,description=self.h.service.tools[name]
  for mutate in (lambda v:v['items'][0]['target'].update(id='wrong-target'),lambda v:v.update(labels_changed=False),lambda v:v['items'][0]['tag_change'].update(added_count=0),lambda v:v.update(model_called=True)):
   before=self.h.snapshot()
   def broken(*a,**kw):
    value=original(*a,**kw);mutate(value);return value
   self.h.service.tools[name]=(broken,description)
   try:
    result=self.h.raw(name,self.args(p));self.assertTrue(result['isError']);self.assertEqual(result['content'][0]['text'],'OUTPUT_CONTRACT_INVALID');self.assertEqual(before,self.h.snapshot())
   finally:self.h.service.tools[name]=(original,description)
 def test_preview_forgery_never_grants_authority_or_changes_coverage(self):
  p=self.preview();args=dict(scope_id=self.f.scope,assessment_job_id=self.c.key)
  for mutate in (lambda v:v.update(automatic_write_authorized=True),lambda v:v.update(commit_time_recheck_required=False),lambda v:v.update(scope_id=self.f.private),lambda v:v['items'][0].update(change_index=2),lambda v:v['items'][0].update(state='no_change'),lambda v:v['items'][0].update(reason='invented')):
   bad=copy.deepcopy(p);mutate(bad)
   with self.assertRaises(PlatformError):validate('adjustment_composite_preview',bad,arguments=args)
 def test_invalid_digest_and_native_permission_revocation_never_write(self):
  p=self.preview();args=self.args(p);before=self.h.snapshot();self.assertTrue(self.h.raw('adjustment_composite_apply',dict(args,expected_digest='0'*64))['isError']);self.assertEqual(before,self.h.snapshot());self.f.store.set_grants(self.f.admin,self.f.agent.principal_id,self.f.scope,['read','work']);before=self.h.snapshot();self.assertTrue(self.h.raw('adjustment_composite_apply',args)['isError']);self.assertEqual(before,self.h.snapshot())
 def test_catalog_capability_groups_and_work_ceiling(self):
  credential=self.h.service.authenticate('Bearer '+self.h.token);rows={r['name']:r for r in self.h.service.native_descriptors(credential,scope_id=self.f.scope)};self.assertTrue(rows['adjustment_composite_preview']['annotations']['readOnlyHint']);self.assertFalse(rows['adjustment_composite_apply']['annotations']['readOnlyHint']);self.assertEqual(rows['adjustment_composite_apply']['inputSchema']['properties']['expected_digest']['pattern'],'^[0-9a-f]{64}$');caps=self.h.rpc('memory_capabilities')
  for group in ('L2','L3'):self.assertIn('adjustment_composite_apply',{r['name'] for r in caps['groups'][group]})
  limited=replace(credential,permissions=frozenset({'read','write'}));self.h.service.credentials=(limited,);rows={r['name'] for r in self.h.service.native_descriptors(limited,scope_id=self.f.scope)};self.assertNotIn('adjustment_composite_apply',rows);self.assertNotIn('adjustment_composite_preview',rows);before=self.h.snapshot();self.assertIn('error',self.h.raw('adjustment_composite_preview',dict(assessment_job_id=self.c.key),expected_status=400));self.assertEqual(before,self.h.snapshot())

 def test_manual_lock_after_preview_requires_reprepare_and_holds_entire_wire_batch(self):
  from seraph_platform.knowledge_locks import KnowledgeLocks
  p=self.preview();KnowledgeLocks(self.f.store).set(self.f.admin,self.f.scope,target_kind='entity',target_id=self.c.entity,locked=True,expected_revision=0,reason='Preserve human correction',operation_id='wire-composite-hold');before=self.h.snapshot();self.assertTrue(self.h.raw('adjustment_composite_apply',self.args(p))['isError']);self.assertEqual(before,self.h.snapshot());fresh=self.preview();self.assertEqual(fresh['state'],'held');value=self.h.rpc('adjustment_composite_apply',self.args(fresh));self.assertEqual(value['state'],'held');self.assertEqual(value['items'],[]);self.assertFalse(any(value[k] for k in ('knowledge_changed','labels_changed','aliases_changed')));self.assertEqual(self.f.store.get_entity(self.f.agent,self.f.scope,self.c.entity)['current_revision'],2)

 def isolated_case(self,metadata_patch):
  case=CompositeWireTests();case.prepare_options=dict(metadata_patch=metadata_patch);case.setUp();self.addCleanup(case.doCleanups);return case
 def test_label_only_wire_result_does_not_claim_entity_revision(self):
  case=self.isolated_case(dict(add_tags=['production']));p=case.preview();value=case.h.rpc('adjustment_composite_apply',case.args(p));self.assertFalse(value['knowledge_changed']);self.assertTrue(value['labels_changed']);self.assertFalse(value['aliases_changed']);self.assertEqual(value['items'][0]['revision'],2);self.assertFalse(value['items'][0]['changed'])
 def test_alias_only_wire_result_does_not_claim_entity_revision(self):
  case=self.isolated_case(dict(add_aliases=['Display host']));p=case.preview();value=case.h.rpc('adjustment_composite_apply',case.args(p));self.assertFalse(value['knowledge_changed']);self.assertFalse(value['labels_changed']);self.assertTrue(value['aliases_changed']);self.assertEqual(value['items'][0]['revision'],2);self.assertFalse(value['items'][0]['changed'])
 def test_all_no_change_wire_result_has_no_effects(self):
  case=self.isolated_case({});p=case.preview();self.assertEqual(p['state'],'ready');value=case.h.rpc('adjustment_composite_apply',case.args(p));self.assertEqual(value['state'],'completed');self.assertEqual(value['items'],[]);self.assertFalse(any(value[k] for k in ('knowledge_changed','labels_changed','aliases_changed')));self.assertEqual(case.f.store.get_entity(case.f.agent,case.f.scope,case.c.entity)['current_revision'],2)
