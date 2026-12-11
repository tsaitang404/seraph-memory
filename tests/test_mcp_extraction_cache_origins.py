"""Authenticated MCP reads the persisted cache-origin report without extra work."""
import json,unittest
import test_mcp_cache_write_output as fixtures
from test_memory_cache import CompressionFixture
from test_cache_append_pipeline import SegmentFacts


class ExtractionCacheOriginsMCPTests(unittest.TestCase):
 def test_real_extraction_report_is_readable_after_dropping_to_readonly_grants(self):
  h=fixtures.CacheWriteOutputTests();h.setUp();self.addCleanup(h.doCleanups);f=h.f;h.model()
  f.store.set_grants(f.owner,f.agent.principal_id,f.scope,['read','write','work'])
  compression=CompressionFixture();f.service.caches.transport=compression;f.service.extraction.transport=SegmentFacts()
  def raw(name,args):
   result=h.h.raw(name,args);self.assertFalse(result['isError']);return json.loads(result['content'][0]['text'])
  created=h.create(content='Keep this decision. '+('Transient detail. '*12),capacity_chars=100,auto_compress=True)
  self.assertEqual(raw('extraction_run_one',{})['state'],'succeeded')
  self.assertEqual(raw('memory_cache_compress_run_one',{})['state'],'succeeded')
  h.rpc('memory_cache_append',dict(cache_id=created['cache_id'],fragment='\nDelta fact.',expected_revision=2,reason='Synthetic MCP origins',operation_id='origins-mcp-append'))
  source=h.rpc('memory_cache_get',dict(cache_id=created['cache_id']))['source_id']
  archive=f.store.db.execute('SELECT archived_source_id FROM l1_archives WHERE source_id=? AND source_revision=3',(source,)).fetchone()[0]
  job=raw('extraction_enqueue',dict(source_id=archive,source_revision=1,model_revision=1))
  done=raw('extraction_run_one',{});self.assertEqual(done['id'],job['id']);self.assertEqual(done['state'],'succeeded')
  f.store.set_grants(f.owner,f.agent.principal_id,f.scope,['read']);before=list(f.store.db.iterdump());calls=compression.calls
  stored=raw('extraction_get',dict(job_id=job['id']));self.assertEqual(stored['result'],done['result'])
  report=stored['result']['evidence_origins'];self.assertEqual([item['origin']['span_origin'] for item in report['items']],['model_derived','agent_append'])
  self.assertFalse(report['current_truth_assessed']);self.assertFalse(report['promotion_performed'])
  self.assertEqual(list(f.store.db.iterdump()),before);self.assertEqual(compression.calls,calls)
