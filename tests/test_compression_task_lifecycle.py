"""Waiting compression versions settle atomically; active leases retain completion CAS."""
import sqlite3,unittest
import test_compression_policy_execution as fixtures
from seraph_platform.processing import CacheProcessing
from seraph_platform.forgetting_requests import ForgettingRequests
from seraph_platform.forgetting_stop import ForgettingStop


class CompressionTaskLifecycleTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.CompressionPolicyExecutionTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f
 def job(self,key):return self.h.job(key)
 def test_later_write_immediately_supersedes_future_waiting_task(self):
  self.h.baseline();key=self.h.write(160)['compression']['job_id'];old=self.job(key)
  newer=self.h.write(175,revision=3)['compression']['job_id']
  settled=self.job(key);self.assertEqual(settled['state'],'superseded');self.assertEqual(settled['fencing_token'],old['fencing_token']+1)
  self.assertEqual(settled['attempts'],0);self.assertGreater(settled['run_after'],self.h.now[0]);self.assertEqual(self.job(newer)['state'],'queued')
  self.assertEqual(self.f.transport.calls,1)
 def test_policy_edit_does_not_supersede_or_retarget_existing_future_task(self):
  self.h.baseline();key=self.h.write(160)['compression']['job_id'];before=self.job(key)
  self.h.save(target_ratio=.3,cooldown_seconds=0)
  after=self.job(key)
  for field in ('state','fencing_token','run_after','payload','input_versions'):self.assertEqual(after[field],before[field])
 def test_failed_cache_commit_rolls_back_supersession_and_content_together(self):
  self.h.baseline();key=self.h.write(160)['compression']['job_id']
  self.f.store.db.execute("CREATE TRIGGER reject_cache_lifecycle BEFORE INSERT ON outbox WHEN NEW.event_type='cache.updated' BEGIN SELECT RAISE(ABORT,'synthetic failure'); END")
  before=list(self.f.store.db.iterdump())
  with self.assertRaises(sqlite3.IntegrityError):self.h.write(175,revision=3)
  self.assertEqual(list(self.f.store.db.iterdump()),before);self.assertEqual(self.job(key)['state'],'queued')
 def test_running_task_uses_completion_version_check_after_concurrent_write(self):
  self.f.extract_pending();queue=self.f.cache.queue;running=queue.claim(self.f.agent,self.f.scope,kinds=['memory.compress'],lease_seconds=60)
  self.f.cache.write(self.f.agent,self.f.scope,self.h.key,content=self.h.content(175),expected_revision=1,reason='Synthetic in-flight update',operation_id='lifecycle-running-edit')
  current=self.job(running['id']);self.assertEqual(current['state'],'running');self.assertEqual(current['fencing_token'],running['fencing_token'])
  applied=[];result=queue.complete(self.f.agent,self.f.scope,running['id'],running['fencing_token'],result={'synthetic':True},effect=lambda:applied.append(True))
  self.assertEqual(result['state'],'superseded');self.assertEqual(applied,[]);self.assertEqual(self.f.transport.calls,0)
 def test_exhausted_expired_compression_and_manual_leases_become_failed(self):
  queue=self.f.cache.queue
  for attempt in range(3):
   running=queue.claim(self.f.agent,self.f.scope,kinds=['memory.compress'],lease_seconds=1)
   if attempt<2:
    waiting=queue.retry(self.f.agent,self.f.scope,running['id'],running['fencing_token'],error_code='MODEL_UNAVAILABLE',base_delay=1)
    self.h.now[0]=waiting['run_after']
  self.h.now[0]+=2;self.assertEqual(self.f.cache.run_one(self.f.agent,self.f.scope)['state'],'idle')
  failed=self.job(running['id']);self.assertEqual(failed['state'],'failed');self.assertEqual(failed['error_code'],'LEASE_EXHAUSTED');self.assertEqual(failed['attempts'],3)
  receipt=CacheProcessing(self.f.store).manual_summary(self.f.agent,self.f.scope,cache_id=self.h.key,content='Keep decision.',expected_revision=1,expected_processing_revision=1,expected_model_revision=1,reason='Synthetic manual lease',operation_id='lifecycle-manual')
  leased=queue.claim(self.f.agent,self.f.scope,kinds=['memory.manual_summary'],job_id=receipt['job_id'],lease_seconds=1)
  self.h.now[0]+=2;self.assertEqual(self.f.cache.run_one(self.f.agent,self.f.scope)['state'],'idle')
  self.assertEqual(self.job(leased['id'])['error_code'],'LEASE_EXHAUSTED');self.assertEqual(self.f.transport.calls,0)
 def test_source_stop_fences_future_task_before_its_deadline(self):
  self.h.baseline();key=self.h.write(160)['compression']['job_id'];archive=self.job(key)['payload']['archived_source_id']
  requests=ForgettingRequests(self.f.store);review=requests.plans.preview(self.f.admin,self.f.scope,source_id=archive)
  record=requests.record(self.f.admin,self.f.scope,review=review,reason='Synthetic future stop',operation_id='lifecycle-stop-record',confirm_record_only=True)
  ForgettingStop(requests).apply(self.f.admin,self.f.scope,request_id=record['receipt']['request_id'],expected_revision=1,review=review,reason='Synthetic future stop',operation_id='lifecycle-stop-apply',confirm_local_stop=True)
  self.assertEqual(self.job(key)['state'],'superseded');self.assertGreater(self.job(key)['run_after'],self.h.now[0]);self.assertEqual(self.f.cache.run_one(self.f.agent,self.f.scope)['state'],'idle')
  self.assertEqual(self.f.cache.get(self.f.agent,self.f.scope,self.h.key)['content'],self.h.content(160));self.assertEqual(self.f.transport.calls,1)
