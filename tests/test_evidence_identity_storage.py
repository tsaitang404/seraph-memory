"""Core67 storage invariants, with Core68 rejecting unproven inherited support."""
from test_schema_fixture import assert_current_schema
import json,sqlite3,subprocess,sys,unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
from seraph_platform import PlatformStore,PlatformError
from seraph_platform.core import digest
from seraph_platform.entity_merge_scope import scope_reference_contract
from test_schema_fixture import without_evidence_identity_schema,EVIDENCE_IDENTITY_TABLES
import test_retrieval as fixtures

class EvidenceIdentityStorageTests(unittest.TestCase):
 def setUp(self):
  f=self.f=fixtures.RetrievalTests();f.setUp();self.addCleanup(f.doCleanups)
  self.claim,self.source=f.add('memory original evidence')
  f.store.create_assertion(f.admin,f.scope,body=f.store.get_assertion(f.admin,f.scope,self.claim['assertion_id'])['body'],source_id=self.source['source_id'],source_revision=1,operation_id='storage-second-root')
  self.parents=[r[0] for r in f.store.db.execute('SELECT id FROM evidence_contributions WHERE assertion_id=? AND assertion_revision=1 ORDER BY sequence',(self.claim['assertion_id'],))]
  self.child=self.revise('memory identity-normalized candidate',1,'storage-child')
 def revise(self,text,expected,operation):
  f=self.f;f.store.revise_assertion(f.admin,f.scope,self.claim['assertion_id'],body={'text':text},source_id=self.source['source_id'],source_revision=1,expected_revision=expected,reason='Synthetic candidate',operation_id=operation)
  return f.store.db.execute('SELECT id FROM evidence_contributions WHERE principal_id=? AND operation_id=?',(f.admin.principal_id,operation)).fetchone()[0]
 def header(self,child=None,from_revision=1,**changes):
  f=self.f;row=dict(contribution_id=child or self.child,scope_id=f.scope,from_revision=from_revision,principal_id=f.admin.principal_id,operation_id='synthetic-identity-storage',reason='Synthetic storage only',created_at=f.store.clock());row.update(changes)
  f.store.db.execute('INSERT INTO evidence_identity_derivations ('+','.join(row)+') VALUES ('+','.join(':'+k for k in row)+')',row)
 def root(self,parent=None,child=None):self.f.store.db.execute('INSERT INTO evidence_identity_roots VALUES (?,?,?)',(child or self.child,self.f.scope,parent or self.parents[0]))
 def seal(self,child=None,parents=None,**changes):
  f=self.f;parents=parents or self.parents;row=dict(contribution_id=child or self.child,scope_id=f.scope,root_count=len(parents),roots_digest=digest(sorted(parents)),principal_id=f.admin.principal_id,operation_id='synthetic-identity-storage',created_at=f.store.clock());row.update(changes)
  f.store.db.execute('INSERT INTO evidence_identity_seals ('+','.join(row)+') VALUES ('+','.join(':'+k for k in row)+')',row)
 def test_sealed_roots_survive_reopen_and_independent_readonly_snapshot(self):
  f=self.f
  with f.store.transaction():self.header();[self.root(p) for p in self.parents];self.seal()
  with closing(PlatformStore(f.store.path)) as other:
   assert_current_schema(self,other);self.assertFalse(other.db.execute('PRAGMA foreign_key_check').fetchall())
   reader=other.open_reader()
   try:self.assertEqual(reader.db.execute('SELECT root_count FROM evidence_identity_seals').fetchone()[0],2)
   finally:reader.close()
 def test_unproven_storage_records_cannot_support_runtime_evidence_or_authorize_merge(self):
  f=self.f;before=f.store.get_assertion(f.admin,f.scope,self.claim['assertion_id'])
  with f.store.transaction():
   self.header();[self.root(p) for p in self.parents];self.seal()
   gate=scope_reference_contract(f.store,f.scope)
  self.assertFalse(gate['supported']);self.assertIn('EVIDENCE_IDENTITY_RETENTION_REQUIRED',gate['reason_codes']);self.assertFalse(gate['evidence_identity_contract']['supported'])
  after=f.store.get_assertion(f.admin,f.scope,self.claim['assertion_id']);self.assertEqual(after['body'],before['body']);self.assertEqual(after['evidence'],[])
 def test_source_assertion_scope_and_parent_revision_are_exact(self):
  f=self.f
  for changes in (dict(from_revision=2),dict(from_revision=99),dict(scope_id=f.store.create_scope(f.admin,'Synthetic other scope')),dict(principal_id=f.agent.principal_id)):
   with self.subTest(changes=changes),self.assertRaises(sqlite3.IntegrityError),f.store.transaction():self.header(**changes)
  self.header()
  with self.assertRaises(sqlite3.IntegrityError):self.root(parent=self.child)
  other,source=f.add('memory unrelated evidence')
  root=f.store.db.execute('SELECT id FROM evidence_contributions WHERE assertion_id=?',(other['assertion_id'],)).fetchone()[0]
  with self.assertRaises(sqlite3.IntegrityError):self.root(parent=root)
  current=f.store.get_assertion(f.admin,f.scope,self.claim['assertion_id'])
  f.store.create_assertion(f.admin,f.scope,body=current['body'],source_id=source['source_id'],source_revision=1,operation_id='storage-different-source')
  child=f.store.db.execute("SELECT id FROM evidence_contributions WHERE operation_id='storage-different-source'").fetchone()[0]
  self.header(child)
  with self.assertRaises(sqlite3.IntegrityError):self.root(child=child)
  updated=f.store.record_source(f.admin,f.scope,system='test',external_id='1',content='Synthetic newer original source',expected_revision=1,operation_id='storage-new-source-revision')
  f.store.create_assertion(f.admin,f.scope,body=current['body'],source_id=updated['source_id'],source_revision=2,operation_id='storage-different-source-revision')
  child=f.store.db.execute("SELECT id FROM evidence_contributions WHERE operation_id='storage-different-source-revision'").fetchone()[0]
  self.header(child)
  with self.assertRaises(sqlite3.IntegrityError):self.root(child=child)
 def test_seal_requires_complete_roots_and_matching_actor_and_operation(self):
  self.header();self.root()
  for changes in (dict(root_count=0),dict(root_count=1001),dict(root_count=2),dict(principal_id=self.f.agent.principal_id),dict(operation_id='different'),dict(roots_digest='z'*64)):
   with self.subTest(changes=changes),self.assertRaises(sqlite3.IntegrityError),self.f.store.transaction():self.seal(parents=[self.parents[0]],**changes)
  self.seal(parents=[self.parents[0]])
  with self.assertRaises(sqlite3.IntegrityError):self.root(parent=self.parents[1])
 def test_derived_parents_must_be_flattened_and_original_roots_cannot_be_reclassified(self):
  self.header();self.root();self.seal(parents=[self.parents[0]])
  next_child=self.revise('memory next candidate',2,'storage-next-child');self.header(next_child,2)
  with self.assertRaises(sqlite3.IntegrityError):self.root(parent=self.child,child=next_child)
  self.root(parent=self.parents[0],child=next_child)
  self.seal(child=next_child,parents=[self.parents[0]])
  another=self.revise('memory explicit manual candidate',3,'storage-explicit-root')
  final=self.revise('memory final candidate',4,'storage-final-child');self.header(final,4);self.root(parent=another,child=final)
  with self.assertRaises(sqlite3.IntegrityError):self.header(another,3)
 def test_history_and_replace_are_immutable(self):
  self.header();[self.root(p) for p in self.parents];self.seal()
  for table in EVIDENCE_IDENTITY_TABLES:
   for sql in ('UPDATE '+table+' SET scope_id=scope_id','DELETE FROM '+table,'INSERT OR REPLACE INTO '+table+' SELECT * FROM '+table):
    with self.subTest(sql=sql),self.assertRaises(sqlite3.IntegrityError),self.f.store.transaction():self.f.store.db.execute(sql)
 def test_transaction_rollback_removes_partial_group(self):
  with self.assertRaises(RuntimeError),self.f.store.transaction():self.header();self.root();raise RuntimeError('Synthetic abort')
  for table in EVIDENCE_IDENTITY_TABLES:self.assertEqual(self.f.store.db.execute('SELECT count(*) FROM '+table).fetchone()[0],0)
 def test_process_exit_before_commit_leaves_no_candidate_or_partial_inheritance(self):
  f=self.f;before=f.store.get_assertion(f.admin,f.scope,self.claim['assertion_id'])
  code='''
import json,os,sys
from seraph_platform import PlatformStore,Session
d=json.load(sys.stdin);s=PlatformStore(d['path']);actor=Session(d['principal'])
with s.transaction():
 s.revise_assertion(actor,d['scope'],d['assertion'],body={'text':'memory uncommitted identity candidate'},source_id=d['source'],source_revision=1,expected_revision=2,reason='Synthetic uncommitted inheritance',operation_id='crash-candidate')
 child=s.db.execute("SELECT id FROM evidence_contributions WHERE operation_id='crash-candidate'").fetchone()[0]
 s.db.execute('INSERT INTO evidence_identity_derivations VALUES (?,?,?,?,?,?,?)',(child,d['scope'],2,d['principal'],'crash-identity','Synthetic crash',s.clock()))
 s.db.execute('INSERT INTO evidence_identity_roots VALUES (?,?,?)',(child,d['scope'],d['root']))
 os._exit(0)
'''
  result=subprocess.run([sys.executable,'-B','-c',code],input=json.dumps(dict(path=str(f.store.path),principal=f.admin.principal_id,scope=f.scope,assertion=self.claim['assertion_id'],source=self.source['source_id'],root=self.parents[0])),text=True,capture_output=True,timeout=15)
  self.assertEqual(result.returncode,0,'Isolated uncommitted inheritance process failed')
  self.assertEqual(f.store.get_assertion(f.admin,f.scope,self.claim['assertion_id']),before)
  for table in EVIDENCE_IDENTITY_TABLES:self.assertEqual(f.store.db.execute('SELECT count(*) FROM '+table).fetchone()[0],0)
  self.assertFalse(f.store.db.execute("SELECT 1 FROM operations WHERE operation_id='crash-candidate'").fetchone())
  self.assertEqual(f.store.db.execute('PRAGMA integrity_check').fetchone()[0],'ok')
 def historical(self,name):
  path=Path(self.f.temp.name)/name
  with closing(sqlite3.connect(path)) as db:
   self.f.store.db.backup(db);without_evidence_identity_schema(db);db.execute("UPDATE platform_meta SET value='66' WHERE key='schema_version'");db.commit()
  return path
 def test_core66_upgrade_preserves_evidence_operations_view_and_inode(self):
  path=self.historical('core66-evidence.db');inode=path.stat().st_ino
  with closing(sqlite3.connect(path)) as db:before={t:db.execute('SELECT * FROM '+t).fetchall() for t in ('evidence_contributions','assertion_evidence','assertion_revisions','operations','active_assertion_evidence')}
  with closing(PlatformStore(path)) as upgraded:
   self.assertEqual(path.stat().st_ino,inode);assert_current_schema(self,upgraded)
   for table,rows in before.items():self.assertEqual([tuple(r) for r in upgraded.db.execute('SELECT * FROM '+table)],rows)
   for table in EVIDENCE_IDENTITY_TABLES:self.assertEqual(upgraded.db.execute('SELECT count(*) FROM '+table).fetchone()[0],0)
 def test_partial_migration_rolls_back_to_unchanged_core66(self):
  path=self.historical('core66-abort.db');native=Path.read_text
  def broken(p,*a,**kw):
   result=native(p,*a,**kw);return result+'\nCREATE TABLE incomplete_evidence_identity(' if p.name=='migration_v67.sql' else result
  with patch.object(Path,'read_text',broken),self.assertRaises(PlatformError):PlatformStore(path)
  with closing(sqlite3.connect(path)) as db:
   self.assertEqual(db.execute("SELECT value FROM platform_meta WHERE key='schema_version'").fetchone()[0],'66')
   self.assertFalse(db.execute("SELECT 1 FROM sqlite_master WHERE name='evidence_identity_derivations'").fetchone())
