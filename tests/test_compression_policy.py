"""Versioned compression settings are scoped metadata, not executed model work."""
import sqlite3,unittest
from unittest.mock import patch
import test_memory_cache as fixtures
from seraph_platform import PlatformError,PlatformStore
from seraph_platform.compression_policy import CompressionPolicy,DEFAULTS,SYSTEM
from seraph_platform.trust import EvidenceTrust
from seraph_platform.trilium_mapping import TriliumMapping
from seraph_platform.service import ToolService


class CompressionPolicyTests(unittest.TestCase):
 def setUp(self):
  self.f=fixtures.CacheTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
  self.key=self.f.create(auto_compress=False)['cache_id'];self.policy=CompressionPolicy(self.f.store)
 def get(self,**kw):return self.policy.get(self.f.agent,self.f.scope,cache_id=self.key,**kw)
 def save(self,**kw):
  args=dict(cache_id=self.key,values=dict(DEFAULTS),expected_revision=0,reason='Synthetic compression budget',operation_id='compression-policy-save');args.update(kw)
  return self.policy.configure(self.f.agent,self.f.scope,**args)
 def snapshot(self):return list(self.f.store.db.iterdump())
 def test_unconfigured_defaults_are_readonly_and_do_not_load_cache_body(self):
  before=self.snapshot()
  with patch('seraph_platform.cache.MemoryCache.get',side_effect=AssertionError('Metadata read cannot load a cache')):value=self.get()
  self.assertEqual(value['revision'],0);self.assertEqual(value['values'],dict(target_ratio=.4,cooldown_seconds=300,min_growth_chars=0));self.assertIsNone(value['reason']);self.assertTrue(value['read_only']);self.assertEqual(self.snapshot(),before)
  with self.assertRaises(PlatformError):self.get(policy_revision=1)
 def test_policy_history_reopen_and_old_receipt_do_not_change_current_policy_or_l1(self):
  first=self.save();self.assertEqual(first['revision'],1);self.assertNotIn('read_only',first);self.assertTrue(first['policy_recorded']);self.assertFalse(first['cache_content_changed']);self.assertFalse(first['model_called'])
  newer=dict(target_ratio=.3,cooldown_seconds=600,min_growth_chars=200)
  self.save(values=newer,expected_revision=1,operation_id='compression-policy-new')
  self.assertEqual(self.get(policy_revision=1)['values'],first['values']);self.assertEqual(self.get(policy_revision=1)['revision'],first['revision'])
  before=self.snapshot();self.assertEqual(self.save(),first);self.assertEqual(self.snapshot(),before)
  other=PlatformStore(self.f.store.path)
  try:self.assertEqual(CompressionPolicy(other).get(self.f.agent,self.f.scope,cache_id=self.key)['values'],newer)
  finally:other.close()
  self.assertEqual(self.f.cache.get(self.f.agent,self.f.scope,self.key)['revision'],1)
  self.assertEqual(self.f.store.db.execute('SELECT count(*) FROM jobs').fetchone()[0],0);self.assertEqual(self.f.transport.calls,0)
 def test_same_document_reuses_revision_and_stable_metadata_identity(self):
  first=self.save();same=self.save(cache_id=' '+self.key+' ',expected_revision=1,operation_id='compression-policy-same')
  self.assertEqual(same,first);self.assertEqual(self.f.store.db.execute('SELECT count(*) FROM sources WHERE system=?',(SYSTEM,)).fetchone()[0],1)
 def test_invalid_values_conflict_and_credential_reason_never_write(self):
  for values in (dict(DEFAULTS,target_ratio=True),dict(DEFAULTS,target_ratio=float('nan')),dict(DEFAULTS,target_ratio=10**500),dict(DEFAULTS,cooldown_seconds=True),dict(DEFAULTS,min_growth_chars=-1),dict(DEFAULTS,extra=True)):
   before=self.snapshot()
   with self.assertRaises(PlatformError):self.save(values=values)
   self.assertEqual(self.snapshot(),before)
  before=self.snapshot()
  with self.assertRaises(PlatformError):self.save(reason='password=synthetic-not-a-real-secret')
  self.assertEqual(self.snapshot(),before)
  self.save();before=self.snapshot()
  with self.assertRaises(PlatformError) as error:self.save(operation_id='compression-policy-conflict')
  self.assertEqual(error.exception.code,'REVISION_CONFLICT');self.assertEqual(self.snapshot(),before)
 def test_read_only_grant_can_read_but_cannot_change_policy(self):
  self.f.store.set_grants(self.f.admin,self.f.agent.principal_id,self.f.scope,['read']);self.assertEqual(self.get()['revision'],0);before=self.snapshot()
  with self.assertRaises(PlatformError) as error:self.save()
  self.assertEqual(error.exception.code,'NOT_FOUND');self.assertEqual(self.snapshot(),before)
  private=self.f.store.create_scope(self.f.admin,'Private compression policy')
  with self.assertRaises(PlatformError):self.policy.get(self.f.agent,private,cache_id=self.key)
 def test_metadata_is_not_evidence_or_trilium_watermark_change(self):
  entity=self.f.store.create_entity(self.f.admin,self.f.scope,namespace='compression-policy',external_key='host',type_key='host',name='Synthetic policy host',operation_id='compression-policy-host')['entity_id']
  mapping=TriliumMapping(self.f.store);before=mapping.snapshot(self.f.admin,self.f.scope,entity_id=entity)
  self.save();after=mapping.snapshot(self.f.admin,self.f.scope,entity_id=entity);self.assertEqual(after,before)
  row=self.f.store.db.execute('SELECT id,current_revision FROM sources WHERE scope_id=? AND system=?',(self.f.scope,SYSTEM)).fetchone()
  self.assertTrue(EvidenceTrust(self.f.store).lineage(self.f.scope,row['id'],row['current_revision'])['invalid_ancestor'])
 def test_generic_source_tool_cannot_create_or_overwrite_policy_metadata(self):
  service=ToolService(self.f.store,[]);before=self.snapshot()
  with self.assertRaises(PlatformError) as error:service._record_source(self.f.agent,self.f.scope,system=SYSTEM,external_id=self.key,content='{}',operation_id='generic-compression-policy')
  self.assertEqual(error.exception.code,'CACHE_MANAGED');self.assertEqual(self.snapshot(),before)
 def test_policy_event_failure_rolls_back_source_revision_and_operations(self):
  self.f.store.db.execute("CREATE TRIGGER fail_compression_policy BEFORE INSERT ON outbox WHEN NEW.event_type='source.recorded' AND EXISTS(SELECT 1 FROM sources WHERE id=NEW.aggregate_id AND system='platform.cache-compression-policy/1') BEGIN SELECT RAISE(ABORT,'synthetic failure'); END")
  before=self.snapshot()
  with self.assertRaises(sqlite3.IntegrityError):self.save()
  self.assertEqual(self.snapshot(),before)
 def test_corrupt_stored_policy_fails_closed_instead_of_falling_back_to_defaults(self):
  self.save();self.f.store.record_source(self.f.admin,self.f.scope,system=SYSTEM,external_id=self.key,content='{"schema":"seraph.cache-compression-policy/1","values":{}}',expected_revision=1,operation_id='compression-policy-corrupt')
  with self.assertRaises(PlatformError) as error:self.get()
  self.assertEqual(error.exception.code,'IMPORT_INTEGRITY')
 def test_two_connections_compete_for_one_initial_policy_revision(self):
  from concurrent.futures import ThreadPoolExecutor
  other=PlatformStore(self.f.store.path,clock=self.f.store.clock)
  try:
   def submit(args):
    store,operation=args
    try:return CompressionPolicy(store).configure(self.f.agent,self.f.scope,cache_id=self.key,values=dict(DEFAULTS),expected_revision=0,reason='Synthetic race',operation_id=operation)['revision']
    except PlatformError as error:return error.code
   with ThreadPoolExecutor(max_workers=2) as pool:results=list(pool.map(submit,[(self.f.store,'compression-policy-race-a'),(other,'compression-policy-race-b')]))
   self.assertCountEqual(results,[1,'REVISION_CONFLICT'])
  finally:other.close()
  self.assertEqual(self.f.store.db.execute('SELECT count(*) FROM source_revisions r JOIN sources s ON s.id=r.source_id WHERE s.system=?',(SYSTEM,)).fetchone()[0],1)
