"""Report receipts, children and completion share one native transaction."""
import unittest,json
from unittest.mock import patch
import test_adjustment_scan_views as fixtures
from seraph_platform.adjustment_scheduler import AdjustmentScheduler
from seraph_platform.adjustment_assessment_scheduler import AdjustmentAssessmentScheduler
from seraph_platform.adjustment_execution_scheduler import AdjustmentExecutionScheduler,context
from seraph_platform.adjustment_policy import AdjustmentPolicy
from seraph_platform.adjustment_scan_receipts import record,operation,binding,COMMAND
from seraph_platform.core import digest,encode
from seraph_platform.queue import JobQueue
from seraph_platform import PlatformError

class ScanReceiptTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.AdjustmentScanViewTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f
 def scanners(self):
  f=self.f
  with f.store.transaction():
   policy=AdjustmentPolicy(f.store).binding(f.scope)
   AdjustmentAssessmentScheduler(f.store)._scan_enqueue(f.scope,policy,1)
   AdjustmentExecutionScheduler(f.store)._scan_enqueue(f.scope,context(f.store,f.scope),0)
  return [self.h.h.scheduler,AdjustmentAssessmentScheduler(f.store),AdjustmentExecutionScheduler(f.store)]
 def test_all_three_scans_store_exact_immutable_report_bound_to_job_and_owner(self):
  f=self.f
  for scheduler in self.scanners():
   done=scheduler.scan_one(f.agent,f.scope);self.assertEqual(done['state'],'succeeded')
   row=f.store.db.execute('SELECT * FROM operations WHERE operation_id=?',(operation(done['id']),)).fetchone()
   self.assertIsNotNone(row);self.assertEqual(row['principal_id'],done['lease_owner']);self.assertEqual(row['input_digest'],digest(dict(kind=COMMAND,scope_id=f.scope,payload=binding(done))));self.assertEqual(row['result_json'],encode(done['result']))
   with self.assertRaises(Exception):f.store.db.execute('UPDATE operations SET result_json=? WHERE operation_id=?',('{}',operation(done['id'])))
  self.assertEqual(self.h.h.h.h.calls,[])
 def test_receipt_insert_failure_rolls_back_scan_children_and_completion(self):
  f=self.f;native=f.store._command;before_jobs=[tuple(r) for r in f.store.db.execute('SELECT * FROM jobs ORDER BY id')]
  def broken(*args,**kw):
   value=native(*args,**kw)
   if len(args)>4 and args[4]==COMMAND:raise RuntimeError('synthetic report failure')
   return value
  with patch.object(f.store,'_command',side_effect=broken):
   with self.assertRaises(RuntimeError):self.h.h.scheduler.scan_one(f.agent,f.scope)
  row=f.store.db.execute('SELECT state FROM jobs WHERE id=?',(self.h.key,)).fetchone();self.assertEqual(row[0],'running')
  self.assertIsNone(f.store.db.execute('SELECT 1 FROM operations WHERE operation_id=?',(operation(self.h.key),)).fetchone());self.assertEqual(f.store.db.execute('SELECT count(*) FROM jobs').fetchone()[0],len(before_jobs))
 def test_report_cannot_be_written_outside_completion_transaction(self):
  f=self.f;job=JobQueue(f.store).get(f.agent,f.scope,self.h.key)
  with self.assertRaises(PlatformError):record(f.store,f.agent,f.scope,job,lambda:{})

 def test_unclaimed_and_forged_claimed_job_cannot_record_report(self):
  f=self.f;queue=JobQueue(f.store);job=queue.get(f.agent,f.scope,self.h.key)
  with f.store.transaction():
   with self.assertRaises(PlatformError):record(f.store,f.agent,f.scope,job,lambda:{})
   claimed=queue.claim(f.agent,f.scope,kinds=['knowledge.adjust-scan'],lease_seconds=600)
   for patch in ({'input_digest':'wrong'},{'payload':{}},{'kind':'knowledge.adjust-execution-scan'}):
    with self.assertRaises(PlatformError):record(f.store,f.agent,f.scope,{**claimed,**patch},lambda:{})
  self.assertIsNone(f.store.db.execute('SELECT 1 FROM operations WHERE operation_id=?',(operation(self.h.key),)).fetchone())
