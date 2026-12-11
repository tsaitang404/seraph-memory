"""Execution history needs its native root receipt, not queue success alone."""
import json,unittest
from unittest.mock import patch
import test_adjustment_execution_tasks as fixtures
import test_adjustment_execution as variants
from seraph_platform import PlatformError
from seraph_platform.core import encode,digest
from seraph_platform.adjustment_stage_views import AdjustmentStageViews
from seraph_platform.adjustment_execution_tasks import AdjustmentExecutionTasks,KIND
from seraph_platform.tool_outputs import validate


class ExecutionStageViewTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.ExecutionTaskTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f;self.stage=self.h.enqueue();self.key=self.stage['id'];self.views=AdjustmentStageViews(self.f.store)
 def complete(self):self.assertEqual(self.h.process()['state'],'succeeded')
 def get(self):
  value=self.views.execution_get(self.f.agent,self.f.scope,self.key)
  validate('adjustment_execution_get',value,arguments=dict(scope_id=self.f.scope,job_id=self.key));return value
 def snapshot(self):return list(self.f.store.db.iterdump())
 def test_pending_work_has_no_recorded_effects_and_is_not_leased(self):
  before=self.snapshot();value=self.get();self.assertEqual(value['result_state'],'not_saved');self.assertEqual(value['task']['state'],'queued');self.assertIsNone(value['recorded_effects']);self.assertEqual(self.snapshot(),before)
 def test_applied_history_is_readable_without_work_and_is_not_a_new_edit(self):
  self.complete();f=self.f;f.store.set_grants(f.admin,f.agent.principal_id,f.scope,['read']);before=self.snapshot();calls=len(self.h.h.calls);value=self.get()
  self.assertEqual((value['result_state'],value['input_status']),('available','stale'));self.assertEqual(value['parent_assessment_state'],'available');self.assertTrue(value['recorded_effects']['knowledge_changed']);self.assertFalse(value['knowledge_changed']);self.assertFalse(value['automatic_write_authorized'])
  self.assertEqual(value['dispositions'][0]['written_revision'],3);self.assertNotIn('This host runs',json.dumps(value));self.assertNotIn('confidence',json.dumps(value));self.assertEqual(self.snapshot(),before);self.assertEqual(len(self.h.h.calls),calls)
 def test_later_manual_change_keeps_original_written_revision(self):
  self.complete();f=self.f;f.store.revise_entity(f.admin,f.scope,self.h.h.entities[0],name='Later name',description='Human correction',expected_revision=3,reason='Synthetic later work',operation_id='execution-view-later')
  value=self.get();self.assertEqual(value['dispositions'][0]['written_revision'],3);self.assertEqual(value['input_status'],'stale');self.assertNotIn('Human correction',json.dumps(value))
 def test_held_native_disposition_is_not_an_applied_effect(self):
  from seraph_platform.knowledge_locks import KnowledgeLocks
  f=self.f;KnowledgeLocks(f.store).set(f.admin,f.scope,target_kind='entity',target_id=self.h.h.entities[0],locked=True,expected_revision=0,reason='Synthetic hold',operation_id='execution-view-hold')
  self.stage=self.h.enqueue();self.key=self.stage['id'];self.complete();value=self.get()
  self.assertEqual(value['dispositions'][0]['action'],'held');self.assertEqual(value['dispositions'][0]['reason'],'MANUAL_LOCK');self.assertFalse(any(value['recorded_effects'].values()));self.assertIsNone(value['dispositions'][0]['written_revision'])
 def variant(self,**options):
  h=variants.AdjustmentExecutionTests();h.setUp();self.addCleanup(h.doCleanups);h.build(**options);f=h.f;api=AdjustmentExecutionTasks(f.store)
  key=api.enqueue(f.agent,f.scope,assessment_job_id=h.key)['id'];self.assertEqual(api.run_one(f.agent,f.scope)['state'],'succeeded')
  value=AdjustmentStageViews(f.store).execution_get(f.agent,f.scope,key);validate('adjustment_execution_get',value,arguments=dict(scope_id=f.scope,job_id=key));return value
 def test_labels_aliases_and_combined_effects_keep_separate_counts_without_names(self):
  for options,expected in [({'tag_additions':['private-label']},(False,True,False)),({'alias_additions':['Private alias'], 'initial_aliases':['Old alias']},(False,False,True)),({'tag_additions':['private-label'],'alias_additions':['Private alias'],'mixed':True},(True,True,True))]:
   value=self.variant(**options);self.assertEqual(tuple(value['recorded_effects'][k] for k in ('knowledge_changed','labels_changed','aliases_changed')),expected);self.assertNotIn('private-label',json.dumps(value));self.assertNotIn('Private alias',json.dumps(value));self.assertNotIn('Old alias',json.dumps(value))
 def test_no_change_receipt_does_not_report_an_edit(self):
  value=self.variant(alias_additions=['Same alias'],initial_aliases=['Same alias']);self.assertEqual(value['dispositions'][0]['action'],'no_change');self.assertFalse(any(value['recorded_effects'].values()))
 def test_generic_queue_completion_without_native_root_receipt_is_unavailable(self):
  f=self.f;q=self.h.api.queue;lease=q.claim(f.agent,f.scope,kinds=[KIND]);marker=dict(schema='seraph.adjustment-execution-completion/1',job_id=self.key,payload_digest=digest(self.stage['payload']))
  q.complete(f.agent,f.scope,self.key,lease['fencing_token'],result=marker);before=self.snapshot();value=self.get()
  self.assertEqual(value['reason'],'STAGE_INTEGRITY');self.assertIsNone(value['recorded_effects']);self.assertEqual(value['dispositions'],[]);self.assertEqual(self.snapshot(),before)
 def test_forged_result_cannot_reuse_the_original_native_receipt(self):
  self.complete();row=self.f.store.db.execute('SELECT result_json FROM jobs WHERE id=?',(self.key,)).fetchone();result=json.loads(row[0]);result['items'][0]['revision']=99
  self.f.store.db.execute('UPDATE jobs SET result_json=? WHERE id=?',(encode(result),self.key));value=self.get();self.assertEqual(value['reason'],'STAGE_INTEGRITY');self.assertIsNone(value['parent_assessment_job_id'])
 def test_missing_or_invalid_immutable_ledger_prevents_success_claim(self):
  self.complete()
  with patch('seraph_platform.split_preparation_checkpoint.receipt_ledger_intact',return_value=False):value=self.get()
  self.assertEqual(value['result_state'],'unavailable');self.assertIsNone(value['recorded_effects'])
 def test_stopped_parent_source_hides_assessment_but_keeps_metadata_only_effect_audit(self):
  from seraph_platform.forgetting_requests import ForgettingRequests
  from seraph_platform.forgetting_stop import ForgettingStop
  self.complete();f=self.f;requests=ForgettingRequests(f.store);plan=requests.plans.preview(f.admin,f.scope,source_id=self.h.h.source['source_id'])
  record=requests.record(f.admin,f.scope,review=plan,reason='Synthetic execution history stop',operation_id='execution-view-stop-record',confirm_record_only=True)
  ForgettingStop(requests).apply(f.admin,f.scope,request_id=record['receipt']['request_id'],expected_revision=1,review=plan,reason='Synthetic stop',operation_id='execution-view-stop',confirm_local_stop=True)
  before=self.snapshot();value=self.get();self.assertEqual(value['result_state'],'available');self.assertEqual(value['parent_assessment_state'],'suppressed');self.assertIsNone(value['parent_plan_job_id']);self.assertTrue(value['recorded_effects']['knowledge_changed']);self.assertEqual(self.snapshot(),before)
 def test_damaged_parent_is_separate_from_valid_historical_effect_receipt(self):
  self.complete();parent=self.stage['payload']['assessment_job_id'];self.f.store.db.execute("UPDATE jobs SET result_json='{}' WHERE id=?",(parent,))
  value=self.get();self.assertEqual(value['result_state'],'available');self.assertEqual(value['parent_assessment_state'],'unavailable');self.assertTrue(value['recorded_effects']['knowledge_changed'])
 def test_decode_budget_and_old_format_are_explicit_without_effect_claims(self):
  self.f.store.db.execute('UPDATE jobs SET result_json=? WHERE id=?',(json.dumps('x'*270000),self.key));self.assertEqual(self.get()['reason'],'RECORD_BUDGET')
  payload=dict(self.stage['payload'],schema='seraph.adjustment-execution-task/3');self.f.store.db.execute('UPDATE jobs SET result_json=NULL,payload_json=? WHERE id=?',(encode(payload),self.key));before=self.snapshot();value=self.get();self.assertEqual(value['result_state'],'unsupported');self.assertIsNone(value['recorded_effects']);self.assertEqual(self.snapshot(),before)
 def test_cross_scope_and_revoked_read_do_not_disclose_effects(self):
  before=self.snapshot()
  with self.assertRaises(PlatformError):self.views.execution_get(self.f.agent,self.f.private,self.key)
  self.assertEqual(self.snapshot(),before);self.f.store.set_grants(self.f.admin,self.f.agent.principal_id,self.f.scope,[])
  with self.assertRaises(PlatformError):self.get()
 def test_closed_packet_cannot_mislabel_effect_counts_or_read_as_a_write(self):
  self.complete();value=self.get()
  for changes in ({'knowledge_changed':True},{'automatic_write_authorized':True},{'recorded_effects':dict(knowledge_changed=False,labels_changed=False,aliases_changed=False)},{'parent_assessment_job_id':None}):
   with self.assertRaises(PlatformError):validate('adjustment_execution_get',{**value,**changes},arguments=dict(scope_id=self.f.scope,job_id=self.key))
