"""Actual MCP proposal history is scoped, typed, read-only and non-authoritative."""
import copy,json,unittest
from unittest.mock import patch
import test_mcp_knowledge_output as fixtures
import test_mcp_record_output as wire
from seraph_platform import PlatformError
from seraph_platform.core import digest
from seraph_platform.models import ModelConfiguration
from seraph_platform.adjustment_tasks import AdjustmentTasks
from seraph_platform.tool_outputs import validate,metadata
from test_model_transport import configuration

class AdjustmentViewWireTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.KnowledgeOutputTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f;f=self.f
  ModelConfiguration(f.store).configure(f.owner,f.scope,values=configuration(),expected_revision=0,reason='Synthetic adjustment reads',operation_id='view-wire-model')
  source=f.store.record_source(f.owner,f.scope,system='fixture',external_id='view-wire',content='A private synthetic proposal source.',operation_id='view-wire-source')
  class Language:
   def language(self,values,*,instructions,content):
    context=json.loads(content);target=context['targets'][0]
    return json.dumps(dict(schema='seraph.adjustment-proposal/1',changes=[dict(target={k:target[k] for k in ('kind','id','revision')},patch={'description':'A private synthetic proposal detail.'},evidence_ids=[context['evidence'][0]['id']],reason='Synthetic model suggestion',confidence=.95)]))
  tasks=AdjustmentTasks(f.store,transport=Language());job=tasks.enqueue(f.owner,f.scope,entity_ids=[self.h.entity],assertion_ids=[],evidence_spans=[dict(source_id=source['source_id'],source_revision=1,start=0,end=len('A private synthetic proposal source.'))],model_revision=1)
  done=tasks.run_one(f.owner,f.scope);self.assertEqual(done['state'],'succeeded');self.key=job['id']
  f.store.set_grants(f.owner,f.agent.principal_id,f.scope,['read'])
 def snapshot(self):return list(self.f.store.db.iterdump())
 def test_modern_and_legacy_packets_match_and_reads_do_not_mutate(self):
  before=self.snapshot();modern=self.h.rpc('adjustment_task_get',dict(job_id=self.key));legacy=self.h.rpc('adjustment_task_get',dict(job_id=self.key),version='2025-03-26')
  self.assertEqual(modern,legacy);self.assertEqual(modern['plan_state'],'available');self.assertFalse(modern['automatic_write_authorized']);self.assertFalse(modern['plan']['knowledge_changed'])
  listing=self.h.rpc('adjustment_task_list');self.assertEqual([r['id'] for r in listing['items']],[self.key]);self.assertNotIn('A private synthetic',str(listing));self.assertEqual(self.snapshot(),before)
 def test_catalog_exposes_read_tools_without_work_or_admin(self):
  credential=self.f.service.authenticate('Bearer '+self.f.token);rows={r['name']:r for r in self.f.service.native_descriptors(credential,scope_id=self.f.scope)}
  for name in ('adjustment_task_get','adjustment_task_list'):
   self.assertIn(name,rows);self.assertTrue(rows[name]['annotations']['readOnlyHint']);self.assertFalse(rows[name]['annotations']['destructiveHint'])
  caps=self.h.rpc('memory_capabilities');self.assertIn('adjustment_task_get',{r['name'] for r in caps['groups']['L2']})
 def test_exact_target_filter_state_and_invalid_cross_scope_request(self):
  rows=self.h.rpc('adjustment_task_list',dict(state='succeeded',target_kind='entity',target_id=self.h.entity))
  self.assertEqual([r['id'] for r in rows['items']],[self.key]);self.assertFalse(rows['current_inputs_checked'])
  before=self.snapshot()
  with patch.object(self.f,'scope',self.f.private):result=wire.RecordOutputTests.raw(self,'adjustment_task_get',dict(job_id=self.key))
  self.assertTrue(result['isError']);self.assertEqual(self.snapshot(),before)
  self.assertTrue(wire.RecordOutputTests.raw(self,'adjustment_task_list',dict(target_kind='entity'))['isError'])
 def test_bad_read_packet_is_refused_without_any_write(self):
  name='adjustment_task_get';original,description=self.f.service.tools[name]
  def broken(*args,**kwargs):return {**original(*args,**kwargs),'automatic_write_authorized':True}
  self.f.service.tools[name]=(broken,description);before=self.snapshot()
  try:
   result=wire.RecordOutputTests.raw(self,name,dict(job_id=self.key));self.assertTrue(result['isError']);self.assertEqual(result['content'][0]['text'],'OUTPUT_CONTRACT_INVALID');self.assertEqual(self.snapshot(),before)
  finally:self.f.service.tools[name]=(original,description)
 def test_closed_plan_flags_targets_hashes_and_current_status_are_checked(self):
  value=self.h.rpc('adjustment_task_get',dict(job_id=self.key));args=dict(scope_id=self.f.scope,job_id=self.key)
  changes=[lambda v:v.update(automatic_write_authorized=True),lambda v:v['task'].update(id='other'),lambda v:v.update(plan_state='not_saved'),lambda v:v['plan'].update(knowledge_changed=True),lambda v:v['plan']['proposal']['changes'][0].update(automatic_write_authorized=True),lambda v:v['current_inputs'].update(state='current',reason='INPUTS_CHANGED'),lambda v:v['plan']['proposal']['changes'][0]['target'].update(id='other')]
  for change in changes:
   bad=copy.deepcopy(value);change(bad)
   with self.assertRaises(PlatformError):validate('adjustment_task_get',bad,arguments=args)
  bad=copy.deepcopy(value);bad['plan']['proposal']['changes'][0]['patch']={'acceptance':'accepted'};bad['plan_digest']=digest(bad['plan'])
  with self.assertRaises(PlatformError):validate('adjustment_task_get',bad,arguments=args)
 def test_missing_scope_does_not_silently_infer_another_request_context(self):
  credential=self.f.service.authenticate('Bearer '+self.f.token)
  before=self.snapshot()
  with self.assertRaises(PlatformError) as error:self.f.service.call(credential,'adjustment_task_get',dict(job_id=self.key))
  self.assertEqual(error.exception.code,'NOT_FOUND');self.assertEqual(self.snapshot(),before)
