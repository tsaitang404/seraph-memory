"""Policy-enabled scanning persists progress and native effects atomically."""
import unittest
from contextlib import closing
from unittest.mock import patch
from seraph_platform import PlatformStore,PlatformError
from seraph_platform.evidence_append_scanner import EvidenceAppendScanner
from seraph_platform.worker import PipelineWorker
import test_automatic_evidence_append as fixtures

class EvidenceScannerTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.AutomaticEvidenceTests();self.addCleanup(self.h.doCleanups);self.h.setUp();self.store=self.h.store;self.admin=self.h.admin;self.agent=self.h.agent;self.scope=self.h.scope;self.api=EvidenceAppendScanner(self.store)
 def ready(self):self.h.ready();self.h.configure()
 def test_disabled_policy_creates_no_scan_state_or_native_effects(self):
  before=self.h.h.h.snapshot();value=self.api.step(self.agent,self.scope);self.assertEqual(value['state'],'disabled');self.assertEqual(before,self.h.h.h.snapshot())
 def test_enabled_native_pipeline_applies_without_a_new_provider_call_and_reopen_is_idle(self):
  self.ready();calls=len(self.h.h.h.h.calls);value=self.api.step(self.admin,self.scope);self.assertEqual(value['applied'],1);self.assertEqual(self.h.h.get()['state'],'active_support');self.assertEqual(calls,len(self.h.h.h.h.calls))
  with closing(PlatformStore(self.store.path,clock=self.store.clock)) as other:self.assertEqual(EvidenceAppendScanner(other).step(self.admin,self.scope)['state'],'idle')
 def test_held_first_entry_does_not_starve_later_ready_entry_across_restart(self):
  self.ready();first=self.api.step(self.admin,self.scope,limit=1);self.assertEqual(first['applied'],0);self.assertTrue(first['has_more'])
  with closing(PlatformStore(self.store.path,clock=self.store.clock)) as other:
   second=EvidenceAppendScanner(other).step(self.admin,self.scope,limit=1);self.assertEqual(second['applied'],1)
 def test_late_scan_state_failure_rolls_back_successful_native_append(self):
  self.ready();before=self.h.h.h.snapshot()
  # Use SQLite authorizer to reject only the final cursor insert after effects.
  import sqlite3
  self.store.db.set_authorizer(lambda action,table,*rest:sqlite3.SQLITE_DENY if action==sqlite3.SQLITE_INSERT and table=='evidence_append_scan_states' else sqlite3.SQLITE_OK)
  try:
   with self.assertRaises(sqlite3.DatabaseError):self.api.step(self.admin,self.scope)
  finally:self.store.db.set_authorizer(None)
  self.assertEqual(before,self.h.h.h.snapshot())
 def test_actual_worker_without_admin_or_accept_does_not_advance_or_borrow_owner(self):
  self.ready();before=self.h.h.h.snapshot();result=self.api.step(self.agent,self.scope);self.assertEqual(result['state'],'blocked');self.assertEqual(before,self.h.h.h.snapshot())
 def test_full_pipeline_consumes_ready_support_with_default_model_transport_disabled(self):
  self.ready();value=PipelineWorker(self.store).step(self.admin,self.scope);self.assertEqual(value['state'],'stepped');self.assertEqual(value['automatic_evidence']['applied'],1);self.assertFalse(value['model_called'])
 def test_due_time_resweeps_and_policy_disable_does_not_consume_progress(self):
  self.ready();self.api.step(self.admin,self.scope);self.assertEqual(self.api.step(self.admin,self.scope)['state'],'idle');clock=self.store.clock
  with patch.object(self.store,'clock',return_value=clock()+31):self.assertEqual(self.api.step(self.admin,self.scope)['state'],'scanned')
  self.h.configure(1,enabled=False);before=self.h.h.h.snapshot();self.assertEqual(self.api.step(self.admin,self.scope)['state'],'disabled');self.assertEqual(before,self.h.h.h.snapshot())
 def test_completion_event_and_job_result_commit_together(self):
  from seraph_platform.coalescence_extension_tasks import ExtensionAssessmentTasks
  job=self.h.h.get()['assessment']['job_id'];tasks=ExtensionAssessmentTasks(self.store,transport=self.h.h.h.h.transport);before=self.h.h.h.snapshot()
  with patch.object(self.store,'_event',side_effect=RuntimeError('synthetic completion audit failure')),self.assertRaises(RuntimeError):tasks.run_one(self.admin,self.scope,job_id=job)
  # Claim is intentionally durable; completion and audit both roll back.
  self.assertEqual(tasks.get(self.admin,self.scope,job_id=job)['state'],'running');self.assertIsNone(tasks.get(self.admin,self.scope,job_id=job)['assessment']);self.assertFalse(self.store.db.execute("SELECT 1 FROM outbox WHERE event_type='assertion.coalescence_extension_assessed' AND operation_id=?",(job,)).fetchone())
 def test_two_independent_workers_cannot_duplicate_one_source_append(self):
  from concurrent.futures import ThreadPoolExecutor
  import threading
  self.ready();before=self.store.db.execute('SELECT count(*) FROM evidence_contributions').fetchone()[0]
  with closing(PlatformStore(self.store.path,clock=self.store.clock)) as other:
   barrier=threading.Barrier(2)
   def run(store):barrier.wait();return EvidenceAppendScanner(store).step(self.admin,self.scope)
   with ThreadPoolExecutor(max_workers=2) as pool:
    one=pool.submit(run,self.store);two=pool.submit(run,other);results=[one.result(timeout=20),two.result(timeout=20)]
  self.assertEqual(sum(r['applied'] for r in results),1);self.assertEqual(before+1,self.store.db.execute('SELECT count(*) FROM evidence_contributions').fetchone()[0])
 def test_later_verified_source_requeues_current_assessment_and_completion_wakes_sweep(self):
  from seraph_platform.trust import EvidenceTrust
  from seraph_platform.coalescence_extension_tasks import ExtensionAssessmentTasks
  self.ready();self.assertEqual(self.api.step(self.admin,self.scope)['applied'],1);self.assertEqual(self.api.step(self.admin,self.scope)['state'],'idle');held=self.h.h.h.h.entry;EvidenceTrust(self.store).source_attest(self.admin,self.scope,held['source_id'],source_revision=1,expected_attestation_revision=0,status='verified',origin_family='synthetic.revisited-source',origin_ref='fixture://revisited-source',reason='Synthetic held source now verified',operation_id='scan-verify-held-source');queued=self.api.step(self.admin,self.scope);self.assertEqual(queued['requeued'],1);job=next(i['assessment_job_id'] for i in queued['items'] if i['action']=='assessment_queued');self.assertEqual(self.api.step(self.admin,self.scope)['state'],'idle');tasks=ExtensionAssessmentTasks(self.store,transport=self.h.h.h.h.transport);self.assertEqual(tasks.run_one(self.admin,self.scope,job_id=job)['state'],'succeeded');applied=self.api.step(self.admin,self.scope);self.assertEqual(applied['applied'],1)
 def test_pending_verification_report_still_blocks_before_automatic_effects(self):
  from types import SimpleNamespace
  self.ready();consumer=SimpleNamespace(client=SimpleNamespace(scope_id=self.scope),pending_status=lambda:dict(state='report_ready'));before=self.h.h.h.snapshot();value=PipelineWorker(self.store,verification_consumer=consumer).step(self.admin,self.scope);self.assertEqual(value['reason'],'VERIFICATION_REPORT_PENDING');self.assertEqual(before,self.h.h.h.snapshot())
 def test_pending_range_lookup_does_not_scan_unrelated_outbox(self):
  from seraph_platform.evidence_append_scanner import SCAN_SQL
  with self.store.transaction():self.store.db.executemany('INSERT INTO outbox(event_id,scope_id,aggregate_type,aggregate_id,aggregate_revision,event_type,operation_id,created_at) VALUES (?,?,?,?,?,?,?,?)',(('scan-noise-'+str(i),self.scope,'synthetic.unrelated','unrelated',1,'synthetic.noop','synthetic',self.store.clock()) for i in range(10000)))
  args=(self.scope,0,26);plan=' '.join(r[3] for r in self.store.db.execute('EXPLAIN QUERY PLAN '+SCAN_SQL,args));self.assertIn('SEARCH',plan);self.assertIn('evidence_append_pending_events',plan);ticks=[0]
  def progress():ticks[0]+=1;return int(ticks[0]>100)
  self.store.db.set_progress_handler(progress,100)
  try:rows=self.store.db.execute(SCAN_SQL,args).fetchall()
  finally:self.store.db.set_progress_handler(None,0)
  self.assertEqual(len(rows),2);self.assertLessEqual(ticks[0],100)
