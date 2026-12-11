"""Pre-dependency queue payloads retain identity and wait for real extraction."""
import unittest
import test_memory_cache as fixtures
from test_extraction import FixtureLanguage
from seraph_platform.extraction import Extraction
from seraph_platform.processing import resolve_skill
from seraph_platform.compression_policy import CompressionPolicy,DEFAULTS


class LegacyCompressionDependencyTests(unittest.TestCase):
 def setUp(self):
  self.f=fixtures.CacheTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
  self.key=self.f.create(auto_compress=False)['cache_id'];head=self.f.cache.get(self.f.agent,self.f.scope,self.key)
  archive=self.f.cache.archives.ensure(self.f.agent,self.f.scope,head['source_id'],head['source_revision'])
  # Reconstruct the old payload through the native queue; do not rewrite a new job.
  payload=dict(cache_id=self.key,cache_revision=1,source_id=head['source_id'],source_revision=1,
   archived_source_id=archive,model_revision=1,target_chars=60,mode='abstractive',recipe='evidence-segments-v2',
   skill=resolve_skill(self.f.store,self.f.agent,self.f.scope,'compress',cache_id=self.key))
  self.old=self.f.cache.queue.enqueue(self.f.agent,self.f.scope,kind='memory.compress',dedupe_key='legacy-compression-fixture',payload=payload,
   input_versions=[dict(type='cache',id=self.key,revision=1),dict(type='source',id=head['source_id'],revision=1),dict(type='model_configuration',id=self.f.scope,revision=1)])
  self.model=FixtureLanguage();self.extraction=Extraction(self.f.store,transport=self.model)
 def current(self):return self.f.cache.queue.get(self.f.agent,self.f.scope,self.old['id'])
 def test_missing_dependency_is_created_once_and_original_payload_stays_immutable(self):
  for _ in range(3):
   self.assertEqual(self.f.cache.run_one(self.f.agent,self.f.scope),dict(state='blocked',reason='EXTRACTION_INCOMPLETE',dependency_state='queued'))
  self.assertEqual(self.f.store.db.execute("SELECT count(*) FROM jobs WHERE kind='knowledge.extract'").fetchone()[0],1)
  self.assertEqual(self.current()['payload'],self.old['payload']);self.assertEqual(self.current()['input_digest'],self.old['input_digest'])
  self.assertEqual(self.current()['attempts'],0);self.assertEqual(self.f.transport.calls,0)
  self.assertEqual(self.extraction.run_one(self.f.agent,self.f.scope)['state'],'succeeded')
  self.assertEqual(self.f.cache.run_one(self.f.agent,self.f.scope)['id'],self.old['id'])
  self.assertEqual(self.current()['state'],'succeeded');self.assertEqual(self.current()['payload'],self.old['payload'])
  self.assertEqual(self.f.cache.get(self.f.agent,self.f.scope,self.key)['content'],'Keep decision.')
 def test_failed_extraction_does_not_consume_old_compression_attempt(self):
  self.f.cache.run_one(self.f.agent,self.f.scope);self.model.mode='malformed'
  self.assertEqual(self.extraction.run_one(self.f.agent,self.f.scope)['state'],'failed')
  for _ in range(2):self.assertEqual(self.f.cache.run_one(self.f.agent,self.f.scope)['dependency_state'],'failed')
  self.assertEqual(self.current()['attempts'],0);self.assertEqual(self.current()['state'],'queued')
  self.assertEqual(self.f.cache.get(self.f.agent,self.f.scope,self.key)['revision'],1);self.assertEqual(self.f.transport.calls,0)
 def test_reopened_database_reuses_dependency_and_applies_same_old_job(self):
  self.f.cache.run_one(self.f.agent,self.f.scope)
  dependency=self.f.store.db.execute("SELECT id FROM jobs WHERE kind='knowledge.extract'").fetchone()[0]
  from seraph_platform import PlatformStore
  from seraph_platform.cache import MemoryCache
  other=PlatformStore(self.f.store.path,clock=self.f.store.clock)
  try:
   cache=MemoryCache(other,transport=self.f.transport)
   self.assertEqual(cache.run_one(self.f.agent,self.f.scope)['dependency_state'],'queued')
   self.assertEqual(Extraction(other,transport=self.model).run_one(self.f.agent,self.f.scope)['id'],dependency)
   self.assertEqual(cache.run_one(self.f.agent,self.f.scope)['id'],self.old['id'])
   self.assertEqual(cache.get(self.f.agent,self.f.scope,self.key)['content'],'Keep decision.')
  finally:other.close()
  self.assertEqual(self.current()['payload'],self.old['payload'])
  self.assertEqual(self.f.store.db.execute("SELECT count(*) FROM jobs WHERE kind='knowledge.extract'").fetchone()[0],1)
 def test_current_budget_policy_does_not_retarget_old_job(self):
  CompressionPolicy(self.f.store).configure(self.f.agent,self.f.scope,cache_id=self.key,values=dict(DEFAULTS,target_ratio=.1,cooldown_seconds=86400),
   expected_revision=0,reason='Synthetic later policy',operation_id='legacy-later-budget')
  self.f.cache.run_one(self.f.agent,self.f.scope);self.assertEqual(self.extraction.run_one(self.f.agent,self.f.scope)['state'],'succeeded')
  self.assertEqual(self.f.cache.run_one(self.f.agent,self.f.scope)['state'],'succeeded')
  self.assertEqual(self.current()['payload']['target_chars'],60);self.assertNotIn('compression_policy',self.current()['payload'])
  self.assertEqual(self.current()['payload'],self.old['payload']);self.assertEqual(self.f.transport.calls,1)
