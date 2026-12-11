"""Actual scoped child-reference pages remain explicitly unverified metadata."""
import unittest
from unittest.mock import patch
import test_mcp_adjustment_stages as fixtures
import test_mcp_record_output as wire
from seraph_platform.adjustment_stage_views import AdjustmentStageViews
from seraph_platform.adjustment_execution_tasks import AdjustmentExecutionTasks


class AdjustmentLinkWireTests(unittest.TestCase):
 def setUp(self):
  root=fixtures.AssessmentStageWireTests();root.setUp();self.addCleanup(root.doCleanups);self.h=root.h;self.f=root.f;self.assessment=root.key;self.transport=root.transport
  self.plan=AdjustmentStageViews(self.f.store).assessment_get(self.f.owner,self.f.scope,self.assessment)['parent_plan_job_id']
  self.execution=AdjustmentExecutionTasks(self.f.store).enqueue(self.f.owner,self.f.scope,assessment_job_id=self.assessment)['id']
 def snapshot(self):return list(self.f.store.db.iterdump())
 def args(self,**extra):return dict(parent_kind='plan',parent_job_id=self.plan,**extra)
 def test_three_protocols_preserve_metadata_and_cannot_claim_a_verified_chain(self):
  before=self.snapshot();values=[self.h.rpc('adjustment_children_list',self.args(),version=v) for v in ('2025-11-25','2025-06-18','2025-03-26')]
  self.assertEqual(values,[values[0]]*3);self.assertEqual([r['id'] for r in values[0]['items']],[self.assessment]);self.assertFalse(values[0]['relation_verified']);self.assertFalse(values[0]['complete_graph_proven']);self.assertEqual(self.snapshot(),before);self.assertEqual(self.transport.calls,1)
  value=self.h.rpc('adjustment_children_list',dict(parent_kind='assessment',parent_job_id=self.assessment));self.assertEqual([r['id'] for r in value['items']],[self.execution]);self.assertEqual(value['child_phase'],'execution')
 def test_read_catalog_and_closed_parent_kind_contract(self):
  f=self.f;c=f.service.authenticate('Bearer '+f.token);rows={r['name']:r for r in f.service.native_descriptors(c,scope_id=f.scope)}
  self.assertTrue(rows['adjustment_children_list']['annotations']['readOnlyHint']);self.assertEqual(rows['adjustment_children_list']['inputSchema']['properties']['parent_kind']['enum'],['plan','assessment'])
  caps=self.h.rpc('memory_capabilities');self.assertIn('adjustment_children_list',{r['name'] for r in caps['groups']['L2']})
 def test_modified_output_cannot_report_references_as_verified(self):
  name='adjustment_children_list';original,description=self.f.service.tools[name]
  self.f.service.tools[name]=(lambda *a,**kw:{**original(*a,**kw),'relation_verified':True},description);before=self.snapshot()
  try:
   result=wire.RecordOutputTests.raw(self,name,self.args());self.assertTrue(result['isError']);self.assertEqual(result['content'][0]['text'],'OUTPUT_CONTRACT_INVALID');self.assertEqual(self.snapshot(),before)
  finally:self.f.service.tools[name]=(original,description)
 def test_cross_scope_or_wrong_parent_kind_does_not_look_like_empty_success(self):
  before=self.snapshot()
  with patch.object(self.f,'scope',self.f.private):result=wire.RecordOutputTests.raw(self,'adjustment_children_list',self.args())
  self.assertTrue(result['isError']);self.assertEqual(self.snapshot(),before)
  self.assertTrue(wire.RecordOutputTests.raw(self,'adjustment_children_list',dict(parent_kind='assessment',parent_job_id=self.plan))['isError'])
