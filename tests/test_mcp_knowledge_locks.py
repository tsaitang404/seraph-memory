"""Actual MCP lock tools preserve admin authority and atomic output validation."""
import unittest,copy
from unittest.mock import patch
from dataclasses import replace
import test_mcp_knowledge_output as fixtures
import test_mcp_record_output as wire
from seraph_platform.tool_outputs import validate
from seraph_platform import PlatformError
from seraph_platform.knowledge_locks import SYSTEM

class KnowledgeLockWireTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.KnowledgeOutputTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f
 def args(self,**kw):
  value=dict(target_kind='entity',target_id=self.h.entity,locked=True,expected_revision=0,reason='Preserve user content',operation_id='mcp-lock');value.update(kw);return value
 def owner(self):return patch.object(self.f.service,'credentials',tuple(replace(c,principal_id=self.f.owner.principal_id) for c in self.f.service.credentials))
 def snapshot(self):return list(self.f.store.db.iterdump())
 def test_both_protocols_read_defaults_and_admin_save_release_history(self):
  query=dict(target_kind='entity',target_id=self.h.entity);before=self.snapshot()
  for version in ('2025-11-25','2025-03-26'):
   value=self.h.rpc('knowledge_lock_get',query,version=version);self.assertFalse(value['locked']);self.assertEqual(value['revision'],0)
  self.assertEqual(self.snapshot(),before)
  with self.owner():
   first=self.h.rpc('knowledge_lock_set',self.args());second=self.h.rpc('knowledge_lock_set',self.args(locked=False,expected_revision=1,operation_id='mcp-unlock'))
   self.assertEqual(self.h.rpc('knowledge_lock_set',self.args(),version='2025-03-26'),first);self.assertFalse(second['locked'])
  self.assertFalse(self.h.rpc('knowledge_lock_get',query)['locked']);self.assertTrue(self.h.rpc('knowledge_lock_get',dict(query,lock_revision=1))['locked'])
 def test_nonadmin_wrong_types_and_cross_scope_are_refused(self):
  before=self.snapshot();self.assertTrue(wire.RecordOutputTests.raw(self,'knowledge_lock_set',self.args())['isError']);self.assertEqual(self.snapshot(),before)
  with self.owner():
   for changes in (dict(locked=1),dict(target_kind='service'),dict(expected_revision=-1),dict(target_id='unknown')):
    self.assertTrue(wire.RecordOutputTests.raw(self,'knowledge_lock_set',self.args(**changes))['isError']);self.assertEqual(self.snapshot(),before)
   with patch.object(self.f,'scope',self.f.private):self.assertTrue(wire.RecordOutputTests.raw(self,'knowledge_lock_set',self.args())['isError'])
   self.assertEqual(self.snapshot(),before)
 def test_bad_output_rolls_back_source_and_receipts(self):
  name='knowledge_lock_set';original,description=self.f.service.tools[name]
  def broken(*args,**kwargs):return dict(original(*args,**kwargs),locked=False)
  self.f.service.tools[name]=(broken,description);before=self.snapshot()
  try:
   with self.owner():result=wire.RecordOutputTests.raw(self,name,self.args())
   self.assertTrue(result['isError']);self.assertEqual(result['content'][0]['text'],'OUTPUT_CONTRACT_INVALID');self.assertEqual(self.snapshot(),before)
  finally:self.f.service.tools[name]=(original,description)
  with self.owner():self.assertTrue(self.h.rpc(name,self.args())['locked'])
 def test_closed_contract_catalog_and_reserved_generic_source(self):
  with self.owner():
   credential=self.f.service.authenticate('Bearer '+self.f.token);tools=self.f.service.native_descriptors(credential,scope_id=self.f.scope);write=next(t for t in tools if t['name']=='knowledge_lock_set')
   self.assertEqual(write['inputSchema']['properties']['expected_revision']['minimum'],0);self.assertEqual(write['inputSchema']['properties']['locked']['type'],'boolean');self.assertFalse(write['annotations']['readOnlyHint'])
   before=self.snapshot();response=wire.RecordOutputTests.raw(self,'source_record',dict(system=SYSTEM,external_id='fake-lock',content='{}',operation_id='forge-lock-wire'))
   self.assertTrue(response['isError']);self.assertEqual(self.snapshot(),before)
  query=dict(target_kind='entity',target_id=self.h.entity);value=self.h.rpc('knowledge_lock_get',query)
  for change in ({'locked':True},{'target_id':'other'},{'extra':True},{'read_only':False}):
   with self.assertRaises(PlatformError):validate('knowledge_lock_get',dict(copy.deepcopy(value),**change),arguments=dict(scope_id=self.f.scope,**query))
