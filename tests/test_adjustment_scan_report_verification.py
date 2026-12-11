"""Historical report proof is independent of current policy and downstream work."""
import unittest
from unittest.mock import patch
import test_adjustment_scan_receipts as fixtures
from seraph_platform.adjustment_scan_receipts import verified_summary,operation
from seraph_platform import PlatformError

class ScanReportVerificationTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.ScanReceiptTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f
 def get(self,phase,key):return verified_summary(self.f.store,self.f.agent,self.f.scope,phase=phase,job_id=key)
 def test_three_native_reports_verify_read_only_without_models(self):
  f=self.f
  for phase,scheduler in zip(('planning','assessment','execution'),self.h.scanners()):
   done=scheduler.scan_one(f.agent,f.scope);before=list(f.store.db.iterdump());value=self.get(phase,done['id']);self.assertEqual(value['state'],'verified');summary=value['summary'];self.assertEqual(summary['processed'],summary['task_count']+summary['held_count']);self.assertEqual(list(f.store.db.iterdump()),before)
  self.assertEqual(self.h.h.h.h.h.calls,[])
 def test_pending_and_cross_scope_or_phase(self):
  key=self.h.h.key;self.assertEqual(self.get('planning',key)['state'],'not_saved')
  with self.assertRaises(PlatformError):self.get('execution',key)
  with self.assertRaises(PlatformError):verified_summary(self.f.store,self.f.agent,self.f.private,phase='planning',job_id=key)
 def test_policy_change_does_not_erase_authenticated_history(self):
  done=self.h.h.h.scheduler.scan_one(self.f.agent,self.f.scope);self.h.h.h.configure(False);self.assertEqual(self.get('planning',done['id'])['state'],'verified')
 def test_changed_result_or_marker_cannot_be_verified(self):
  f=self.f;done=self.h.h.h.scheduler.scan_one(f.agent,f.scope)
  for column,value in [('result_json','{}'),('completion_digest','wrong'),('input_digest','wrong')]:
   original=f.store.db.execute('SELECT '+column+' FROM jobs WHERE id=?',(done['id'],)).fetchone()[0]
   f.store.db.execute('UPDATE jobs SET '+column+'=? WHERE id=?',(value,done['id']));self.assertEqual(self.get('planning',done['id'])['state'],'unavailable');f.store.db.execute('UPDATE jobs SET '+column+'=? WHERE id=?',(original,done['id']))
 def test_missing_receipt_stays_unverified_and_damaged_ledger_unavailable(self):
  f=self.f;done=self.h.h.h.scheduler.scan_one(f.agent,f.scope)
  with patch('seraph_platform.split_preparation_checkpoint.receipt_ledger_intact',return_value=False):self.assertEqual(self.get('planning',done['id'])['state'],'unavailable')
  f.store.db.execute('UPDATE jobs SET lease_owner=? WHERE id=?',(f.admin.principal_id,done['id']));self.assertEqual(self.get('planning',done['id'])['state'],'legacy_unverified')
 def test_oversized_result_is_not_decoded_or_returned(self):
  f=self.f;done=self.h.h.h.scheduler.scan_one(f.agent,f.scope);f.store.db.execute('UPDATE jobs SET result_json=? WHERE id=?',('private'*50000,done['id']));value=self.get('planning',done['id']);self.assertEqual(value,dict(state='unavailable',summary=None));self.assertNotIn('private',str(value))
 def test_revoked_read_is_rejected(self):
  f=self.f;f.store.set_grants(f.admin,f.agent.principal_id,f.scope,[])
  with self.assertRaises(PlatformError):self.get('planning',self.h.h.key)

 def test_planning_page_summary_proves_saved_reference_not_complete_chain(self):
  f=self.f;self.h.h.h.claim(predicate='second-report',reviewed=False)
  done=self.h.h.h.scheduler.scan_one(f.agent,f.scope,limit=1);value=self.get('planning',done['id'])
  self.assertEqual(value['state'],'verified');self.assertEqual(value['summary']['processed'],1);self.assertTrue(value['summary']['has_next_reference']);self.assertNotIn('next_job_id',value['summary'])
 def test_nonempty_assessment_and_execution_distributions_are_verified(self):
  import test_adjustment_execution_scheduler as execution
  from seraph_platform.adjustment_assessment_scheduler import AdjustmentAssessmentScheduler
  from seraph_platform.adjustment_policy import AdjustmentPolicy
  h=execution.ExecutionSchedulerTests();h.setUp();self.addCleanup(h.doCleanups);h.prepare();f=h.f
  with f.store.transaction():AdjustmentAssessmentScheduler(f.store)._scan_enqueue(f.scope,AdjustmentPolicy(f.store).binding(f.scope),1)
  assessment=AdjustmentAssessmentScheduler(f.store).scan_one(f.agent,f.scope)
  a=verified_summary(f.store,f.agent,f.scope,phase='assessment',job_id=assessment['id']);self.assertEqual(a['state'],'verified');self.assertGreater(a['summary']['processed'],0)
  h.dispatch();done=h.api.scan_one(f.agent,f.scope)
  value=verified_summary(f.store,f.agent,f.scope,phase='execution',job_id=done['id']);self.assertEqual(value['state'],'verified');self.assertGreater(value['summary']['task_count'],0)
