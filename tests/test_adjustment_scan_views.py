"""Scan inspection requires read only, never interprets stored effect reports."""
import unittest
import test_adjustment_scheduler as fixtures
from seraph_platform import PlatformError
from seraph_platform.adjustment_scan_views import AdjustmentScanViews,PHASES
from seraph_platform.queue import JobQueue

class AdjustmentScanViewTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.AdjustmentSchedulerTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f;self.h.claim();self.h.dispatch();self.api=AdjustmentScanViews(self.f.store)
  self.key=self.h.jobs('knowledge.adjust-scan')[0]['id']
 def get(self,phase='planning',key=None):return self.api.get(self.f.agent,self.f.scope,phase=phase,job_id=key or self.key)
 def test_real_scan_metadata_current_and_completed_report_remains_unverified(self):
  value=self.get();self.assertEqual(value['input_status'],'current');self.assertEqual(value['report_state'],'not_saved')
  self.h.scheduler.scan_one(self.f.agent,self.f.scope);self.f.store.set_grants(self.f.admin,self.f.agent.principal_id,self.f.scope,['read']);before=list(self.f.store.db.iterdump());value=self.get()
  self.assertEqual(value['task']['state'],'succeeded');self.assertEqual(value['report_state'],'stored_unverified');self.assertFalse(value['report_verified']);self.assertFalse(value['knowledge_changed']);self.assertFalse(value['model_called']);self.assertNotIn('next_job_id',value);self.assertEqual(list(self.f.store.db.iterdump()),before);self.assertEqual(self.h.h.h.calls,[])
 def test_scope_and_phase_isolation(self):
  for phase in ('assessment','execution'):
   with self.assertRaises(PlatformError):self.get(phase)
  with self.assertRaises(PlatformError):self.api.get(self.f.agent,self.f.private,phase='planning',job_id=self.key)
  with self.assertRaises(PlatformError):self.get(key='missing')
 def test_all_three_list_kinds_and_stable_pages(self):
  for phase,(kind,schema,prefix) in PHASES.items():
   for n in range(3):JobQueue(self.f.store).enqueue(self.f.agent,self.f.scope,kind=kind,dedupe_key=phase+str(n),payload={'schema':schema},input_versions=[])
   first=self.api.list(self.f.agent,self.f.scope,phase=phase,limit=2);second=self.api.list(self.f.agent,self.f.scope,phase=phase,after=first['next_after'],limit=2)
   ids=[r['id'] for page in (first,second) for r in page['items']];self.assertEqual(ids,sorted(set(ids)));self.assertEqual(len(ids),4 if phase=='planning' else 3);self.assertFalse(second['has_more']);self.assertTrue(all(r['kind']==kind for page in (first,second) for r in page['items']))
 def test_corrupt_oversized_and_unknown_payloads_keep_metadata_without_reports(self):
  for raw,reason in [('{broken','SCAN_INTEGRITY'),('x'*270000,'RECORD_BUDGET'),('{"schema":"old"}','FORMAT_UNSUPPORTED')]:
   self.f.store.db.execute('UPDATE jobs SET payload_json=?,result_json=? WHERE id=?',(raw,'private report',self.key));before=list(self.f.store.db.iterdump());value=self.get();self.assertEqual(value['reason'],reason);self.assertFalse(value['report_verified']);self.assertNotIn('private report',str(value));self.assertEqual(len(self.api.list(self.f.agent,self.f.scope,phase='planning')['items']),1);self.assertEqual(list(self.f.store.db.iterdump()),before)
 def test_result_json_is_not_decoded_or_claimed_verified(self):
  self.f.store.db.execute('UPDATE jobs SET result_json=? WHERE id=?',('x'*300000,self.key));value=self.get();self.assertEqual(value['input_status'],'current');self.assertEqual(value['report_state'],'stored_unverified');self.assertFalse(value['complete_graph_proven'])
 def test_modified_binding_is_not_current(self):
  self.f.store.db.execute('UPDATE jobs SET dedupe_key=? WHERE id=?',('wrong',self.key));self.assertEqual(self.get()['reason'],'SCAN_INTEGRITY')
 def test_policy_change_reports_stale_not_execution_authority(self):
  self.h.configure(False);value=self.get();self.assertEqual(value['input_status'],'stale');self.assertFalse(value['automatic_write_authorized'])
 def test_invalid_filters_and_revocation(self):
  for args in [dict(phase='bad'),dict(phase=[]),dict(phase='planning',limit=True),dict(phase='planning',limit=101),dict(phase='planning',state='bad')]:
   with self.assertRaises(PlatformError):self.api.list(self.f.agent,self.f.scope,**args)
  self.f.store.set_grants(self.f.admin,self.f.agent.principal_id,self.f.scope,[])
  with self.assertRaises(PlatformError):self.get()

 def test_native_assessment_and_execution_scan_inputs_are_observed_without_work(self):
  from seraph_platform.adjustment_assessment_scheduler import AdjustmentAssessmentScheduler
  from seraph_platform.adjustment_execution_scheduler import AdjustmentExecutionScheduler,context
  from seraph_platform.adjustment_policy import AdjustmentPolicy
  f=self.f
  with f.store.transaction():
   assessment=AdjustmentAssessmentScheduler(f.store)._scan_enqueue(f.scope,AdjustmentPolicy(f.store).binding(f.scope),1)
   execution=AdjustmentExecutionScheduler(f.store)._scan_enqueue(f.scope,context(f.store,f.scope),0)
  f.store.set_grants(f.admin,f.agent.principal_id,f.scope,['read']);before=list(f.store.db.iterdump())
  for phase,job in [('assessment',assessment),('execution',execution)]:
   value=self.get(phase,job['id']);self.assertEqual(value['input_status'],'current');self.assertEqual(value['task']['format'],PHASES[phase][1]);self.assertEqual(value['report_state'],'not_saved')
  self.assertEqual(list(f.store.db.iterdump()),before);self.assertEqual(self.h.h.h.calls,[])
 def test_state_filter_and_cursor_validation_do_not_create_tasks(self):
  f=self.f;self.h.scheduler.scan_one(f.agent,f.scope);before=list(f.store.db.iterdump())
  self.assertEqual(self.api.list(f.agent,f.scope,phase='planning',state='queued')['items'],[])
  self.assertEqual([r['id'] for r in self.api.list(f.agent,f.scope,phase='planning',state='succeeded')['items']],[self.key])
  self.assertEqual(self.api.list(f.agent,f.scope,phase='planning',after=self.key)['items'],[])
  self.assertEqual(list(f.store.db.iterdump()),before)

 def test_closed_output_rejects_invented_list_scope_cursor_kind_and_authority(self):
  from copy import deepcopy
  from seraph_platform.tool_outputs import validate
  f=self.f;args=dict(scope_id=f.scope,phase='planning');value=self.api.list(f.agent,f.scope,phase='planning')
  validate('adjustment_scan_list',value,arguments=args)
  for patch in ({'scope_id':f.private},{'phase':'execution'},{'next_after':'wrong'},{'report_verified':True},{'complete_graph_proven':True}):
   with self.assertRaises(PlatformError):validate('adjustment_scan_list',{**value,**patch},arguments=args)
  other=deepcopy(value);other['items'][0]['kind']='knowledge.adjust-execution-scan'
  with self.assertRaises(PlatformError):validate('adjustment_scan_list',other,arguments=args)
 def test_detail_output_rejects_false_status_and_report_presence(self):
  from seraph_platform.tool_outputs import validate
  f=self.f;args=dict(scope_id=f.scope,phase='planning',job_id=self.key);value=self.get();validate('adjustment_scan_get',value,arguments=args)
  for patch in ({'reason':'INPUTS_CHANGED'},{'report_state':'stored_unverified'},{'model_called':True},{'knowledge_changed':True},{'next_job_id':'invented'}):
   with self.assertRaises(PlatformError):validate('adjustment_scan_get',{**value,**patch},arguments=args)
