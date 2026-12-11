"""Durable append offsets are bound to original bytes and remain non-evidence."""
import hashlib,json,sqlite3,unittest
from unittest.mock import patch
import test_memory_cache as fixtures
from seraph_platform import PlatformStore,PlatformError
from seraph_platform.cache_append_spans import CacheAppendSpans,SYSTEM
from seraph_platform.trust import EvidenceTrust


class CacheAppendSpanTests(unittest.TestCase):
 def setUp(self):
  self.f=fixtures.CacheTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
  self.key=self.f.create(content='旧文🙂\r\n',auto_compress=False)['cache_id'];self.api=CacheAppendSpans(self.f.store)
  self.source=self.f.cache.get(self.f.agent,self.f.scope,self.key)['source_id']
 def append(self,**kw):
  args=dict(fragment='  新文🙂\n',expected_revision=1,reason='Synthetic span',operation_id='span-append');args.update(kw)
  return self.f.cache.append(self.f.agent,self.f.scope,self.key,**args)
 def get(self,revision=2):return self.api.get(self.f.agent,self.f.scope,source_id=self.source,source_revision=revision)
 def metadata(self):return self.f.store.db.execute('SELECT * FROM sources WHERE scope_id=? AND system=?',(self.f.scope,SYSTEM)).fetchone()
 def test_unicode_span_reopens_with_exact_original_quote_and_historical_retry(self):
  receipt=self.append();span=self.get();self.assertEqual((span['start'],span['end']),(5,11))
  self.assertEqual(span['quote'],'  新文🙂\n');self.assertEqual(span['fragment_sha256'],hashlib.sha256(span['quote'].encode()).hexdigest())
  self.assertFalse(span['independent_evidence']);self.assertTrue(span['read_only'])
  self.append(fragment='tail',expected_revision=2,operation_id='span-next')
  before=list(self.f.store.db.iterdump());self.assertEqual(self.append(),receipt);self.assertEqual(list(self.f.store.db.iterdump()),before)
  other=PlatformStore(self.f.store.path,clock=self.f.store.clock)
  try:self.assertEqual(CacheAppendSpans(other).get(self.f.agent,self.f.scope,source_id=self.source,source_revision=2),span)
  finally:other.close()
  self.assertEqual(self.get()['quote'],span['quote'])
 def test_missing_legacy_span_is_readonly_and_body_is_not_duplicated_in_metadata(self):
  before=list(self.f.store.db.iterdump());self.assertIsNone(self.get(1));self.assertEqual(list(self.f.store.db.iterdump()),before)
  self.append();row=self.metadata();body=self.f.store.get_source(self.f.agent,self.f.scope,row['id'],1)['content']
  document=json.loads(body);self.assertNotIn('quote',document);self.assertNotIn('旧文',body);self.assertNotIn('新文',body)
  self.assertTrue(EvidenceTrust(self.f.store).source_get(self.f.agent,self.f.scope,row['id'])['lineage']['invalid_ancestor'])
 def test_metadata_commit_failure_rolls_back_entire_cache_write(self):
  self.f.store.db.execute("CREATE TRIGGER reject_append_span BEFORE INSERT ON sources WHEN NEW.system='platform.cache-append-spans/1' BEGIN SELECT RAISE(ABORT,'synthetic failure'); END")
  before=list(self.f.store.db.iterdump())
  with self.assertRaises(sqlite3.IntegrityError):self.append()
  self.assertEqual(list(self.f.store.db.iterdump()),before);self.assertEqual(self.f.cache.get(self.f.agent,self.f.scope,self.key)['revision'],1)
 def test_corrupt_boundaries_fail_closed_even_when_json_types_are_valid(self):
  self.append();row=self.metadata();original=self.f.store.get_source(self.f.agent,self.f.scope,row['id'],1)['content']
  read=self.f.store.get_source;before=list(self.f.store.db.iterdump())
  for updates in ({'start':0},{'end':8},{'fragment_sha256':'0'*64},{'source_revision':True},{'cache_id':'another-cache'}):
   document=dict(json.loads(original),**updates)
   def corrupt(session,scope,source_id,*args,**kwargs):
    value=read(session,scope,source_id,*args,**kwargs)
    return dict(value,content=json.dumps(document)) if source_id==row['id'] else value
   with patch.object(self.f.store,'get_source',side_effect=corrupt):
    with self.assertRaises(PlatformError) as caught:self.get()
   self.assertEqual(caught.exception.code,'IMPORT_INTEGRITY')
  self.assertEqual(list(self.f.store.db.iterdump()),before);self.assertEqual(self.get()['start'],5)
 def test_metadata_revisions_cannot_silently_rewrite_existing_spans(self):
  self.append();row=self.metadata()
  self.f.store.record_source(self.f.admin,self.f.scope,system=SYSTEM,external_id=row['external_id'],content='{}',expected_revision=1,operation_id='span-corrupt-revision')
  with self.assertRaises(PlatformError) as caught:self.get()
  self.assertEqual(caught.exception.code,'IMPORT_INTEGRITY')
 def test_scope_permission_and_no_standalone_recording(self):
  self.append();other=self.f.store.create_scope(self.f.admin,'Other span scope')
  with self.assertRaises(PlatformError):self.api.get(self.f.agent,other,source_id=self.source,source_revision=2)
  self.f.store.set_grants(self.f.admin,self.f.agent.principal_id,self.f.scope,['write'])
  with self.assertRaises(PlatformError):self.get()
  with self.assertRaises(PlatformError):self.api._record(self.f.admin,self.f.scope,cache_id=self.key,source_id=self.source,source_revision=2,parent_source_revision=1,fragment='x',operation_id='span-outside')
 def test_generic_source_cannot_forge_spans_and_sql_immutability_remains_active(self):
  from seraph_platform.service import ToolService
  service=ToolService(self.f.store,[]);before=list(self.f.store.db.iterdump())
  with self.assertRaises(PlatformError) as caught:
   service._record_source(self.f.agent,self.f.scope,system=SYSTEM,external_id='forged-span',content='{}',operation_id='span-generic-forgery')
  self.assertEqual(caught.exception.code,'CACHE_MANAGED');self.assertEqual(list(self.f.store.db.iterdump()),before)
  self.append();row=self.metadata();before=list(self.f.store.db.iterdump())
  with self.assertRaises(sqlite3.IntegrityError),self.f.store.transaction():
   self.f.store.db.execute("UPDATE source_revisions SET content='{}' WHERE source_id=? AND revision=1",(row['id'],))
  self.assertEqual(list(self.f.store.db.iterdump()),before)
 def test_technical_span_metadata_does_not_advance_knowledge_sync_watermark(self):
  from seraph_platform.trilium_mapping import TriliumMapping
  entity=self.f.store.create_entity(self.f.admin,self.f.scope,namespace='span-test',external_key='host',type_key='host',name='Synthetic span host',operation_id='span-entity')['entity_id']
  mapping=TriliumMapping(self.f.store);before=mapping.snapshot(self.f.admin,self.f.scope,entity_id=entity)
  self.f.store.record_source(self.f.admin,self.f.scope,system=SYSTEM,external_id='synthetic-unbound-span-metadata',content='{}',operation_id='span-technical-event')
  self.assertEqual(mapping.snapshot(self.f.admin,self.f.scope,entity_id=entity),before)
