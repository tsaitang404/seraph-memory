"""Actual MCP metadata policy reads and atomic administrative writes."""
import copy,unittest
from dataclasses import replace
from unittest.mock import patch
import test_mcp_knowledge_output as fixtures
import test_mcp_record_output as wire
from seraph_platform import PlatformError
from seraph_platform.adjustment_policy import DEFAULTS,EXECUTION_DEFAULTS
from seraph_platform.tool_outputs import validate

class AdjustmentPolicyWireTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.KnowledgeOutputTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f
 def args(self,**kw):
  args=dict(values=dict(DEFAULTS),expected_revision=0,reason='Synthetic policy',operation_id='mcp-adjust-policy');args.update(kw);return args
 def owner(self):return patch.object(self.f.service,'credentials',tuple(replace(c,principal_id=self.f.owner.principal_id) for c in self.f.service.credentials))
 def snapshot(self):return list(self.f.store.db.iterdump())
 def test_read_defaults_zero_revision_and_both_wire_protocols_are_read_only(self):
  before=self.snapshot()
  for version in ('2025-11-25','2025-03-26'):
   value=self.h.rpc('adjustment_policy_get',dict(policy_revision=0),version=version)
   self.assertEqual((value['revision'],value['source_id'],value['values']),(0,None,DEFAULTS));self.assertTrue(value['read_only'])
  self.assertEqual(self.snapshot(),before)
 def test_configure_requires_admin_and_historical_replay_is_not_current_state(self):
  before=self.snapshot();self.assertTrue(wire.RecordOutputTests.raw(self,'adjustment_policy_configure',self.args())['isError']);self.assertEqual(self.snapshot(),before)
  with self.owner():
   first=self.h.rpc('adjustment_policy_configure',self.args())
   second=self.h.rpc('adjustment_policy_configure',self.args(expected_revision=1,operation_id='mcp-adjust-disable',values=dict(DEFAULTS,enabled=False)))
   before=self.snapshot();self.assertEqual(self.h.rpc('adjustment_policy_configure',self.args(),version='2025-03-26'),first);self.assertEqual(self.snapshot(),before)
  self.assertEqual((first['revision'],second['revision']),(1,2));self.assertFalse(second['knowledge_changed']);self.assertFalse(second['model_called'])
  self.assertFalse(self.h.rpc('adjustment_policy_get')['values']['enabled']);self.assertTrue(self.h.rpc('adjustment_policy_get',dict(policy_revision=1))['values']['enabled'])
  self.assertEqual(self.f.store.db.execute("SELECT COUNT(*) FROM jobs WHERE kind='knowledge.adjust-plan'").fetchone()[0],0)
 def test_catalog_permissions_and_closed_input_contract(self):
  credential=self.f.service.authenticate('Bearer '+self.f.token)
  names={d['name'] for d in self.f.service.native_descriptors(credential,scope_id=self.f.scope)}
  self.assertIn('adjustment_policy_get',names);self.assertNotIn('adjustment_policy_configure',names)
  with self.owner():
   credential=self.f.service.authenticate('Bearer '+self.f.token);descriptors=self.f.service.native_descriptors(credential,scope_id=self.f.scope)
   read=next(d for d in descriptors if d['name']=='adjustment_policy_get');write=next(d for d in descriptors if d['name']=='adjustment_policy_configure')
   self.assertEqual(read['inputSchema']['properties']['policy_revision']['minimum'],0);self.assertEqual(write['inputSchema']['properties']['expected_revision']['minimum'],0)
   self.assertFalse(write['inputSchema']['properties']['values']['additionalProperties']);self.assertFalse(write['annotations']['readOnlyHint'])
   for protocol in ('2025-11-25','2025-06-18','2025-03-26'):
    caps=self.h.rpc('memory_capabilities',version=protocol)
    self.assertIn('adjustment_policy_configure',{d['name'] for d in caps['groups']['L2']})
 def test_bad_post_write_packet_rolls_back_policy_source_receipts_and_events(self):
  name='adjustment_policy_configure';original,description=self.f.service.tools[name]
  def broken(*args,**kwargs):value=original(*args,**kwargs);return {**value,'knowledge_changed':True}
  self.f.service.tools[name]=(broken,description);before=self.snapshot()
  try:
   with self.owner():result=wire.RecordOutputTests.raw(self,name,self.args())
   self.assertTrue(result['isError']);self.assertEqual(result['content'][0]['text'],'OUTPUT_CONTRACT_INVALID');self.assertEqual(self.snapshot(),before)
  finally:self.f.service.tools[name]=(original,description)
  with self.owner():self.assertEqual(self.h.rpc(name,self.args())['revision'],1)
 def test_closed_output_shapes_and_request_consistency(self):
  base=self.h.rpc('adjustment_policy_get')
  for change in ({'source_id':'invented'},{'reason':'Invented'},{'values':dict(DEFAULTS,enabled=False)},{'read_only':False},{'extra':True}):
   value={**copy.deepcopy(base),**change}
   with self.assertRaises(PlatformError):validate('adjustment_policy_get',value,arguments=dict(policy_revision=0))
  with self.owner():value=self.h.rpc('adjustment_policy_configure',self.args())
  with self.assertRaises(PlatformError):validate('adjustment_policy_configure',value,arguments=self.args(expected_revision=1))

 def test_optional_execution_settings_roundtrip_over_both_protocols(self):
  values=dict(DEFAULTS,execution=dict(EXECUTION_DEFAULTS,adjust_at=.9,auto_description=False));args=self.args(values=values)
  with self.owner():
   configured=self.h.rpc('adjustment_policy_configure',args)
   self.assertEqual(configured['values'],values);self.assertFalse(configured['knowledge_changed']);self.assertFalse(configured['model_called'])
   self.assertEqual(self.h.rpc('adjustment_policy_configure',args,version='2025-03-26'),configured)
   before=self.snapshot()
   for execution in (dict(EXECUTION_DEFAULTS,auto_merge=True),dict(EXECUTION_DEFAULTS,adjust_at=True),dict(EXECUTION_DEFAULTS,auto_tags=1),{'adjust_at':.9}):
    result=wire.RecordOutputTests.raw(self,'adjustment_policy_configure',self.args(values=dict(DEFAULTS,execution=execution),expected_revision=1,operation_id='invalid-adjustment-execution'))
    self.assertTrue(result['isError']);self.assertEqual(self.snapshot(),before)
  for version in ('2025-11-25','2025-03-26'):self.assertEqual(self.h.rpc('adjustment_policy_get',version=version)['values'],values)
 def test_high_impact_flags_roundtrip_and_closed_wire_schema(self):
  from seraph_platform.adjustment_policy import HIGH_IMPACT_DEFAULTS
  values=dict(DEFAULTS,high_impact=dict(HIGH_IMPACT_DEFAULTS,rename=True))
  with self.owner():
   saved=self.h.rpc('adjustment_policy_configure',self.args(values=values));self.assertEqual(saved['values'],values);self.assertFalse(saved['knowledge_changed'])
   read=self.h.rpc('adjustment_policy_get');self.assertEqual(read['values'],values)
   invalid=self.args(values=dict(DEFAULTS,high_impact={'rename':True}),expected_revision=1,operation_id='invalid-high-policy');self.assertTrue(wire.RecordOutputTests.raw(self,'adjustment_policy_configure',invalid)['isError'])
