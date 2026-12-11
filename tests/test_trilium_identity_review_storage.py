"""Core66 durable intent constraints, synthetic records only; no remote executor."""
from test_schema_fixture import assert_current_schema
import sqlite3,unittest
from pathlib import Path
from contextlib import closing
from unittest.mock import patch
from seraph_platform import PlatformStore,PlatformError
from seraph_platform.core import digest,encode
from seraph_platform.trilium_connections import TriliumConnections
from seraph_platform.trilium_identity_review import TriliumIdentityReview
from seraph_platform.trilium_html import compose
from test_schema_fixture import without_identity_review_schema,IDENTITY_REVIEW_TABLES
import test_entity_merge_imports as fixtures

class IdentityReviewStorageTests(unittest.TestCase):
 def setUp(self):
  f=self.f=fixtures.ImportedMergeTests();f.source_note_id=getattr(self,'note_id','host-note');f.setUp();self.addCleanup(f.doCleanups)
  self.store=f.store;self.session=f.f.admin;self.scope=f.f.scope
  self.note_id=getattr(self,'note_id','host-note')
  self.sync,self.document,self.mapping=f.bind_sync_note(0,note_id=self.note_id)
  TriliumConnections(self.store).configure(self.session,self.scope,instance_id='merge-import',endpoint='http://127.0.0.1:1/custom/seraph',credential_ref='secret://synthetic-only',expected_revision=0,enabled=True,mode='read_write',reason='Synthetic storage fixture',operation_id='storage-connection')
  f.plan=f.preview();f.apply()
  plan=TriliumIdentityReview(self.store).preview(self.session,self.scope,mapping_id=self.mapping,expected_revision=1)
  target=self.sync.snapshot(self.session,self.scope,f.ids[1]);manual='<p>Synthetic manual</p>'
  expected=compose(self.document,manual_html=manual);proposed=compose(target['document'],manual_html=manual)
  baseline=self.store.db.execute('SELECT manual_hash FROM trilium_sync_baselines WHERE mapping_id=? AND revision=1',(self.mapping,)).fetchone()
  self.values=dict(id='synthetic-review',scope_id=self.scope,mapping_id=self.mapping,mapping_revision=1,instance_id='merge-import',note_id=self.note_id,original_entity_id=f.ids[0],canonical_entity_id=f.ids[1],binding_event_id=plan['binding_event_id'],component_digest=digest(plan['members']),plan_digest=plan['plan_digest'],platform_version_json=encode(target['version']),configuration_revision=1,expected_blob_id='synthetic-v1',expected_content=expected,target_content=proposed,content_digest=digest([expected,proposed]),document_json=encode(target['document']),manual_hash=baseline[0],decision_source_id=f.proof['source_id'],decision_source_revision=1,reason='Synthetic explicit identity review',principal_id=self.session.principal_id,operation_id='stage-synthetic-review',created_at=self.store.clock())
 def record(self,**changes):
  value={**self.values,**changes};columns=','.join(value);placeholders=','.join(':'+key for key in value)
  self.store.db.execute('INSERT INTO trilium_identity_reviews('+columns+') VALUES ('+placeholders+')',value)
 def attempt(self,key='synthetic-attempt'):
  self.store.db.execute('INSERT INTO trilium_identity_review_attempts VALUES (?,?,?,?,?,?)',(key,self.values['id'],self.scope,self.session.principal_id,'send-attempt',self.store.clock()))
 def cancel(self):
  self.store.db.execute('INSERT INTO trilium_identity_review_cancellations VALUES (?,?,?,?,?,?)',(self.values['id'],self.scope,'Synthetic cancelled before send',self.session.principal_id,'cancel-review',self.store.clock()))
 def observation(self,revision=1):
  self.store.db.execute('INSERT INTO trilium_identity_review_observations VALUES (?,?,?,?,?,?,?,?)',('synthetic-attempt',revision,self.scope,'expected_present','{}',None,self.session.principal_id,self.store.clock()))
 def confirm(self,blob='new-blob'):
  self.store.db.execute('INSERT INTO trilium_identity_review_confirmations VALUES (?,?,?,?,?,?,?,?)',(self.values['id'],self.scope,self.mapping,2,blob,self.session.principal_id,'confirm-review',self.store.clock()))
 def test_intent_and_attempt_survive_reopen_and_do_not_unfreeze_sync(self):
  with self.store.transaction():self.record();self.attempt();self.observation()
  with closing(PlatformStore(self.store.path)) as store:
   assert_current_schema(self,store);self.assertEqual(store.db.execute('SELECT expected_content FROM trilium_identity_reviews').fetchone()[0],self.values['expected_content'])
   self.assertEqual(store.db.execute('SELECT COUNT(*) FROM trilium_identity_review_attempts').fetchone()[0],1)
   reader=store.open_reader()
   try:self.assertEqual(reader.db.execute('SELECT COUNT(*) FROM trilium_identity_review_observations').fetchone()[0],1)
   finally:reader.close()
  self.assertTrue(self.sync.get(self.session,self.scope,mapping_id=self.mapping)['sync_write_blocked'])
  self.assertFalse(self.store.db.execute('PRAGMA foreign_key_check').fetchall())
 def test_phase_guards_prevent_cancel_after_attempt_and_attempt_after_cancel(self):
  self.record();self.attempt()
  with self.assertRaises(sqlite3.IntegrityError):self.cancel()
  with self.assertRaises(sqlite3.IntegrityError):self.attempt('another-attempt')
  self.record(id='cancelled-review',operation_id='stage-cancelled');self.values['id']='cancelled-review';self.cancel()
  with self.assertRaises(sqlite3.IntegrityError):self.attempt('cancelled-attempt')
 def test_confirmation_requires_exact_current_canonical_baseline(self):
  self.record();self.attempt()
  with self.assertRaises(sqlite3.IntegrityError):self.confirm()
  with self.store.transaction():
   self.store.db.execute('UPDATE trilium_sync_maps SET entity_id=?,revision=2 WHERE id=?',(self.f.ids[1],self.mapping))
   self.store.db.execute('INSERT INTO trilium_sync_baselines VALUES (?,?,?,?,?,?,?,?,?)',(self.mapping,2,self.scope,self.values['document_json'],'new-blob',self.values['manual_hash'],self.session.principal_id,'identity-baseline',self.store.clock()))
   with self.assertRaises(sqlite3.IntegrityError):self.confirm('wrong-blob')
   self.confirm()
  with self.assertRaises(sqlite3.IntegrityError):self.cancel()
 def test_identity_revision_scope_and_document_constraints(self):
  for changes in ({'mapping_revision':2},{'note_id':'different-note'},{'canonical_entity_id':self.f.ids[0]}, {'scope_id':self.f.f.private},{'decision_source_revision':2}):
   with self.subTest(changes=changes),self.assertRaises(sqlite3.IntegrityError),self.store.transaction():self.record(**changes)
 def test_history_and_replace_are_immutable_and_observation_sequence_is_strict(self):
  self.record();self.attempt();self.observation()
  for table in ('trilium_identity_reviews','trilium_identity_review_attempts','trilium_identity_review_observations'):
   for statement in ('DELETE FROM '+table,'UPDATE '+table+' SET scope_id=scope_id','INSERT OR REPLACE INTO '+table+' SELECT * FROM '+table):
    with self.subTest(statement=statement),self.assertRaises(sqlite3.IntegrityError),self.store.transaction():self.store.db.execute(statement)
  with self.assertRaises(sqlite3.IntegrityError):self.observation(3)
  self.observation(2)
 def test_interrupted_transaction_leaves_no_intent_or_attempt(self):
  with self.assertRaises(RuntimeError):
   with self.store.transaction():self.record();self.attempt();raise RuntimeError('Synthetic crash before commit')
  self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM trilium_identity_reviews').fetchone()[0],0)
  self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM trilium_identity_review_attempts').fetchone()[0],0)
 def test_nonempty_core65_upgrade_preserves_business_rows_inode_and_receipts(self):
  path=Path(self.f.f.temp.name)/'core65.db';db=sqlite3.connect(path);self.store.db.backup(db);without_identity_review_schema(db);db.execute("UPDATE platform_meta SET value='65' WHERE key='schema_version'");db.commit()
  before={table:[tuple(row) for row in db.execute('SELECT * FROM '+table)] for table in ('entities','entity_revisions','assertions','assertion_revisions','operations','trilium_sync_maps','trilium_sync_baselines')};db.close();inode=path.stat().st_ino
  with closing(PlatformStore(path)) as upgraded:
   assert_current_schema(self,upgraded);self.assertEqual(path.stat().st_ino,inode)
   for table,rows in before.items():self.assertEqual(rows,[tuple(row) for row in upgraded.db.execute('SELECT * FROM '+table)])
   for table in IDENTITY_REVIEW_TABLES:self.assertEqual(upgraded.db.execute('SELECT COUNT(*) FROM '+table).fetchone()[0],0)
 def test_partial_migration_failure_is_atomic(self):
  path=Path(self.f.f.temp.name)/'core65-abort.db';db=sqlite3.connect(path);self.store.db.backup(db);without_identity_review_schema(db);db.execute("UPDATE platform_meta SET value='65' WHERE key='schema_version'");db.commit();db.close()
  native=Path.read_text
  def broken(path,*args,**kwargs):
   value=native(path,*args,**kwargs)
   return value+'\nCREATE TABLE incomplete_identity_review(' if path.name=='migration_v66.sql' else value
  with patch.object(Path,'read_text',broken),self.assertRaises(PlatformError):PlatformStore(path)
  with closing(sqlite3.connect(path)) as db:
   self.assertEqual(db.execute("SELECT value FROM platform_meta WHERE key='schema_version'").fetchone()[0],'65')
   self.assertFalse(db.execute("SELECT 1 FROM sqlite_master WHERE name='trilium_identity_reviews'").fetchone())
