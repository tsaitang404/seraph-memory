"""Actual MCP scan reads stay scoped and explicitly unverified."""
import unittest
from unittest.mock import patch
import test_mcp_adjustment_views as fixtures
import test_mcp_record_output as wire
from seraph_platform.adjustment_scheduler import AdjustmentScheduler
from seraph_platform.adjustment_assessment_scheduler import AdjustmentAssessmentScheduler
from seraph_platform.adjustment_execution_scheduler import AdjustmentExecutionScheduler,context
from seraph_platform.adjustment_policy import AdjustmentPolicy

class ScanWireTests(unittest.TestCase):
 def setUp(self):
  h=fixtures.AdjustmentViewWireTests();h.setUp();self.addCleanup(h.doCleanups);self.h=h.h;self.f=h.f;f=self.f
  with f.store.transaction():
   policy=AdjustmentPolicy(f.store).binding(f.scope)
   self.jobs={'planning':AdjustmentScheduler(f.store)._scan_enqueue(f.scope,policy,1,1)['id'],'assessment':AdjustmentAssessmentScheduler(f.store)._scan_enqueue(f.scope,policy,1)['id'],'execution':AdjustmentExecutionScheduler(f.store)._scan_enqueue(f.scope,context(f.store,f.scope),0)['id']}
 def test_three_protocols_and_phases_read_without_work_or_mutation(self):
  f=self.f;before=list(f.store.db.iterdump())
  for phase,key in self.jobs.items():
   values=[self.h.rpc('adjustment_scan_get',dict(phase=phase,job_id=key),version=v) for v in ('2025-11-25','2025-06-18','2025-03-26')]
   self.assertEqual(values,[values[0]]*3);self.assertFalse(values[0]['report_verified']);self.assertFalse(values[0]['knowledge_changed'])
   page=self.h.rpc('adjustment_scan_list',dict(phase=phase));self.assertEqual([r['id'] for r in page['items']],[key])
  self.assertEqual(list(f.store.db.iterdump()),before)
 def test_catalog_and_capabilities(self):
  f=self.f;c=f.service.authenticate('Bearer '+f.token);rows={r['name']:r for r in f.service.native_descriptors(c,scope_id=f.scope)}
  for name in ('adjustment_scan_list','adjustment_scan_get'):
   self.assertTrue(rows[name]['annotations']['readOnlyHint']);self.assertEqual(rows[name]['inputSchema']['properties']['phase']['enum'],['planning','assessment','execution'])
  caps=self.h.rpc('memory_capabilities');self.assertIn('adjustment_scan_get',{r['name'] for r in caps['groups']['L2']})
 def test_wrong_phase_cross_scope_and_unknown_arguments_fail(self):
  self.assertTrue(wire.RecordOutputTests.raw(self,'adjustment_scan_get',dict(phase='execution',job_id=self.jobs['planning']))['isError'])
  with patch.object(self.f,'scope',self.f.private):self.assertTrue(wire.RecordOutputTests.raw(self,'adjustment_scan_list',dict(phase='planning'))['isError'])
  self.assertTrue(wire.RecordOutputTests.raw(self,'adjustment_scan_list',dict(phase='planning',dispatch=True))['isError'])
 def test_altered_output_cannot_claim_verification_or_different_phase(self):
  f=self.f;name='adjustment_scan_get';original,description=f.service.tools[name];before=list(f.store.db.iterdump())
  for extra in ({'report_verified':True},{'phase':'execution'},{'input_status':'current','reason':'INPUTS_CHANGED'},{'report_state':'stored_unverified'}):
   f.service.tools[name]=(lambda *a,**kw:{**original(*a,**kw),**extra},description)
   try:
    value=wire.RecordOutputTests.raw(self,name,dict(phase='planning',job_id=self.jobs['planning']));self.assertTrue(value['isError']);self.assertEqual(value['content'][0]['text'],'OUTPUT_CONTRACT_INVALID')
   finally:f.service.tools[name]=(original,description)
  self.assertEqual(list(f.store.db.iterdump()),before)
 def test_explicit_report_read_uses_native_proof_and_read_only_protocols(self):
  from seraph_platform.adjustment_scan_views import AdjustmentScanViews
  f=self.f;f.store.set_grants(f.owner,f.agent.principal_id,f.scope,['read','write','work'])
  AdjustmentScheduler(f.store).scan_one(f.agent,f.scope)
  f.store.set_grants(f.owner,f.agent.principal_id,f.scope,['read']);before=list(f.store.db.iterdump())
  args=dict(phase='planning',job_id=self.jobs['planning'])
  rows=[self.h.rpc('adjustment_scan_report_get',args,version=v) for v in ('2025-11-25','2025-06-18','2025-03-26')]
  self.assertEqual(rows,[rows[0]]*3);self.assertTrue(rows[0]['report_verified']);self.assertIsNotNone(rows[0]['summary']);self.assertFalse(rows[0]['complete_graph_proven']);self.assertFalse(rows[0]['knowledge_changed']);self.assertEqual(list(f.store.db.iterdump()),before)
  pending=self.h.rpc('adjustment_scan_report_get',dict(phase='execution',job_id=self.jobs['execution']));self.assertEqual(pending['report_state'],'not_saved');self.assertIsNone(pending['summary'])
 def test_report_contract_rejects_fake_counts_identity_and_authority(self):
  f=self.f;name='adjustment_scan_report_get';original,description=f.service.tools[name]
  for extra in ({'report_verified':True},{'job_id':'wrong'},{'knowledge_changed':True},{'report_state':'verified','report_verified':True,'summary':{'processed':1,'task_count':0,'held_count':0,'has_next_reference':False}}):
   f.service.tools[name]=(lambda *a,**kw:{**original(*a,**kw),**extra},description)
   try:
    value=wire.RecordOutputTests.raw(self,name,dict(phase='planning',job_id=self.jobs['planning']));self.assertTrue(value['isError']);self.assertEqual(value['content'][0]['text'],'OUTPUT_CONTRACT_INVALID')
   finally:f.service.tools[name]=(original,description)
