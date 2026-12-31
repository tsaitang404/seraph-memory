"""Core68 real native-view reads, synthetic withdrawal inputs only."""
from test_schema_fixture import assert_current_schema
import sqlite3,unittest
from contextlib import closing,nullcontext
from pathlib import Path
from unittest.mock import patch
from seraph_platform import PlatformStore,PlatformError
from seraph_platform.evidence_inheritance import EvidenceInheritance
from seraph_platform.read_evidence_index import ReadEvidenceIndex
from test_schema_fixture import without_evidence_runtime_schema,pre_v101_extraction_fixture
import test_extraction as fixtures

class EvidenceRuntimeTests(unittest.TestCase):
 def setUp(self):
  f=self.f=fixtures.ExtractionTests();f.setUp();self.addCleanup(f.doCleanups)
  for n in range(2):f.store.create_entity(f.admin,f.scope,namespace='runtime',external_key=str(n),type_key='host',name=('Service','Host')[n],operation_id='runtime-entity-'+str(n))
  historical=self._testMethodName in ('test_partial_runtime_migration_rolls_back_view_triggers_and_version','test_upgrade_from_schema67_invalidates_prepared_evidence_and_preserves_inode')
  with pre_v101_extraction_fixture() if historical else nullcontext():
   f.transport.mode='structured';f.extraction.enqueue(f.agent,f.scope,source_id=f.source['source_id'],source_revision=1,model_revision=1,entity_ids=[r[0] for r in f.store.db.execute('SELECT id FROM entities WHERE scope_id=? ORDER BY id',(f.scope,))]);done=f.process();self.assertEqual(done['state'],'succeeded')
  self.key=done['result']['ingested'][0]['assertion_id'];self.root=f.store.db.execute('SELECT id FROM evidence_contributions WHERE assertion_id=?',(self.key,)).fetchone()[0]
  self.body=f.store.get_assertion(f.admin,f.scope,self.key)['body']
  self.endpoint=f.store.create_entity(f.admin,f.scope,namespace='runtime',external_key='new',type_key='host',name='Synthetic new spelling',operation_id='runtime-new-endpoint')['entity_id']
  self.api=EvidenceInheritance(f.store)
 def inherit(self):
  f=self.f;plan=self.api.plan(f.admin,f.scope,assertion_id=self.key,from_revision=1)
  with f.store.transaction(),self.api.capture(f.admin,f.scope,operation_id='runtime-inheritance',reason='Synthetic identity spelling') as frame:
   f.store.revise_assertion(f.admin,f.scope,self.key,body={**self.body,'subject_id':self.endpoint},source_id=f.source['source_id'],source_revision=1,expected_revision=1,reason='Synthetic identity spelling',operation_id='runtime-child')
   child=f.store.db.execute("SELECT id FROM evidence_contributions WHERE operation_id='runtime-child'").fetchone()[0]
   frame.register(plan,contribution_id=child)
  return child
 def withdraw_input(self):
  # Deliberately exercise the storage input boundary, not the still-blocked
  # public cross-version withdrawal workflow. The root has a real auto binding.
  f=self.f
  def effect():
   p=f.store._principal(f.admin)
   f.store.db.execute('INSERT INTO evidence_contribution_withdrawals VALUES (?,?,?,?,?,?,?,?)',(self.root,p['workspace_id'],f.scope,f.admin.principal_id,'runtime-withdraw-input','a'*64,'Synthetic storage input',f.store.clock()))
   return {'synthetic':True}
  with f.store.transaction():f.store._command(f.admin,f.scope,'accept','runtime-withdraw-input','synthetic.evidence_input',{},effect)
 def evidence(self,store=None):
  f=self.f;return (store or f.store).get_assertion(f.admin,f.scope,self.key)['evidence']
 def test_native_view_l2_and_l3_stop_recall_when_last_original_support_is_lost(self):
  f=self.f;self.inherit();self.assertEqual(len(self.evidence()),1)
  f.store.accept(f.admin,f.scope,self.key,assertion_revision=2,expected_assertion_revision=2,expected_acceptance_revision=0,reason='Synthetic acceptance',operation_id='runtime-accept')
  for layer in ('L2','L3'):self.assertEqual(f.retrieval.search(f.agent,f.scope,query='Service',layer=layer)['total'],1)
  self.withdraw_input();self.assertEqual(self.evidence(),[])
  for layer in ('L2','L3'):self.assertEqual(f.retrieval.search(f.agent,f.scope,query='Service',layer=layer)['total'],0)
  self.assertEqual(f.store.db.execute('SELECT count(*) FROM assertion_evidence WHERE assertion_id=?',(self.key,)).fetchone()[0],2)
 def test_independent_reassertion_keeps_new_version_eligible(self):
  f=self.f;self.inherit();f.store.create_assertion(f.admin,f.scope,body={**self.body,'subject_id':self.endpoint},source_id=f.source['source_id'],source_revision=1,operation_id='runtime-independent')
  self.withdraw_input();self.assertEqual(len(self.evidence()),1)
  self.assertEqual(f.retrieval.search(f.agent,f.scope,query='Service')['total'],1)
 def test_pooled_read_connection_keeps_wal_snapshot_then_observes_withdrawal(self):
  f=self.f;self.inherit();reader=f.store.open_reader();self.addCleanup(reader.close)
  with reader.transaction(read_only=True):
   self.assertEqual(len(self.evidence(reader)),1);self.withdraw_input();self.assertEqual(len(self.evidence(reader)),1)
  self.assertEqual(self.evidence(reader),[]);self.assertEqual(self.evidence(),[])
 def test_native_cache_invalidates_on_withdrawal_and_rebuild_matches_view(self):
  f=self.f;self.inherit();index=ReadEvidenceIndex(f.store);index.rebuild();self.assertTrue(index.audit()['certified'])
  self.withdraw_input();self.assertFalse(index.audit()['certified']);index.rebuild();self.assertTrue(index.audit()['certified'])
  row=f.store.db.execute('SELECT edge_count FROM read_evidence_payloads WHERE assertion_id=? AND assertion_revision=2',(self.key,)).fetchone();self.assertEqual(row[0],0)
 def test_unproven_header_is_ineligible_and_late_native_registration_invalidates_cache(self):
  f=self.f;plan=self.api.plan(f.admin,f.scope,assertion_id=self.key,from_revision=1);index=ReadEvidenceIndex(f.store)
  with f.store.transaction(),self.api.capture(f.admin,f.scope,operation_id='runtime-inheritance',reason='Synthetic') as frame:
   f.store.revise_assertion(f.admin,f.scope,self.key,body={**self.body,'subject_id':self.endpoint},source_id=f.source['source_id'],source_revision=1,expected_revision=1,reason='Synthetic',operation_id='runtime-child')
   child=f.store.db.execute("SELECT id FROM evidence_contributions WHERE operation_id='runtime-child'").fetchone()[0]
   frame.register(plan,contribution_id=child);self.assertEqual(self.evidence(),[])
   index.rebuild();self.assertTrue(index.audit()['certified'])
  self.assertEqual(len(self.evidence()),1);self.assertFalse(index.audit()['certified'])
 def test_upgrade_from_schema67_invalidates_prepared_evidence_and_preserves_inode(self):
  f=self.f;path=f.store.path.parent/'runtime67.db'
  with closing(sqlite3.connect(path)) as db:
   f.store.db.backup(db);without_evidence_runtime_schema(db);db.execute("UPDATE platform_meta SET value='67' WHERE key='schema_version'");db.commit()
   generation=db.execute('SELECT generation FROM read_evidence_generation').fetchone()[0]
  inode=path.stat().st_ino
  with closing(PlatformStore(path)) as upgraded:
   assert_current_schema(self,upgraded);self.assertEqual(path.stat().st_ino,inode)
   self.assertEqual(upgraded.get_assertion(f.admin,f.scope,self.key)['body'],self.body)
   # Core68 and Core86 each explicitly invalidate the prepared projection.
   self.assertEqual(upgraded.db.execute('SELECT generation FROM read_evidence_generation').fetchone()[0],generation+2)
   self.assertEqual(upgraded.db.execute('SELECT state FROM read_evidence_meta').fetchone()[0],'building')
   self.assertFalse(upgraded.db.execute('PRAGMA foreign_key_check').fetchall())
 def test_partial_runtime_migration_rolls_back_view_triggers_and_version(self):
  f=self.f;path=f.store.path.parent/'runtime67-failure.db'
  with closing(sqlite3.connect(path)) as db:
   f.store.db.backup(db);without_evidence_runtime_schema(db);db.execute("UPDATE platform_meta SET value='67' WHERE key='schema_version'");db.commit()
   before=tuple(db.execute("SELECT name,sql FROM sqlite_master WHERE type IN ('view','trigger') ORDER BY name"))
  native=Path.read_text
  def broken(path,*args,**kwargs):
   value=native(path,*args,**kwargs);return value+'\nCREATE TABLE incomplete_runtime(' if path.name=='migration_v68.sql' else value
  with patch.object(Path,'read_text',broken),self.assertRaises(PlatformError):PlatformStore(path)
  with closing(sqlite3.connect(path)) as db:
   self.assertEqual(db.execute("SELECT value FROM platform_meta WHERE key='schema_version'").fetchone()[0],'67')
   self.assertEqual(tuple(db.execute("SELECT name,sql FROM sqlite_master WHERE type IN ('view','trigger') ORDER BY name")),before)
 def test_runtime_budget_failure_hides_inherited_support_without_fallback(self):
  self.inherit();self.assertEqual(len(self.evidence()),1)
  with patch('seraph_platform.evidence_inheritance.MAX_ROWS',2):self.assertEqual(self.evidence(),[])
  self.assertEqual(len(self.evidence()),1)
