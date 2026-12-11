"""Real compression queue budgets, delayed wakeups and pinned policy versions."""
import unittest
import test_memory_cache as fixtures
from seraph_platform.compression_policy import CompressionPolicy,DEFAULTS,SYSTEM
from seraph_platform.processing import CacheProcessing
from seraph_platform.tool_outputs import validate


class CompressionPolicyExecutionTests(unittest.TestCase):
 def setUp(self):
  self.f=fixtures.CacheTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
  self.now=[self.f.store.clock()];self.f.store.clock=lambda:self.now[0]
  self.key=self.f.create(capacity_chars=200)['cache_id'];self.policy=CompressionPolicy(self.f.store)
 def job(self,key):return self.f.cache.queue.get(self.f.agent,self.f.scope,key)
 def content(self,size):return 'Keep this decision. '+'x'*(size-len('Keep this decision. '))
 def save(self,**values):return self.policy.configure(self.f.agent,self.f.scope,cache_id=self.key,values=dict(DEFAULTS,**values),expected_revision=0,reason='Synthetic execution budget',operation_id='execution-policy')
 def baseline(self):self.assertEqual(self.f.compress()['state'],'succeeded')
 def write(self,size,revision=2):return self.f.cache.write(self.f.agent,self.f.scope,self.key,content=self.content(size),expected_revision=revision,reason='Synthetic growth',operation_id='budget-write-'+str(revision))
 def test_default_target_is_forty_percent_and_queued_parameters_are_fixed(self):
  first=self.f.store.db.execute("SELECT id FROM jobs WHERE kind='memory.compress'").fetchone()[0];old=self.job(first)
  self.assertEqual(old['payload']['target_chars'],80);self.assertEqual(old['payload']['compression_policy'],dict(revision=0,values=dict(DEFAULTS)))
  self.save(target_ratio=.2,cooldown_seconds=0)
  self.assertEqual(self.f.cache.enqueue_compression(self.f.agent,self.f.scope,self.key)['job_id'],first)
  self.assertEqual(self.job(first)['payload'],old['payload']);self.baseline()
  next_job=self.job(self.write(160)['compression']['job_id']);self.assertEqual(next_job['payload']['target_chars'],40);self.assertEqual(next_job['payload']['compression_policy']['revision'],1)
 def test_cooldown_queues_fixed_deadline_and_runs_without_another_write(self):
  self.baseline();receipt=self.write(160);queued=self.job(receipt['compression']['job_id'])
  self.assertEqual(queued['run_after'],self.now[0]+300);self.assertEqual(queued['payload']['not_before'],queued['run_after'])
  self.f.extract_pending();self.assertEqual(self.f.cache.run_one(self.f.agent,self.f.scope)['state'],'idle')
  self.now[0]+=300;self.assertEqual(self.f.cache.run_one(self.f.agent,self.f.scope)['state'],'succeeded')
  self.assertEqual(self.f.cache.get(self.f.agent,self.f.scope,self.key)['content'],'Keep decision.')
 def test_repeated_automatic_trigger_reuses_future_task_without_moving_deadline(self):
  self.baseline();receipt=self.write(160);key=receipt['compression']['job_id'];original=self.job(key)['run_after']
  self.now[0]+=100;self.assertEqual(self.f.cache.enqueue_compression(self.f.agent,self.f.scope,self.key)['job_id'],key)
  self.assertEqual(self.job(key)['run_after'],original);self.assertEqual(self.f.store.db.execute("SELECT count(*) FROM jobs WHERE kind='memory.compress'").fetchone()[0],2)
 def test_minimum_net_growth_defers_without_job_and_new_content_retriggers(self):
  self.baseline();self.save(min_growth_chars=150);receipt=self.write(160)
  decision=receipt['compression'];self.assertEqual(decision,dict(state='deferred',reason='COMPRESSION_MIN_GROWTH',policy_revision=1,required_growth_chars=150,observed_growth_chars=146))
  validate('memory_cache_write',receipt,arguments=dict(cache_id=self.key,expected_revision=2))
  self.assertEqual(self.f.store.db.execute("SELECT count(*) FROM jobs WHERE kind='memory.compress'").fetchone()[0],1)
  next_receipt=self.write(164,revision=3);self.assertEqual(next_receipt['compression']['state'],'queued')
 def test_full_capacity_bypasses_cooldown_and_growth_but_keeps_policy_target(self):
  self.baseline();self.save(cooldown_seconds=3600,min_growth_chars=1000,target_ratio=.3)
  queued=self.job(self.write(200)['compression']['job_id']);self.assertEqual(queued['run_after'],self.now[0]);self.assertEqual(queued['payload']['target_chars'],60)
  self.f.extract_pending();self.assertEqual(self.f.cache.run_one(self.f.agent,self.f.scope)['state'],'succeeded')
 def test_force_bypasses_growth_and_cooldown_and_old_future_job_cannot_overwrite(self):
  self.baseline();queued=self.write(160)['compression']['job_id']
  immediate=self.f.cache.enqueue_compression(self.f.agent,self.f.scope,self.key,force=True)['job_id'];self.assertNotEqual(queued,immediate)
  self.assertEqual(self.job(immediate)['run_after'],self.now[0]);self.f.extract_pending();self.assertEqual(self.f.cache.run_one(self.f.agent,self.f.scope)['id'],immediate)
  self.now[0]+=300;self.f.cache.run_one(self.f.agent,self.f.scope);self.assertEqual(self.job(queued)['state'],'superseded')
 def test_policy_target_is_capped_below_the_trigger_threshold(self):
  self.baseline();self.save(target_ratio=.9,cooldown_seconds=0)
  queued=self.job(self.write(160)['compression']['job_id']);self.assertEqual(queued['payload']['target_chars'],120)
 def test_corrupt_policy_blocks_compression_but_does_not_roll_back_new_memory(self):
  self.baseline();self.save();self.f.store.record_source(self.f.admin,self.f.scope,system=SYSTEM,external_id=self.key,content='{}',expected_revision=1,operation_id='execution-corrupt-policy')
  receipt=self.write(160);self.assertEqual(receipt['compression'],dict(state='blocked',reason='COMPRESSION_POLICY_UNAVAILABLE'))
  self.assertEqual(self.f.cache.get(self.f.agent,self.f.scope,self.key)['content'],self.content(160));validate('memory_cache_write',receipt,arguments=dict(cache_id=self.key,expected_revision=2))
 def test_workbench_exposes_delayed_run_time_without_task_payload(self):
  self.baseline();key=self.write(160)['compression']['job_id']
  data=CacheProcessing(self.f.store).get(self.f.agent,self.f.scope,cache_id=self.key)
  row=next(job for job in data['jobs'] if job['id']==key);self.assertEqual(row['run_after'],self.now[0]+300);self.assertNotIn('payload',row)
  validate('cache_workbench_get',data,arguments=dict(scope_id=self.f.scope,cache_id=self.key))


class CompressionPolicyWireTests(unittest.TestCase):
 def test_unicode_growth_is_character_based_and_invalid_deferred_result_rolls_back(self):
  import json
  import test_mcp_cache_write_output as wire
  from test_memory_cache import CompressionFixture
  from test_extraction import FixtureLanguage
  h=wire.CacheWriteOutputTests();self.addCleanup(h.doCleanups);h.setUp();f=h.f
  f.store.set_grants(f.owner,f.agent.principal_id,f.scope,['read','write','work']);h.model()
  f.service.caches.transport=CompressionFixture();f.service.extraction.transport=FixtureLanguage()
  key=h.create(content='Keep this decision. '+('Transient detail. '*12),capacity_chars=200,auto_compress=True)['cache_id']
  for name in ('extraction_run_one','memory_cache_compress_run_one'):
   phase=h.h.raw(name,{});self.assertFalse(phase['isError']);self.assertEqual(json.loads(phase['content'][0]['text'])['state'],'succeeded')
  CompressionPolicy(f.store).configure(f.owner,f.scope,cache_id=key,values=dict(DEFAULTS,min_growth_chars=150),expected_revision=0,reason='Synthetic Unicode growth',operation_id='wire-growth-policy')
  content='Keep this decision. '+'🙂'*(160-len('Keep this decision. '))
  args=dict(cache_id=key,content=content,expected_revision=2,reason='Synthetic character growth',operation_id='wire-growth-write')
  method,description=f.service.tools['memory_cache_write']
  def corrupt(*a,**kw):
   value=method(*a,**kw);value['compression']['observed_growth_chars']=value['compression']['required_growth_chars'];return value
  f.service.tools['memory_cache_write']=(corrupt,description);before=list(f.store.db.iterdump())
  try:
   result=h.h.raw('memory_cache_write',args);self.assertTrue(result['isError']);self.assertEqual(result['content'][0]['text'],'OUTPUT_CONTRACT_INVALID');self.assertNotIn('structuredContent',result)
   self.assertEqual(list(f.store.db.iterdump()),before)
  finally:f.service.tools['memory_cache_write']=(method,description)
  receipt=h.rpc('memory_cache_write',args);self.assertEqual(receipt['compression']['observed_growth_chars'],146)
  self.assertEqual(h.rpc('memory_cache_write',args,version='2025-03-26'),receipt)
  self.assertEqual(h.rpc('memory_cache_get',dict(cache_id=key))['content'],content);self.assertEqual(f.service.caches.transport.calls,1)
