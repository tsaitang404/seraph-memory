"""Durable caller summaries wait for extraction and recheck authority on apply."""
import sqlite3,unittest
import test_cache_processing as fixtures


class ManualSummaryDependencyTests(unittest.TestCase):
 def setUp(self):
  self.f=fixtures.ProcessingTests();self.f.setUp();self.addCleanup(self.f.doCleanups);self.key=self.f.make()
 def submit(self,operation_id='manual-dependency-submit'):
  return self.f.processing.manual_summary(self.f.agent,self.f.scope,cache_id=self.key,content='Keep decision.',expected_revision=1,expected_processing_revision=1,expected_model_revision=1,reason='Synthetic durable summary',operation_id=operation_id)
 def head(self):return self.f.cache.get(self.f.admin,self.f.scope,self.key)
 def test_queued_candidate_survives_reopen_and_applies_only_after_real_extraction(self):
  receipt=self.submit();self.assertEqual(receipt['state'],'queued');self.assertEqual(self.head()['revision'],1)
  from seraph_platform import PlatformStore
  other=PlatformStore(self.f.store.path)
  try:
   from seraph_platform.queue import JobQueue
   job=JobQueue(other).get(self.f.agent,self.f.scope,receipt['job_id']);self.assertEqual(job['payload']['content'],'Keep decision.')
  finally:other.close()
  self.assertEqual(self.f.cache.run_one(self.f.agent,self.f.scope)['reason'],'EXTRACTION_INCOMPLETE')
  self.f.extract_pending();self.assertEqual(self.f.cache.run_one(self.f.agent,self.f.scope)['state'],'succeeded')
  self.assertEqual(self.head()['content'],'Keep decision.');self.assertEqual(self.head()['content_origin'],'manual_summary')
  before=list(self.f.store.db.iterdump());self.assertEqual(self.submit(),receipt);self.assertEqual(list(self.f.store.db.iterdump()),before)
 def test_failed_extraction_retains_original_candidate_and_unconsumed_manual_task(self):
  receipt=self.submit();from seraph_platform.extraction import Extraction
  from test_extraction import FixtureLanguage
  model=FixtureLanguage();model.mode='malformed';self.assertEqual(Extraction(self.f.store,transport=model).run_one(self.f.agent,self.f.scope)['state'],'failed')
  self.assertEqual(self.f.cache.run_one(self.f.agent,self.f.scope)['dependency_state'],'failed')
  row=self.f.store.db.execute('SELECT state,attempts FROM jobs WHERE id=?',(receipt['job_id'],)).fetchone();self.assertEqual(tuple(row),('queued',0));self.assertEqual(self.head()['revision'],1)
 def test_later_cache_edit_supersedes_candidate_without_overwriting_new_content(self):
  receipt=self.submit();self.f.cache.write(self.f.agent,self.f.scope,self.key,content='Newer working content',expected_revision=1,reason='Synthetic concurrent edit',operation_id='manual-newer')
  self.f.cache.run_one(self.f.agent,self.f.scope)
  self.assertEqual(self.head()['content'],'Newer working content');self.assertEqual(self.f.store.db.execute('SELECT state FROM jobs WHERE id=?',(receipt['job_id'],)).fetchone()[0],'superseded')
 def test_revoked_submitter_is_not_bypassed_by_admin_worker(self):
  receipt=self.submit();self.f.extract_pending();self.f.store.set_grants(self.f.admin,self.f.agent.principal_id,self.f.scope,['read'])
  self.assertEqual(self.f.cache.run_one(self.f.admin,self.f.scope)['state'],'failed');self.assertEqual(self.head()['revision'],1)
  self.assertEqual(self.f.store.db.execute('SELECT state FROM jobs WHERE id=?',(receipt['job_id'],)).fetchone()[0],'failed')
 def test_apply_commit_failure_keeps_candidate_queued_without_partial_summary(self):
  receipt=self.submit();self.f.extract_pending()
  self.f.store.db.execute("CREATE TRIGGER reject_manual_apply BEFORE UPDATE OF state ON jobs WHEN NEW.kind='memory.manual_summary' AND NEW.state='succeeded' BEGIN SELECT RAISE(ABORT,'synthetic failure'); END")
  before=list(self.f.store.db.iterdump())
  with self.assertRaises(sqlite3.IntegrityError):self.f.cache.run_one(self.f.agent,self.f.scope)
  self.assertEqual(list(self.f.store.db.iterdump()),before);self.assertEqual(self.head()['revision'],1)
 def test_succeeded_label_without_persisted_extraction_report_cannot_apply_candidate(self):
  receipt=self.submit();queue=self.f.processing.queue
  job=queue.claim(self.f.agent,self.f.scope,job_id=receipt['extraction_job_id'],kinds=['knowledge.extract'])
  queue.complete(self.f.agent,self.f.scope,job['id'],job['fencing_token'],result={})
  self.assertEqual(self.submit(operation_id='manual-incomplete-report')['state'],'queued')
  self.assertEqual(self.f.cache.run_one(self.f.agent,self.f.scope)['reason'],'EXTRACTION_INCOMPLETE');self.assertEqual(self.head()['revision'],1)
 def test_stopped_archive_fences_pending_candidate_even_when_original_source_is_not_stopped(self):
  receipt=self.submit();self.f.extract_pending();dependency=self.f.processing.queue.get(self.f.agent,self.f.scope,receipt['extraction_job_id'])
  from seraph_platform.forgetting_requests import ForgettingRequests
  from seraph_platform.forgetting_stop import ForgettingStop
  requests=ForgettingRequests(self.f.store);review=requests.plans.preview(self.f.admin,self.f.scope,source_id=dependency['payload']['source_id'])
  recorded=requests.record(self.f.admin,self.f.scope,review=review,reason='Synthetic archive stop',operation_id='candidate-stop-record',confirm_record_only=True)
  stop=ForgettingStop(requests).apply(self.f.admin,self.f.scope,request_id=recorded['receipt']['request_id'],expected_revision=1,review=review,reason='Synthetic archive stop',operation_id='candidate-stop-apply',confirm_local_stop=True)
  self.assertGreaterEqual(stop['receipt']['jobs_superseded'],1);self.assertEqual(self.f.cache.run_one(self.f.agent,self.f.scope)['state'],'idle')
  self.assertEqual(self.head()['revision'],1);self.assertEqual(self.f.store.db.execute('SELECT state FROM jobs WHERE id=?',(receipt['job_id'],)).fetchone()[0],'superseded')
