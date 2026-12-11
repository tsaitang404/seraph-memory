"""Actual read-only MCP execution audit with exact native receipt validation."""
import unittest
import test_mcp_adjustment_execution as fixtures
from seraph_platform.adjustment_execution_tasks import AdjustmentExecutionTasks


class ExecutionStageWireTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.AdjustmentExecutionWireTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f
  api=AdjustmentExecutionTasks(self.f.store);self.key=api.enqueue(self.f.agent,self.f.scope,assessment_job_id=self.h.h.key)['id']
  self.assertEqual(api.run_one(self.f.agent,self.f.scope)['state'],'succeeded')
  self.f.store.set_grants(self.f.admin,self.f.agent.principal_id,self.f.scope,['read'])
 def snapshot(self):return list(self.f.store.db.iterdump())
 def test_three_protocols_return_history_without_reexecution_or_work_permission(self):
  before=self.snapshot();calls=len(self.h.h.calls)
  values=[self.h.rpc('adjustment_execution_get',dict(job_id=self.key),version=v) for v in ('2025-11-25','2025-06-18','2025-03-26')]
  self.assertEqual(values,[values[0]]*3);self.assertEqual(values[0]['result_state'],'available');self.assertTrue(values[0]['recorded_effects']['knowledge_changed']);self.assertFalse(values[0]['knowledge_changed']);self.assertFalse(values[0]['automatic_write_authorized']);self.assertEqual(self.snapshot(),before);self.assertEqual(len(self.h.h.calls),calls)
 def test_scoped_catalog_exposes_read_audit_and_hides_execution_preview(self):
  service=self.h.service;credential=service.authenticate('Bearer '+self.h.token);rows={r['name']:r for r in service.native_descriptors(credential,scope_id=self.f.scope)}
  self.assertTrue(rows['adjustment_execution_get']['annotations']['readOnlyHint']);self.assertNotIn('adjustment_execution_preview',rows)
  caps=self.h.rpc('memory_capabilities')
  for group in ('L2','L3'):self.assertIn('adjustment_execution_get',{r['name'] for r in caps['groups'][group]})
 def test_false_summary_of_a_real_receipt_is_rejected_without_a_write(self):
  name='adjustment_execution_get';service=self.h.service;method,description=service.tools[name]
  def broken(*args,**kwargs):
   value=method(*args,**kwargs);value['recorded_effects']['knowledge_changed']=False;return value
  service.tools[name]=(broken,description);before=self.snapshot()
  try:
   result=self.h.raw(name,dict(job_id=self.key));self.assertTrue(result['isError']);self.assertEqual(result['content'][0]['text'],'OUTPUT_CONTRACT_INVALID');self.assertEqual(self.snapshot(),before)
  finally:service.tools[name]=(method,description)
 def test_cross_scope_and_other_stage_ids_do_not_expose_history(self):
  before=self.snapshot()
  for args in (dict(job_id=self.key,scope_id=self.f.private),dict(job_id=self.h.h.key)):
   self.assertTrue(self.h.raw('adjustment_execution_get',args)['isError']);self.assertEqual(self.snapshot(),before)
