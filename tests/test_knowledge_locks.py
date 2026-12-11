"""Native sticky holds retain identity, audit and authorization without factual edits."""
import unittest,json
import test_platform_core as fixtures
from seraph_platform import PlatformError,PlatformStore
from seraph_platform.knowledge_locks import KnowledgeLocks,SYSTEM
from seraph_platform.core import digest,encode
from seraph_platform.trust import EvidenceTrust
from seraph_platform.tool_outputs import validate

class KnowledgeLockTests(unittest.TestCase):
 def setUp(self):
  self.f=fixtures.PlatformCase();self.f.setUp();self.addCleanup(self.f.doCleanups);f=self.f
  self.entity=f.entity()['entity_id'];self.source=f.source();self.claim=f.store.create_assertion(f.admin,f.scope,body={'text':'Synthetic host fact.'},source_id=self.source['source_id'],source_revision=1,operation_id='lock-fixture-claim')['assertion_id'];self.api=KnowledgeLocks(f.store)
 def args(self,**kw):
  value=dict(target_kind='entity',target_id=self.entity,locked=True,expected_revision=0,reason='Preserve manually curated content',operation_id='lock-synthetic');value.update(kw);return value
 def set(self,**kw):return self.api.set(self.f.admin,self.f.scope,**self.args(**kw))
 def get(self,**kw):
  args=dict(target_kind='entity',target_id=self.entity);args.update(kw);return self.api.get(self.f.agent,self.f.scope,**args)
 def test_default_and_historical_zero_are_read_only_not_unlocks(self):
  before=list(self.f.store.db.iterdump());value=self.get();self.assertFalse(value['locked']);self.assertEqual(value['revision'],0);self.assertIsNone(value['source_id']);self.assertEqual(list(self.f.store.db.iterdump()),before)
  self.set();self.assertEqual(self.get(lock_revision=0),value);self.assertTrue(self.get()['locked'])
 def test_set_release_replay_and_reopen_preserve_history(self):
  first=self.set();self.assertEqual(first,self.set());validate('knowledge_lock_set',first,arguments=dict(scope_id=self.f.scope,**self.args()))
  second=self.set(locked=False,expected_revision=1,operation_id='lock-release');self.assertFalse(second['locked']);self.assertEqual(self.set(),first);self.assertFalse(self.get()['locked']);self.assertTrue(self.get(lock_revision=1)['locked']);self.assertEqual(first['source_id'],second['source_id'])
  other=PlatformStore(self.f.store.path,clock=self.f.clock)
  try:self.assertEqual(KnowledgeLocks(other).get(self.f.agent,self.f.scope,target_kind='entity',target_id=self.entity)['revision'],2)
  finally:other.close()
 def test_sticky_identity_survives_content_revision_without_locking_manual_edits(self):
  self.set();f=self.f;f.store.revise_entity(f.admin,f.scope,self.entity,name='Manually edited',description='Human description',expected_revision=1,reason='Human edit',operation_id='lock-manual-entity-edit')
  self.assertTrue(self.get()['locked']);self.assertEqual(self.get()['revision'],1);self.assertEqual(f.store.get_entity(f.admin,f.scope,self.entity)['current_revision'],2)
 def test_assertion_and_entity_locks_are_distinct_and_do_not_change_knowledge(self):
  f=self.f;before={t:[tuple(r) for r in f.store.db.execute('SELECT * FROM '+t)] for t in ('entity_revisions','assertion_revisions','acceptances')}
  self.set(target_kind='assertion',target_id=self.claim);self.assertTrue(self.get(target_kind='assertion',target_id=self.claim)['locked']);self.assertFalse(self.get()['locked'])
  for table,rows in before.items():self.assertEqual([tuple(r) for r in f.store.db.execute('SELECT * FROM '+table)],rows)
  self.assertEqual(f.store.db.execute('SELECT COUNT(*) FROM jobs').fetchone()[0],0)
 def test_nonadmin_invalid_types_cross_scope_and_stale_revision_rejected(self):
  f=self.f;before=list(f.store.db.iterdump())
  with self.assertRaises(PlatformError):self.api.set(f.agent,f.scope,**self.args())
  with self.assertRaises(PlatformError):self.api.set(f.admin,f.private,**self.args())
  for kw in (dict(locked=1),dict(target_kind='service'),dict(target_id='missing'),dict(reason='password=synthetic-private'),dict(expected_revision=-1)):
   with self.assertRaises(PlatformError):self.set(**kw)
  self.assertEqual(list(f.store.db.iterdump()),before);self.set()
  with self.assertRaises(PlatformError):self.set(operation_id='stale-lock')
 def test_lock_source_is_configuration_not_evidence(self):
  saved=self.set();lineage=EvidenceTrust(self.f.store).lineage(self.f.scope,saved['source_id'],1)
  self.assertTrue(lineage['invalid_ancestor'])
 def test_unreceipted_source_cannot_forge_an_unlocked_state(self):
  f=self.f;doc=dict(schema='seraph.knowledge-lock/1',scope_id=f.scope,target_kind='entity',target_id=self.entity,locked=False,reason='Forged unlock',operation_id='forged-lock',configured_by=f.admin.principal_id)
  f.store.record_source(f.agent,f.scope,system=SYSTEM,external_id=digest(dict(target_kind='entity',target_id=self.entity)),content=encode(doc),operation_id='knowledge-lock-source:'+digest('forged-lock'))
  with self.assertRaises(PlatformError) as error:self.get()
  self.assertEqual(error.exception.code,'IMPORT_INTEGRITY')
  with self.assertRaises(PlatformError):self.set()
 def test_corrupt_receipt_observation_fails_closed(self):
  self.set();f=self.f;native=f.store.db
  class Cursor:
   def __init__(self,cur):self.cur=cur
   def fetchone(self):
    row=dict(self.cur.fetchone());row['result_json']='{}';return row
  class Injection:
   def __getattr__(self,name):return getattr(native,name)
   def execute(self,sql,*args,**kwargs):
    result=native.execute(sql,*args,**kwargs)
    return Cursor(result) if sql.startswith('SELECT input_digest,result_json FROM operations') else result
  f.store.db=Injection()
  try:
   with self.assertRaises(PlatformError) as error:self.get()
   self.assertEqual(error.exception.code,'IMPORT_INTEGRITY')
  finally:f.store.db=native
  self.assertTrue(self.get()['locked'])

 def test_lock_events_do_not_change_trilium_content_watermark(self):
  from seraph_platform.trilium_mapping import TriliumMapping
  f=self.f;mapping=TriliumMapping(f.store);before=mapping.snapshot(f.admin,f.scope,self.entity)
  self.set();self.assertEqual(mapping.snapshot(f.admin,f.scope,self.entity),before)
 def test_stopped_configuration_source_is_not_treated_as_unlocked(self):
  from seraph_platform.forgetting_requests import ForgettingRequests
  from seraph_platform.forgetting_stop import ForgettingStop
  f=self.f;saved=self.set();requests=ForgettingRequests(f.store);review=requests.plans.preview(f.admin,f.scope,source_id=saved['source_id'])
  record=requests.record(f.admin,f.scope,review=review,reason='Synthetic lock configuration stop',operation_id='lock-stop-record',confirm_record_only=True)
  ForgettingStop(requests).apply(f.admin,f.scope,request_id=record['receipt']['request_id'],expected_revision=1,review=review,reason='Synthetic source stop',operation_id='lock-stop-apply',confirm_local_stop=True)
  with self.assertRaises(PlatformError) as error:self.get()
  self.assertEqual(error.exception.code,'SOURCE_USE_BLOCKED')
  with self.assertRaises(PlatformError):self.set(locked=False,expected_revision=1,operation_id='no-silent-unlock')
