"""Agents can inspect exact cache spans under read-only scoped authority."""
import hashlib,unittest
import test_mcp_knowledge_output as fixtures
import test_mcp_record_output as wire
from seraph_platform import PlatformError
from seraph_platform.tool_outputs import validate,metadata


class CacheSpanOriginMCPTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.KnowledgeOutputTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f
  self.key=self.h.rpc('memory_cache_create',dict(name='memory/SPAN.md',content='head',auto_compress=False,operation_id='span-mcp-cache'))['cache_id']
  self.h.rpc('memory_cache_append',dict(cache_id=self.key,fragment='\ntail',expected_revision=1,reason='Synthetic Agent span',operation_id='span-mcp-append'))
  self.source=self.h.rpc('memory_cache_get',dict(cache_id=self.key))['source_id']
 def args(self,**kw):
  args=dict(source_id=self.source,source_revision=2,start=4,end=9);args.update(kw);return args
 def rpc(self,**kw):return self.h.rpc('cache_evidence_span_get',self.args(**kw))
 def raw(self,**kw):return wire.RecordOutputTests.raw(self,'cache_evidence_span_get',self.args(**kw))
 def snapshot(self):return list(self.f.store.db.iterdump())
 def test_readonly_live_catalog_and_old_protocol_preserve_exact_hash_without_body(self):
  self.f.store.set_grants(self.f.owner,self.f.agent.principal_id,self.f.scope,['read']);before=self.snapshot()
  value=self.rpc();self.assertEqual(value['span_origin'],'agent_append');self.assertEqual(value['quote_sha256'],hashlib.sha256(b'\ntail').hexdigest())
  self.assertNotIn('quote',value);self.assertNotIn('content',value);self.assertFalse(value['verification_performed']);self.assertFalse(value['promotion_performed'])
  self.assertEqual(self.h.rpc('cache_evidence_span_get',self.args(),version='2025-03-26'),value);self.assertEqual(self.snapshot(),before)
  credential=self.f.service.authenticate('Bearer '+self.f.token)
  rows={r['name']:r for r in self.f.service.native_descriptors(credential,scope_id=self.f.scope)}
  self.assertIn('cache_evidence_span_get',rows);self.assertNotIn('memory_cache_append',rows)
  descriptor=rows['cache_evidence_span_get'];self.assertEqual(descriptor['inputSchema']['properties']['start'],{'type':'integer','minimum':0,'description':'Unicode code-point offset in the exact source revision; end is exclusive.'})
  self.assertTrue(metadata('cache_evidence_span_get')['annotations']['readOnlyHint'])
 def test_invalid_input_and_other_scope_never_leak_quote_or_partial_results(self):
  other=self.f.store.create_scope(self.f.owner,'Other span inspection scope')
  key=self.f.service.caches.create(self.f.owner,other,name='memory/OTHER.md',content='Other private source',auto_compress=False,operation_id='span-mcp-other')['cache_id']
  source=self.f.service.caches.get(self.f.owner,other,key)['source_id'];before=self.snapshot()
  for args in (dict(start=True),dict(end=10),dict(start=9),dict(source_id=source,source_revision=1)):
   result=self.raw(**args);self.assertTrue(result['isError']);self.assertNotIn('structuredContent',result)
  self.assertEqual(self.snapshot(),before)
 def test_closed_contract_rejects_unsafe_or_inconsistent_inspection(self):
  value=self.rpc()
  for changes in (dict(read_only=False),dict(verification_performed=True),dict(promotion_performed=True),dict(characters=99),dict(span_model_derived=True),dict(append_boundary_verified=False),dict(source_lineage_valid=False),dict(quote='unexpected body')):
   with self.assertRaises(PlatformError):validate('cache_evidence_span_get',dict(value,**changes),arguments=self.args())
  with self.assertRaises(PlatformError):validate('cache_evidence_span_get',value,arguments=self.args(source_revision=1))
 def test_bad_native_read_result_is_rejected_without_any_database_change(self):
  original,description=self.f.service.tools['cache_evidence_span_get'];before=self.snapshot()
  self.f.service.tools['cache_evidence_span_get']=(lambda *a,**kw:dict(original(*a,**kw),source_id='wrong-source'),description)
  try:
   result=self.raw();self.assertTrue(result['isError']);self.assertEqual(result['content'][0]['text'],'OUTPUT_CONTRACT_INVALID');self.assertNotIn('structuredContent',result)
   self.assertEqual(self.snapshot(),before)
  finally:self.f.service.tools['cache_evidence_span_get']=(original,description)
