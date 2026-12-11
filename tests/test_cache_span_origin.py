"""Span provenance follows exact append versions without trusting model summaries."""
import unittest
import test_memory_cache as fixtures
from seraph_platform import PlatformError
from seraph_platform.cache_append_spans import CacheAppendSpans


class CacheSpanOriginTests(unittest.TestCase):
 def setUp(self):
  self.f=fixtures.CacheTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
  self.key=self.f.create()['cache_id'];self.assertEqual(self.f.compress()['state'],'succeeded')
  self.source=self.f.cache.get(self.f.agent,self.f.scope,self.key)['source_id'];self.api=CacheAppendSpans(self.f.store)
 def append(self,**kw):
  args=dict(fragment='\nNew fact.',expected_revision=2,reason='Synthetic span classification',operation_id='span-origin-append');args.update(kw)
  return self.f.cache.append(self.f.agent,self.f.scope,self.key,**args)
 def check(self,start,end,version=3,source=None):return self.api.classify(self.f.agent,self.f.scope,source_id=source or self.source,source_revision=version,start=start,end=end)
 def test_suffix_prefix_and_crossing_intervals_are_distinguished_without_writes(self):
  self.append();before=list(self.f.store.db.iterdump());calls=self.f.transport.calls
  suffix=self.check(14,24);self.assertEqual(suffix['span_origin'],'agent_append');self.assertFalse(suffix['span_model_derived']);self.assertTrue(suffix['source_model_derived'])
  prefix=self.check(0,4);self.assertEqual(prefix['span_origin'],'model_derived');self.assertEqual(prefix['origin_source_revision'],2)
  mixed=self.check(10,19);self.assertEqual(mixed['span_origin'],'mixed');self.assertIsNone(mixed['span_model_derived'])
  self.assertEqual(list(self.f.store.db.iterdump()),before);self.assertEqual(self.f.transport.calls,calls)
 def test_later_append_can_resolve_an_earlier_original_suffix(self):
  self.append();self.append(fragment='\nLater.',expected_revision=3,operation_id='span-origin-next')
  earlier=self.check(14,24,version=4);self.assertEqual(earlier['span_origin'],'agent_append');self.assertEqual(earlier['origin_source_revision'],3)
  latest=self.check(24,31,version=4);self.assertEqual(latest['span_origin'],'agent_append');self.assertEqual(latest['origin_source_revision'],4)
  self.assertEqual(self.check(0,4,version=4)['span_origin'],'model_derived')
 def test_archive_offsets_resolve_to_exact_cache_source_and_old_data_stays_derived(self):
  self.append();archive=self.f.store.db.execute('SELECT archived_source_id FROM l1_archives WHERE source_id=? AND source_revision=3',(self.source,)).fetchone()[0]
  value=self.check(14,24,version=1,source=archive);self.assertEqual(value['span_origin'],'agent_append');self.assertEqual(value['origin_source_id'],self.source);self.assertEqual(value['origin_source_revision'],3)
  old=self.check(0,4,version=2);self.assertEqual(old['span_origin'],'model_derived');self.assertFalse(old['append_boundary_verified'])
 def test_raw_cache_text_is_not_called_verified_and_invalid_intervals_fail(self):
  raw=self.check(0,4,version=1);self.assertEqual(raw['span_origin'],'source_text');self.assertFalse(raw['verification_performed']);self.assertFalse(raw['promotion_performed'])
  for start,end in ((True,4),(0,False),(-1,4),(4,4),(5,4),(0,9999)):
   with self.assertRaises(PlatformError):self.check(start,end,version=1)
 def test_disputed_lineage_is_unresolved_even_for_a_recorded_new_suffix(self):
  from seraph_platform.trust import EvidenceTrust
  from seraph_platform.tool_outputs import validate
  self.append();EvidenceTrust(self.f.store).source_attest(self.f.admin,self.f.scope,self.source,source_revision=3,
   expected_attestation_revision=0,status='disputed',origin_family='synthetic-span',origin_ref='cache',reason='Synthetic disputed input',operation_id='span-origin-disputed')
  before=list(self.f.store.db.iterdump());value=self.check(14,24)
  self.assertEqual(value['span_origin'],'unresolved');self.assertIsNone(value['span_model_derived']);self.assertFalse(value['source_lineage_valid'])
  validate('cache_evidence_span_get',value,arguments=dict(source_id=self.source,source_revision=3,start=14,end=24))
  self.assertEqual(list(self.f.store.db.iterdump()),before)
 def test_changed_metadata_cannot_fall_back_to_an_original_suffix_claim(self):
  from seraph_platform.cache_append_spans import SYSTEM
  self.append();row=self.f.store.db.execute('SELECT external_id FROM sources WHERE scope_id=? AND system=?',(self.f.scope,SYSTEM)).fetchone()
  self.f.store.record_source(self.f.admin,self.f.scope,system=SYSTEM,external_id=row['external_id'],content='{}',expected_revision=1,operation_id='span-origin-corrupt-metadata')
  with self.assertRaises(PlatformError) as caught:self.check(14,24)
  self.assertEqual(caught.exception.code,'IMPORT_INTEGRITY')
 def test_noncache_source_is_not_silently_treated_as_cache_evidence(self):
  source=self.f.store.record_source(self.f.agent,self.f.scope,system='synthetic-other-source',external_id='span-domain',content='Other input',operation_id='span-domain-source')['source_id']
  with self.assertRaises(PlatformError) as caught:self.check(0,4,version=1,source=source)
  self.assertEqual(caught.exception.code,'INPUT_INVALID')
