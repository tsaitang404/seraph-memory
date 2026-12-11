"""Historical observations are readable with read only, never execution proof."""
import json,unittest
import test_adjustment_assessment_tasks as fixtures
from seraph_platform import PlatformError
from seraph_platform.core import encode,digest
from seraph_platform.queue import JobQueue
from seraph_platform.adjustment_stage_views import AdjustmentStageViews
from seraph_platform.adjustment_assessment_tasks import KIND
from seraph_platform.tool_outputs import validate


class AssessmentStageViewTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.AssessmentTaskTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f
  self.stage=self.h.enqueue();self.key=self.stage['id'];self.parent=self.stage['payload']['binding']['job_id'];self.views=AdjustmentStageViews(self.f.store)
  parent=JobQueue(self.f.store).get(self.f.admin,self.f.scope,self.parent)
  self.entity=parent['payload']['arguments']['entity_ids'][0];self.source=parent['payload']['arguments']['evidence_spans'][0]['source_id']
 def complete(self):self.assertEqual(self.h.process()['state'],'succeeded')
 def get(self):
  value=self.views.assessment_get(self.f.agent,self.f.scope,self.key)
  validate('adjustment_assessment_get',value,arguments=dict(scope_id=self.f.scope,job_id=self.key));return value
 def snapshot(self):return list(self.f.store.db.iterdump())
 def test_read_only_current_observations_exclude_model_text_and_do_not_call_again(self):
  self.complete();f=self.f;f.store.set_grants(f.admin,f.agent.principal_id,f.scope,['read']);before=self.snapshot();calls=len(self.h.h.calls)
  value=self.get();self.assertEqual((value['result_state'],value['input_status']),('available','current'));self.assertEqual(value['parent_plan_job_id'],self.parent)
  self.assertEqual(value['observations'],[dict(change_index=0,verdict='supported',meaning='changed',evidence_count=1)])
  raw=json.dumps(value);self.assertNotIn('The supplied quote',raw);self.assertNotIn('A host runs',raw);self.assertNotIn('request_digest',raw);self.assertNotIn('policy',raw)
  self.assertEqual(self.snapshot(),before);self.assertEqual(len(self.h.h.calls),calls)
 def test_stale_entity_retains_verified_history_without_authority(self):
  self.complete();f=self.f;f.store.revise_entity(f.admin,f.scope,self.entity,name='Later host',description='Later text',expected_revision=1,reason='Synthetic later edit',operation_id='stage-later-entity')
  before=self.snapshot();value=self.get();self.assertEqual((value['result_state'],value['input_status']),('available','stale'));self.assertFalse(value['automatic_write_authorized']);self.assertEqual(self.snapshot(),before)
 def test_later_policy_does_not_erase_old_assessment(self):
  from seraph_platform.adjustment_policy import AdjustmentPolicy
  self.complete();f=self.f;AdjustmentPolicy(f.store).configure(f.admin,f.scope,values=dict(enabled=False,skill_id='memory.adjust'),expected_revision=0,reason='Later settings',operation_id='stage-later-policy')
  value=self.get();self.assertEqual((value['result_state'],value['input_status']),('available','stale'))
 def test_stopped_parent_source_suppresses_observations_without_rewriting_task(self):
  self.complete();self.h.h.h.stop(self.source);before=self.snapshot();value=self.get()
  self.assertEqual((value['result_state'],value['reason']),('suppressed','SOURCE_STOPPED'));self.assertEqual(value['observations'],[]);self.assertEqual(self.snapshot(),before)
 def test_stopped_source_ancestor_also_suppresses_historical_observations(self):
  from seraph_platform.trust import EvidenceTrust
  self.complete();f=self.f
  ancestor=f.store.record_source(f.admin,f.scope,system='synthetic',external_id='stage-ancestor',content='Synthetic ancestor evidence',operation_id='stage-ancestor')
  EvidenceTrust(f.store).source_attest(f.admin,f.scope,self.source,source_revision=1,expected_attestation_revision=0,status='verified',origin_family='synthetic',origin_ref='synthetic://stage-child',parents=[dict(source_id=ancestor['source_id'],source_revision=1)],reason='Synthetic inherited privacy dependency',operation_id='stage-child-parent')
  self.h.h.h.stop(ancestor['source_id']);before=self.snapshot();value=self.get()
  self.assertEqual(value['result_state'],'suppressed');self.assertEqual(value['observations'],[]);self.assertEqual(self.snapshot(),before)
 def test_pending_assessment_is_not_saved_not_completed(self):
  before=self.snapshot();value=self.get();self.assertEqual(value['result_state'],'not_saved');self.assertEqual(value['observations'],[]);self.assertEqual(value['task']['state'],'queued');self.assertEqual(self.snapshot(),before)
 def test_old_task_format_remains_unsupported_and_unmodified(self):
  p=self.stage['payload'];p['schema']='seraph.adjustment-assessment-task/1'
  self.f.store.db.execute('UPDATE jobs SET payload_json=? WHERE id=?',(encode(p),self.key));before=self.snapshot();value=self.get()
  self.assertEqual((value['result_state'],value['input_status']),('unsupported','unsupported'));self.assertEqual(value['task']['format'],p['schema']);self.assertEqual(self.snapshot(),before)
 def test_false_native_task_fingerprint_is_unavailable_not_an_observation(self):
  self.complete();self.f.store.db.execute('UPDATE jobs SET input_digest=? WHERE id=?',('0'*64,self.key));value=self.get()
  self.assertEqual(value['reason'],'STAGE_INTEGRITY');self.assertEqual(value['observations'],[])
 def test_self_consistent_queue_hashes_do_not_replace_request_binding(self):
  self.complete();p=self.stage['payload'];p['binding']['request_digest']='f'*64
  refs=self.stage['input_versions'];fingerprint=digest(dict(kind=KIND,payload=p,input_versions=refs,max_attempts=3,run_after=None))
  self.f.store.db.execute('UPDATE jobs SET payload_json=?,dedupe_key=?,input_digest=? WHERE id=?',(encode(p),'adjust-assess:'+digest(p),fingerprint,self.key))
  value=self.get();self.assertEqual(value['reason'],'STAGE_INTEGRITY');self.assertEqual(value['observations'],[])
 def mutate_result(self,change):
  row=self.f.store.db.execute('SELECT result_json FROM jobs WHERE id=?',(self.key,)).fetchone();value=json.loads(row[0]);change(value)
  self.f.store.db.execute('UPDATE jobs SET result_json=?,completion_digest=? WHERE id=?',(encode(value),digest(value),self.key))
 def test_forged_result_flags_with_matching_digest_do_not_claim_knowledge_change(self):
  self.complete();self.mutate_result(lambda v:v.update(knowledge_changed=True));value=self.get();self.assertEqual(value['reason'],'STAGE_INTEGRITY');self.assertFalse(value['knowledge_changed'])
 def test_unknown_evidence_even_with_matching_result_digest_is_rejected(self):
  self.complete();self.mutate_result(lambda v:v['assessments'][0].update(evidence_ids=['invented']))
  self.assertEqual(self.get()['reason'],'STAGE_INTEGRITY')
 def test_result_budget_is_checked_before_parsing_or_returning_contents(self):
  self.f.store.db.execute('UPDATE jobs SET result_json=? WHERE id=?',(json.dumps('x'*270000),self.key));value=self.get()
  self.assertEqual(value['reason'],'RECORD_BUDGET');self.assertLess(len(json.dumps(value)),5000);self.assertEqual(value['observations'],[])
 def test_cross_scope_and_revoked_reads_fail_without_writes(self):
  before=self.snapshot()
  with self.assertRaises(PlatformError):self.views.assessment_get(self.f.agent,self.f.private,self.key)
  self.assertEqual(self.snapshot(),before)
  self.f.store.set_grants(self.f.admin,self.f.agent.principal_id,self.f.scope,[])
  with self.assertRaises(PlatformError):self.get()
 def test_closed_result_contract_rejects_advisory_status_as_approval(self):
  self.complete();value=self.get()
  for change in ({'automatic_write_authorized':True},{'model_called':True},{'knowledge_changed':True},{'parent_plan_job_id':None}):
   with self.assertRaises(PlatformError):validate('adjustment_assessment_get',{**value,**change},arguments=dict(scope_id=self.f.scope,job_id=self.key))
