"""Source report completion requests owner-bound work without lending identity."""
import unittest
from unittest.mock import patch
from seraph_platform import PlatformError,Session
from seraph_platform.source_adjudication_tasks import SourceAdjudicationTasks,KIND
from seraph_platform.source_review_adjudication import SourceAdjudication
from seraph_platform.core import request_authority
import test_source_review_adjudication as fixtures
class AdjudicationTaskTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.SourceAdjudicationTests();self.addCleanup(self.h.doCleanups);self.h.setUp();self.store=self.h.store;self.admin=self.h.admin;self.agent=self.h.agent;self.scope=self.h.scope;self.parent=self.h.job;self.api=SourceAdjudicationTasks(self.store);self.job=self.store.db.execute('SELECT id FROM jobs WHERE kind=?',(KIND,)).fetchone()[0]
 def report(self,lease):return self.api.report(self.admin,self.scope,job_id=lease['job_id'],fencing_token=lease['fencing_token'],verdict='supports',quotes=['The host state is ready.'],reason='Synthetic independent owner source decision')
 def test_completion_enqueues_one_owner_bound_task_and_actual_owner_decides(self):
  job=self.store.db.execute('SELECT count(*) FROM jobs WHERE kind=?',(KIND,)).fetchone()[0];self.assertEqual(job,1);self.assertFalse(self.api.enqueue(self.admin,self.scope,source_review_job_id=self.parent)['created']);before=self.h.h.business()
  with self.assertRaises(PlatformError):self.api.claim(self.agent,self.scope,job_id=self.job)
  lease=self.api.claim(self.admin,self.scope,job_id=self.job);context=self.api.context(self.admin,self.scope,job_id=self.job);self.assertEqual(context['source_review_job_id'],self.parent);self.assertEqual(context['agent_observation']['verdict'],'insufficient');self.assertNotEqual(context['decision_preview']['reported_by'],self.admin.principal_id);value=self.report(lease);self.assertEqual(value['state'],'succeeded');self.assertEqual(value['decision_receipt']['verdict'],'supports');self.assertTrue(SourceAdjudication(self.store).get(self.agent,self.scope,source_review_job_id=self.parent)['eligible_for_preparation']);self.assertEqual(before,self.h.h.business());snapshot=list(self.store.db.iterdump());self.assertEqual(value,self.report(lease));self.assertEqual(snapshot,list(self.store.db.iterdump()))
 def test_context_reuses_one_current_basis_and_rechecks_each_request(self):
  from seraph_platform.source_adjudication_tasks import basis
  with patch('seraph_platform.source_adjudication_tasks.basis',wraps=basis) as checked:
   context=self.api.context(self.admin,self.scope,job_id=self.job)
  self.assertEqual(checked.call_count,1);self.assertTrue(context['task_versions_current']);self.assertEqual(context['agent_observation']['verdict'],'insufficient')
  self.h.decide(verdict='contradicts')
  with self.assertRaises(PlatformError) as error:self.api.context(self.admin,self.scope,job_id=self.job)
  self.assertEqual(error.exception.code,'REVISION_CONFLICT')
 def test_context_rejects_changed_task_references_without_source_text(self):
  native=self.api._job
  def changed(*args):
   job=native(*args);return {**job,'input_versions':[]}
  with patch.object(self.api,'_job',side_effect=changed),self.assertRaises(PlatformError) as error:self.api.context(self.admin,self.scope,job_id=self.job)
  self.assertEqual(error.exception.code,'REVISION_CONFLICT')
 def test_manual_decision_first_supersedes_queued_work_without_overwrite(self):
  self.h.decide(verdict='contradicts');self.assertIsNone(self.api.claim(self.admin,self.scope,job_id=self.job));self.assertEqual(self.api.get(self.agent,self.scope,job_id=self.job)['state'],'superseded');self.assertEqual(SourceAdjudication(self.store).get(self.agent,self.scope,source_review_job_id=self.parent)['observation']['verdict'],'contradicts')
 def test_late_native_decision_failure_rolls_back_task_and_all_decision_receipts(self):
  lease=self.api.claim(self.admin,self.scope,job_id=self.job);before=list(self.store.db.iterdump());native=self.store._event
  def reject(*args,**kwargs):
   native(*args,**kwargs)
   if args[4]=='assertion.evidence_source_adjudicated':raise RuntimeError('Synthetic decision effect failure')
  with patch.object(self.store,'_event',side_effect=reject),self.assertRaises(RuntimeError):self.report(lease)
  self.assertEqual(before,list(self.store.db.iterdump()));self.assertEqual(self.report(lease)['state'],'succeeded')
 def test_no_admin_ceiling_can_claim_or_complete_owner_work(self):
  with request_authority([self.scope],['read','write','accept','work']),self.assertRaises(PlatformError):self.api.claim(self.admin,self.scope,job_id=self.job)
 def test_parent_report_and_child_request_roll_back_together_on_scheduling_failure(self):
  import test_evidence_source_reviews as source
  h=source.SourceReviewTests();self.addCleanup(h.doCleanups);h.setUp();lease=h.claim();before=list(h.store.db.iterdump())
  with patch.object(SourceAdjudicationTasks,'_enqueue',side_effect=RuntimeError('Synthetic followup enqueue failure')),self.assertRaises(RuntimeError):h.report(lease)
  self.assertEqual(before,list(h.store.db.iterdump()));self.assertEqual(h.api.get(h.agent,h.scope,job_id=lease['job_id'])['state'],'running');h.report(lease);self.assertEqual(h.store.db.execute('SELECT count(*) FROM jobs WHERE kind=?',(KIND,)).fetchone()[0],1)
