"""Automatic tag MCP receipts expose revisions/counts, never copied private labels."""
import json,unittest
import test_mcp_adjustment_execution as fixtures
from seraph_platform.knowledge_views import TAG_SYSTEM

class AutomaticTagWireTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.AdjustmentExecutionWireTests();self.h.prepare=lambda:self.h.h.build(tag_additions=['host'],initial_tags=['production']);self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f
 def test_both_protocols_and_replay_report_labels_without_entity_revision(self):
  preview=self.h.preview();args=self.h.args(preview);result=self.h.rpc('adjustment_execution_apply',args)
  self.assertTrue(result['labels_changed']);self.assertFalse(result['knowledge_changed']);self.assertNotIn('revision',result['items'][0]);self.assertNotIn('production',json.dumps(result));self.assertNotIn('production',json.dumps(preview))
  before=self.h.snapshot();self.assertEqual(self.h.rpc('adjustment_execution_apply',args,version='2025-03-26'),result);self.assertEqual(self.h.snapshot(),before)
  tags=self.h.rpc('graph_tags_get',dict(entity_id=self.h.h.entities[0]));self.assertEqual(tags['tags'],['host','production']);self.assertEqual(tags['revision'],2)
 def test_bad_labels_changed_packet_rolls_back_real_label_source_update(self):
  preview=self.h.preview();name='adjustment_execution_apply';original,description=self.h.service.tools[name]
  def broken(*args,**kwargs):return dict(original(*args,**kwargs),labels_changed=False)
  before=self.h.snapshot();self.h.service.tools[name]=(broken,description)
  try:
   response=self.h.raw(name,self.h.args(preview));self.assertTrue(response['isError']);self.assertEqual(response['content'][0]['text'],'OUTPUT_CONTRACT_INVALID');self.assertEqual(self.h.snapshot(),before)
  finally:self.h.service.tools[name]=(original,description)
  self.assertTrue(self.h.rpc(name,self.h.args(preview))['labels_changed'])
 def test_stopped_labels_cannot_leak_from_archived_execution_result(self):
  from seraph_platform.forgetting_requests import ForgettingRequests
  from seraph_platform.forgetting_stop import ForgettingStop
  preview=self.h.preview();args=self.h.args(preview);result=self.h.rpc('adjustment_execution_apply',args);f=self.f
  source=f.store.db.execute('SELECT id FROM sources WHERE scope_id=? AND system=? AND external_id=?',(f.scope,TAG_SYSTEM,self.h.h.entities[0])).fetchone()[0]
  requests=ForgettingRequests(f.store);review=requests.plans.preview(f.admin,f.scope,source_id=source);record=requests.record(f.admin,f.scope,review=review,reason='Synthetic label stop',operation_id='wire-tag-stop-record',confirm_record_only=True)
  ForgettingStop(requests).apply(f.admin,f.scope,request_id=record['receipt']['request_id'],expected_revision=1,review=review,reason='Synthetic label stop',operation_id='wire-tag-stop',confirm_local_stop=True)
  replay=self.h.rpc('adjustment_execution_apply',args);self.assertEqual(replay,result);self.assertNotIn('production',json.dumps(replay));self.assertTrue(self.h.raw('graph_tags_get',dict(entity_id=self.h.h.entities[0]))['isError'])

 def test_stopped_labels_cannot_leak_through_the_nested_direct_append_retry(self):
  from seraph_platform.core import digest
  from seraph_platform.forgetting_requests import ForgettingRequests
  from seraph_platform.forgetting_stop import ForgettingStop
  preview=self.h.preview();root_args=self.h.args(preview);self.h.rpc('adjustment_execution_apply',root_args);f=self.f;target=preview['items'][0]['target']
  source=f.store.db.execute('SELECT id FROM sources WHERE scope_id=? AND system=? AND external_id=?',(f.scope,TAG_SYSTEM,target['id'])).fetchone()[0]
  requests=ForgettingRequests(f.store);review=requests.plans.preview(f.admin,f.scope,source_id=source);record=requests.record(f.admin,f.scope,review=review,reason='Synthetic nested replay stop',operation_id='nested-tag-stop-record',confirm_record_only=True)
  ForgettingStop(requests).apply(f.admin,f.scope,request_id=record['receipt']['request_id'],expected_revision=1,review=review,reason='Synthetic stop',operation_id='nested-tag-stop',confirm_local_stop=True)
  args=dict(entity_id=target['id'],tags=['host'],expected_revision=1,reason='Native reviewed existing-knowledge label classification',operation_id='adjustment-native-tags:'+digest(dict(operation_id=root_args['operation_id'],target=target)))
  before=self.h.snapshot();result=self.h.raw('graph_tags_append',args);self.assertTrue(result['isError']);self.assertEqual(result['content'][0]['text'],'SOURCE_USE_BLOCKED');self.assertNotIn('production',json.dumps(result));self.assertEqual(self.h.snapshot(),before)

 def test_legacy_tag_only_result2_exact_receipt_is_not_reexecuted_as_combination(self):
  from seraph_platform.core import digest
  from seraph_platform.knowledge_views import KnowledgeViews
  preview=self.h.preview();args=self.h.args(preview);f=self.f;target=preview['items'][0]['target']
  def old_effect():
   value=KnowledgeViews(f.store).tags_append(f.agent,f.scope,entity_id=target['id'],tags=['host'],expected_revision=1,reason='Native reviewed existing-knowledge label classification',operation_id='adjustment-native-tags:'+digest(dict(operation_id=args['operation_id'],target=target)))
   item=dict(preview['items'][0],action='applied');item.pop('description_change',None)
   return dict(schema='seraph.adjustment-execution-result/2',scope_id=f.scope,assessment_job_id=self.h.h.key,input_digest=preview['input_digest'],items=[item],knowledge_changed=False,labels_changed=value['changed'],model_called=False)
  old=f.store._command(f.agent,f.scope,'write',args['operation_id'],'adjustment.execute',dict(assessment_job_id=self.h.h.key,expected_digest=preview['input_digest']),old_effect);before=self.h.snapshot()
  self.assertEqual(self.h.rpc('adjustment_execution_apply',args),old);self.assertEqual(self.h.snapshot(),before)
