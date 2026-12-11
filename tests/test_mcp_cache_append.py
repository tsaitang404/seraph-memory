"""Incremental L1 writes share native CAS, immutable archives and receipt guards."""
import unittest
from unittest.mock import patch
import test_mcp_cache_write_output as fixtures


class CacheAppendTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.CacheWriteOutputTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f
  self.key=self.h.create(content='起点🙂')['cache_id']
 def args(self,**kw):
  value=dict(cache_id=self.key,fragment='\n 后续🙂\n',expected_revision=1,reason='Synthetic incremental memory',operation_id='append-first');value.update(kw);return value
 def rpc(self,**kw):return self.h.rpc('memory_cache_append',self.args(**kw))
 def raw(self,**kw):return self.h.h.raw('memory_cache_append',self.args(**kw))
 def read(self,**kw):return self.h.rpc('memory_cache_get',dict(cache_id=self.key,**kw))
 def test_exact_unicode_suffix_history_and_historical_retry_without_duplicate_append(self):
  args=self.args();receipt=self.rpc();self.assertEqual((receipt['revision'],receipt['source_revision']),(2,2))
  self.assertEqual(self.read()['content'],'起点🙂\n 后续🙂\n');self.assertEqual(self.read(cache_revision=1)['content'],'起点🙂')
  self.rpc(fragment='tail',expected_revision=2,operation_id='append-next')
  before=self.h.h.snapshot();self.assertEqual(self.h.rpc('memory_cache_append',args,version='2025-03-26'),receipt)
  self.assertEqual(self.h.h.snapshot(),before);self.assertEqual(self.read()['content'],'起点🙂\n 后续🙂\ntail')
  self.assertEqual(self.f.store.db.execute('SELECT count(*) FROM l1_archives WHERE source_id=?',(self.read()['source_id'],)).fetchone()[0],3)
 def test_stale_revision_and_reused_operation_cannot_append_twice(self):
  self.rpc();before=self.h.h.snapshot()
  for values,error in [({'fragment':'changed'},'OPERATION_REUSED'),({'operation_id':'append-stale'},'REVISION_CONFLICT')]:
   result=self.raw(**values);self.assertTrue(result['isError']);self.assertEqual(result['content'][0]['text'],error);self.assertEqual(self.h.h.snapshot(),before)
 def test_empty_or_nontext_fragments_leave_no_partial_mutation(self):
  for fragment in ('',None,True,{},[]):
   before=self.h.h.snapshot();self.assertTrue(self.raw(fragment=fragment)['isError']);self.assertEqual(self.h.h.snapshot(),before)
  self.rpc(fragment=' ');self.assertEqual(self.read()['content'],'起点🙂 ')
 def test_output_contract_failure_rolls_back_append_archive_and_receipt(self):
  self.h.h.rollback_and_retry('memory_cache_append',self.args(),expected_revision=2)
  self.assertEqual(self.read()['content'],'起点🙂\n 后续🙂\n')
 def test_automatic_threshold_only_queues_without_calling_model(self):
  self.h.model();self.h.rpc('memory_cache_configure',dict(cache_id=self.key,capacity_chars=64,auto_compress=True,compress_at=.8,
   compression_mode='abstractive',expected_revision=1,reason='Synthetic append threshold',operation_id='append-configure'))
  with patch.object(self.f.service.caches.transport,'language',side_effect=AssertionError('No inline model')):
   receipt=self.rpc(fragment='x'*60,expected_revision=2)
  self.assertEqual(receipt['compression']['state'],'queued')
  job=self.f.service.caches.queue.get(self.f.agent,self.f.scope,receipt['compression']['job_id']);self.assertEqual(job['payload']['cache_revision'],3)
  self.assertEqual(self.f.store.db.execute('SELECT count(*) FROM assertions').fetchone()[0],0)
 def test_readonly_identity_is_denied(self):
  self.f.store.set_grants(self.f.owner,self.f.agent.principal_id,self.f.scope,['read']);before=self.h.h.snapshot()
  self.assertTrue(self.raw()['isError']);self.assertEqual(self.h.h.snapshot(),before)
  credential=self.f.service.authenticate('Bearer '+self.f.token)
  self.assertNotIn('memory_cache_append',{d['name'] for d in self.f.service.native_descriptors(credential,scope_id=self.f.scope)})
 def test_combined_utf8_source_budget_is_checked_before_any_commit(self):
  from seraph_platform import PlatformError
  before=self.h.h.snapshot()
  with self.assertRaises(PlatformError) as caught:
   self.f.service.caches.append(self.f.agent,self.f.scope,**self.args(fragment='🙂'*125000))
  self.assertEqual(caught.exception.code,'INPUT_INVALID');self.assertEqual(self.h.h.snapshot(),before)
 def test_cache_from_another_scope_cannot_be_read_or_appended(self):
  other=self.f.store.create_scope(self.f.owner,'Synthetic isolated append scope')
  key=self.f.service.caches.create(self.f.owner,other,name='memory/WORKING.md',content='Other scope',auto_compress=False,operation_id='append-other-cache')['cache_id']
  before=self.h.h.snapshot();result=self.raw(cache_id=key)
  self.assertTrue(result['isError']);self.assertEqual(result['content'][0]['text'],'NOT_FOUND');self.assertEqual(self.h.h.snapshot(),before)
 def test_competing_appends_do_not_drop_or_duplicate_text(self):
  from concurrent.futures import ThreadPoolExecutor
  import threading
  barrier=threading.Barrier(2)
  def request(index):
   barrier.wait(timeout=10);return index,self.raw(fragment=str(index),operation_id='append-contender-'+str(index))
  with ThreadPoolExecutor(max_workers=2) as pool:results=list(pool.map(request,range(2)))
  winners=[index for index,result in results if not result['isError']];self.assertEqual(len(winners),1)
  loser=next(result for _,result in results if result['isError']);self.assertEqual(loser['content'][0]['text'],'REVISION_CONFLICT')
  self.assertEqual(self.read()['content'],'起点🙂'+str(winners[0]));self.assertEqual(self.read()['revision'],2)
 def test_live_catalog_declares_fragment_and_guarded_write(self):
  from seraph_platform.tool_outputs import metadata,TRANSACTIONAL_WRITES
  descriptor=next(d for d in self.f.service.descriptors() if d['name']=='memory_cache_append')
  self.assertEqual(descriptor['inputSchema']['properties']['fragment']['minLength'],1)
  self.assertIn('fragment',descriptor['inputSchema']['required']);self.assertIn('memory_cache_append',TRANSACTIONAL_WRITES)
  self.assertFalse(metadata('memory_cache_append')['annotations']['readOnlyHint'])
