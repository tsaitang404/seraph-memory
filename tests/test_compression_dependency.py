"""Automatic compression waits for real same-archive extraction, not loop order."""
import json,sqlite3,unittest
import test_memory_cache as fixtures
from test_extraction import FixtureLanguage
from seraph_platform.extraction import Extraction
from seraph_platform.compression_dependency import run_ready
from seraph_platform.worker import PipelineWorker
from seraph_platform.processing import CacheProcessing
from seraph_platform.skills import SkillRegistry


class CompressionDependencyTests(unittest.TestCase):
 def setUp(self):
  self.f=fixtures.CacheTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
  self.model=FixtureLanguage();self.extract=Extraction(self.f.store,transport=self.model)
 def step(self):return run_ready(self.f.cache,self.f.agent,self.f.scope)
 def create(self,**kw):return self.f.create(**kw)['cache_id']
 def test_missing_extraction_is_queued_and_compression_attempt_is_not_consumed(self):
  key=self.create();value=self.step();self.assertEqual(value,dict(state='blocked',reason='EXTRACTION_INCOMPLETE',dependency_state='queued'))
  self.assertEqual(self.f.cache.get(self.f.agent,self.f.scope,key)['revision'],1)
  self.assertEqual(self.f.transport.calls,0)
  row=self.f.store.db.execute("SELECT state,attempts FROM jobs WHERE kind='memory.compress'").fetchone();self.assertEqual(tuple(row),('queued',0))
  before=self.f.store.db.total_changes;self.assertEqual(self.step(),value);self.assertEqual(self.f.store.db.total_changes,before)
 def test_real_extraction_commit_allows_compression_without_waiting_for_embeddings(self):
  key=self.create();self.step();self.assertEqual(self.extract.run_one(self.f.agent,self.f.scope)['state'],'succeeded')
  self.assertEqual(self.f.store.db.execute('SELECT count(*) FROM extraction_claims').fetchone()[0],1)
  self.assertEqual(self.step()['state'],'succeeded');self.assertEqual(self.f.cache.get(self.f.agent,self.f.scope,key)['content'],'Keep decision.')
  self.assertEqual(self.f.transport.calls,1)
 def test_failed_dependency_keeps_original_and_does_not_retry_or_consume_compression(self):
  key=self.create();self.step();self.model.mode='malformed';self.assertEqual(self.extract.run_one(self.f.agent,self.f.scope)['state'],'failed')
  for _ in range(3):self.assertEqual(self.step()['dependency_state'],'failed')
  self.assertEqual(self.f.cache.get(self.f.agent,self.f.scope,key)['revision'],1);self.assertEqual(self.f.transport.calls,0)
  self.assertEqual(self.f.store.db.execute("SELECT attempts FROM jobs WHERE kind='memory.compress'").fetchone()[0],0)
  self.assertEqual(self.f.store.db.execute("SELECT count(*) FROM jobs WHERE kind='knowledge.extract'").fetchone()[0],1)
 def test_ready_other_cache_is_not_starved_by_failed_dependency(self):
  self.create(name='memory/a.md',operation_id='dependency-a');self.create(name='memory/b.md',operation_id='dependency-b')
  self.assertEqual(self.step()['state'],'blocked')
  first=self.f.store.db.execute("SELECT id FROM jobs WHERE kind='knowledge.extract' ORDER BY run_after,created_at,id LIMIT 1").fetchone()[0]
  self.model.mode='malformed';self.assertEqual(self.extract.run_one(self.f.agent,self.f.scope)['id'],first)
  self.model.mode='valid';self.assertEqual(self.extract.run_one(self.f.agent,self.f.scope)['state'],'succeeded')
  self.assertEqual(self.step()['state'],'succeeded');self.assertEqual(self.f.transport.calls,1)
  self.assertEqual(self.step()['state'],'blocked')
 def test_source_revision_change_supersedes_old_compression_without_model_call(self):
  key=self.create();self.step()
  self.f.cache.write(self.f.agent,self.f.scope,key,content='A newer short cache.',expected_revision=1,reason='Synthetic edit',operation_id='dependency-new-cache')
  self.assertEqual(self.step()['state'],'idle');self.assertEqual(self.f.transport.calls,0)
  self.assertEqual(self.f.cache.get(self.f.agent,self.f.scope,key)['content'],'A newer short cache.')
  self.assertEqual(self.f.store.db.execute("SELECT state FROM jobs WHERE kind='memory.compress'").fetchone()[0],'superseded')
 def test_actual_pipeline_failure_never_enters_compression_model_call(self):
  key=self.create();self.model.mode='malformed'
  result=PipelineWorker(self.f.store,transport=self.model).step(self.f.agent,self.f.scope)
  self.assertEqual(result['extraction']['state'],'failed');self.assertEqual(result['compression']['reason'],'EXTRACTION_INCOMPLETE')
  self.assertEqual(self.model.calls,1);self.assertEqual(self.f.cache.get(self.f.agent,self.f.scope,key)['revision'],1)
 def test_bounded_scan_reports_incomplete_coverage_instead_of_claiming_all_blocked(self):
  self.create(name='memory/first.md',operation_id='dependency-first');self.create(name='memory/second.md',operation_id='dependency-second')
  self.assertEqual(run_ready(self.f.cache,self.f.agent,self.f.scope,limit=1),dict(state='blocked',reason='COMPRESSION_DEPENDENCY_SCAN_LIMIT'))
  self.assertEqual(self.f.transport.calls,0)
 def test_ready_dependency_beyond_scan_window_is_not_starved_by_failed_head(self):
  self.create(name='memory/window-a.md',operation_id='window-a');self.create(name='memory/window-b.md',operation_id='window-b')
  self.assertEqual(run_ready(self.f.cache,self.f.agent,self.f.scope,limit=1)['reason'],'COMPRESSION_DEPENDENCY_SCAN_LIMIT')
  self.model.mode='malformed';self.assertEqual(self.extract.run_one(self.f.agent,self.f.scope)['state'],'failed')
  self.model.mode='valid';self.assertEqual(self.extract.run_one(self.f.agent,self.f.scope)['state'],'succeeded')
  self.assertEqual(run_ready(self.f.cache,self.f.agent,self.f.scope,limit=1)['state'],'succeeded')
  self.assertEqual(self.f.transport.calls,1)
  self.assertEqual(run_ready(self.f.cache,self.f.agent,self.f.scope,limit=1)['dependency_state'],'failed')
 def test_success_label_without_report_does_not_displace_ready_task(self):
  self.create(name='memory/report-a.md',operation_id='report-a');self.create(name='memory/report-b.md',operation_id='report-b')
  queue=self.f.cache.queue;claimed=queue.claim(self.f.agent,self.f.scope,kinds=['knowledge.extract'])
  queue.complete(self.f.agent,self.f.scope,claimed['id'],claimed['fencing_token'],result={})
  self.assertEqual(self.extract.run_one(self.f.agent,self.f.scope)['state'],'succeeded')
  self.assertEqual(run_ready(self.f.cache,self.f.agent,self.f.scope,limit=1)['state'],'succeeded')
  self.assertEqual(run_ready(self.f.cache,self.f.agent,self.f.scope,limit=1),dict(state='blocked',reason='EXTRACTION_INCOMPLETE',dependency_state='succeeded'))
  self.assertEqual(self.f.transport.calls,1)
 def test_extraction_skill_is_fixed_at_compression_enqueue_even_after_explicit_rebinding(self):
  key=self.create();payload=json.loads(self.f.store.db.execute("SELECT payload_json FROM jobs WHERE kind='memory.compress'").fetchone()[0])
  job=payload['extraction_job_id'];dependency=json.loads(self.f.store.db.execute('SELECT payload_json FROM jobs WHERE id=?',(job,)).fetchone()[0])
  self.assertEqual(dependency['skill']['revision'],0)
  registry=SkillRegistry(self.f.store);registry.save_draft(self.f.agent,self.f.scope,'memory.extract',purpose='extract',instructions='New extraction guidance',expected_revision=0,reason='Synthetic draft',operation_id='dependency-extract-draft')
  registry.publish(self.f.admin,self.f.scope,'memory.extract',expected_revision=1,release_version='1.0.0',reason='Synthetic publication',operation_id='dependency-extract-publish')
  processing=CacheProcessing(self.f.store);old=processing.bindings_get(self.f.agent,self.f.scope,cache_id=key)
  document={purpose:dict(skill_id=value['skill_id'],revision=value['revision']) for purpose,value in old['skills'].items()};document['extract']['revision']=2
  processing.bindings_set(self.f.agent,self.f.scope,cache_id=key,document=document,expected_revision=1,reason='Synthetic explicit switch',operation_id='dependency-extract-bind')
  self.assertEqual(self.extract.run_one(self.f.agent,self.f.scope)['id'],job)
  self.assertEqual(self.step()['state'],'succeeded')
  self.assertEqual(self.f.store.db.execute("SELECT count(*) FROM jobs WHERE kind='knowledge.extract'").fetchone()[0],1)
  self.assertEqual(json.loads(self.f.store.db.execute('SELECT payload_json FROM jobs WHERE id=?',(job,)).fetchone()[0])['skill']['revision'],0)
 def test_failed_compression_enqueue_does_not_leave_orphan_extraction_task(self):
  key=self.create(auto_compress=False)
  self.f.store.db.execute("CREATE TRIGGER reject_dependency_compression BEFORE INSERT ON jobs WHEN NEW.kind='memory.compress' BEGIN SELECT RAISE(ABORT,'synthetic failure'); END")
  before=list(self.f.store.db.iterdump())
  with self.assertRaises(sqlite3.IntegrityError):self.f.cache.enqueue_compression(self.f.agent,self.f.scope,key,force=True)
  self.assertEqual(list(self.f.store.db.iterdump()),before)
 def test_public_compression_entry_cannot_bypass_pending_dependency_or_lease_validation(self):
  key=self.create();value=self.f.cache.run_one(self.f.agent,self.f.scope)
  self.assertEqual(value['reason'],'EXTRACTION_INCOMPLETE');self.assertEqual(self.f.transport.calls,0)
  self.assertEqual(self.f.cache.get(self.f.agent,self.f.scope,key)['revision'],1)
  from seraph_platform import PlatformError
  with self.assertRaises(PlatformError):self.f.cache.run_one(self.f.agent,self.f.scope,lease_seconds=False)
 def stop_archive(self,key):
  from seraph_platform.forgetting_requests import ForgettingRequests
  from seraph_platform.forgetting_stop import ForgettingStop
  source=self.f.cache.get(self.f.admin,self.f.scope,key)['source_id']
  archive=self.f.store.db.execute('SELECT archived_source_id FROM l1_archives WHERE source_id=? AND source_revision=1',(source,)).fetchone()[0]
  requests=ForgettingRequests(self.f.store);review=requests.plans.preview(self.f.admin,self.f.scope,source_id=archive)
  recorded=requests.record(self.f.admin,self.f.scope,review=review,reason='Synthetic archive stop',operation_id='compression-stop-record',confirm_record_only=True)
  return ForgettingStop(requests).apply(self.f.admin,self.f.scope,request_id=recorded['receipt']['request_id'],expected_revision=1,review=review,reason='Synthetic archive stop',operation_id='compression-stop-apply',confirm_local_stop=True)
 def test_stopped_archive_prevents_ready_model_compression(self):
  key=self.create();self.f.extract_pending();self.stop_archive(key)
  self.assertEqual(self.f.cache.run_one(self.f.agent,self.f.scope)['state'],'idle');self.assertEqual(self.f.transport.calls,0)
  self.assertEqual(self.f.cache.get(self.f.agent,self.f.scope,key)['revision'],1)
 def test_archive_stop_during_model_call_fences_the_late_result(self):
  key=self.create();self.f.extract_pending();self.f.transport.hook=lambda:self.stop_archive(key)
  from seraph_platform import PlatformError
  with self.assertRaises(PlatformError):self.f.cache.run_one(self.f.agent,self.f.scope)
  self.assertEqual(self.f.transport.calls,1);self.assertEqual(self.f.cache.get(self.f.agent,self.f.scope,key)['revision'],1)
  self.assertEqual(self.f.store.db.execute('SELECT count(*) FROM cache_compressions').fetchone()[0],0)
