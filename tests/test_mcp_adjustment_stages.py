"""Actual MCP read-only assessment metadata, never a work permission bypass."""
import json,unittest
from unittest.mock import patch
import test_mcp_adjustment_views as fixtures
import test_mcp_record_output as wire
from seraph_platform.adjustment_assessment_tasks import AdjustmentAssessmentTasks


class AssessmentStageWireTests(unittest.TestCase):
 def setUp(self):
  root=fixtures.AdjustmentViewWireTests();root.setUp();self.addCleanup(root.doCleanups);self.h=root.h;self.f=root.f
  class Transport:
   calls=0
   def language(self,values,*,instructions,content):
    self.calls+=1;request=json.loads(content)
    return json.dumps(dict(schema='seraph.adjustment-assessment-response/2',assessments=[dict(change_index=i,verdict='supported',meaning='changed',evidence_ids=[request['evidence'][0]['id']],reason='Synthetic advisory assessment') for i in range(len(request['changes']))]))
  self.transport=Transport();api=AdjustmentAssessmentTasks(self.f.store,transport=self.transport)
  self.key=api.enqueue(self.f.owner,self.f.scope,plan_job_id=root.key)['id'];self.assertEqual(api.run_one(self.f.owner,self.f.scope)['state'],'succeeded')
 def snapshot(self):return list(self.f.store.db.iterdump())
 def test_three_wire_protocols_are_typed_equivalent_and_read_only(self):
  before=self.snapshot();values=[self.h.rpc('adjustment_assessment_get',dict(job_id=self.key),version=v) for v in ('2025-11-25','2025-06-18','2025-03-26')]
  self.assertEqual(values,[values[0]]*3);self.assertEqual(values[0]['result_state'],'available');self.assertEqual(self.snapshot(),before);self.assertEqual(self.transport.calls,1)
  self.assertNotIn('Synthetic advisory',json.dumps(values));self.assertFalse(values[0]['automatic_write_authorized'])
 def test_read_only_catalog_and_capabilities_do_not_require_work(self):
  f=self.f;c=f.service.authenticate('Bearer '+f.token);rows={r['name']:r for r in f.service.native_descriptors(c,scope_id=f.scope)}
  self.assertTrue(rows['adjustment_assessment_get']['annotations']['readOnlyHint'])
  caps=self.h.rpc('memory_capabilities');self.assertIn('adjustment_assessment_get',{r['name'] for r in caps['groups']['L2']})
 def test_bad_output_cannot_turn_an_observation_into_authority(self):
  name='adjustment_assessment_get';method,description=self.f.service.tools[name]
  self.f.service.tools[name]=(lambda *a,**kw:{**method(*a,**kw),'knowledge_changed':True},description)
  before=self.snapshot()
  try:
   result=wire.RecordOutputTests.raw(self,name,dict(job_id=self.key));self.assertTrue(result['isError']);self.assertEqual(result['content'][0]['text'],'OUTPUT_CONTRACT_INVALID');self.assertEqual(self.snapshot(),before)
  finally:self.f.service.tools[name]=(method,description)
 def test_cross_scope_and_wrong_stage_fail_without_mutations(self):
  before=self.snapshot()
  with patch.object(self.f,'scope',self.f.private):result=wire.RecordOutputTests.raw(self,'adjustment_assessment_get',dict(job_id=self.key))
  self.assertTrue(result['isError']);self.assertEqual(self.snapshot(),before)
  self.assertTrue(wire.RecordOutputTests.raw(self,'adjustment_assessment_get',dict(job_id='missing'))['isError'])
