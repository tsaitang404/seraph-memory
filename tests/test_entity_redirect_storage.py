"""Native Core65 constraints and transactional Core64 upgrades, local only."""
from test_schema_fixture import assert_current_schema
import sqlite3,unittest
from pathlib import Path
from contextlib import closing
from unittest.mock import patch
from seraph_platform import PlatformStore
from seraph_platform.entity_redirects import EntityRedirects
from test_schema_fixture import without_entity_redirect_schema
import test_retrieval as fixtures

class RedirectStorageTests(unittest.TestCase):
 def setUp(self):
  f=self.f=fixtures.RetrievalTests();f.setUp();self.addCleanup(f.doCleanups);self.ids=[]
  for n in range(3):self.ids.append(f.store.create_entity(f.admin,f.scope,namespace='native-redirect',external_key=str(n),type_key='host',name='Synthetic',operation_id='native-'+str(n))['entity_id'])
 def record(self,source,target,revision=1,state='active',scope=None):
  self.f.store.db.execute('INSERT INTO entity_redirect_revisions VALUES (?,?,?,?,?,?,?,?)',(source,scope or self.f.scope,revision,target,state,'Synthetic','redirect-'+source+'-'+str(revision),0))
 def head(self,source,revision=1):
  self.f.store.db.execute('INSERT INTO entity_redirect_heads VALUES (?,?,?)',(source,self.f.scope,revision))
 def activate(self,a,b):
  with self.f.store.transaction():self.record(a,b);self.head(a)
 def test_native_chain_survives_reopen_and_readonly_reader(self):
  a,b,c=self.ids;self.activate(a,b);self.activate(b,c)
  with closing(PlatformStore(self.f.store.path)) as store:
   self.assertEqual(EntityRedirects(store).resolve(self.f.admin,self.f.scope,entity_id=a)['canonical_id'],c)
   with closing(store.open_reader()) as reader:self.assertEqual(EntityRedirects(reader).resolve(self.f.admin,self.f.scope,entity_id=a)['canonical_id'],c)
 def test_self_cross_scope_and_missing_target_rejected(self):
  a,b,_=self.ids
  other=self.f.store.create_scope(self.f.admin,'Other native redirects')
  foreign=self.f.store.create_entity(self.f.admin,other,namespace='n',external_key='x',type_key='host',name='Other',operation_id='foreign')['entity_id']
  for target in (a,foreign,'absent'):
   with self.assertRaises(sqlite3.IntegrityError),self.f.store.transaction():self.record(a,target)
 def test_cycles_rejected_atomically(self):
  a,b,c=self.ids;self.activate(a,b);self.activate(b,c)
  with self.assertRaises(sqlite3.IntegrityError),self.f.store.transaction():self.record(c,a);self.head(c)
  self.assertIsNone(self.f.store.db.execute('SELECT 1 FROM entity_redirect_revisions WHERE source_id=?',(c,)).fetchone())
 def test_release_appends_history_and_preserves_original_identity(self):
  a,b,_=self.ids;self.activate(a,b)
  with self.f.store.transaction():
   self.record(a,None,2,'released');self.f.store.db.execute('UPDATE entity_redirect_heads SET revision=2 WHERE source_id=?',(a,))
  self.assertEqual(EntityRedirects(self.f.store).resolve(self.f.admin,self.f.scope,entity_id=a)['canonical_id'],a)
  self.assertEqual(self.f.store.db.execute('SELECT COUNT(*) FROM entity_redirect_revisions WHERE source_id=?',(a,)).fetchone()[0],2)
  for sql in ('DELETE FROM entity_redirect_revisions','UPDATE entity_redirect_revisions SET reason=reason','DELETE FROM entity_redirect_heads'):
   with self.assertRaises(sqlite3.IntegrityError),self.f.store.transaction():self.f.store.db.execute(sql)
 def test_sequence_and_head_rewind_rejected(self):
  a,b,_=self.ids;self.activate(a,b)
  with self.assertRaises(sqlite3.IntegrityError),self.f.store.transaction():self.record(a,None,3,'released')
  with self.assertRaises(sqlite3.IntegrityError),self.f.store.transaction():self.f.store.db.execute('UPDATE entity_redirect_heads SET revision=revision WHERE source_id=?',(a,))
 def test_replace_cannot_rewind_or_overwrite_history(self):
  a,b,_=self.ids;self.activate(a,b)
  for sql,args in (("INSERT OR REPLACE INTO entity_redirect_heads VALUES (?,?,1)",(a,self.f.scope)),("INSERT OR REPLACE INTO entity_redirect_revisions SELECT * FROM entity_redirect_revisions WHERE source_id=?",(a,))):
   with self.assertRaises(sqlite3.IntegrityError),self.f.store.transaction():self.f.store.db.execute(sql,args)
 def test_head_update_cannot_create_cycle(self):
  a,b,c=self.ids;self.activate(a,b);self.activate(c,a)
  with self.assertRaises(sqlite3.IntegrityError),self.f.store.transaction():
   self.record(a,c,2);self.f.store.db.execute('UPDATE entity_redirect_heads SET revision=2 WHERE source_id=?',(a,))
  self.assertEqual(EntityRedirects(self.f.store).resolve(self.f.admin,self.f.scope,entity_id=c)['canonical_id'],b)
 def historical(self):
  path=self.f.store.path.parent/'redirect-historical64.db'
  with closing(sqlite3.connect(path)) as db:
   self.f.store.db.backup(db);without_entity_redirect_schema(db);db.execute("UPDATE platform_meta SET value='64' WHERE key='schema_version'");db.commit()
  return path
 def snapshot(self,path):
  with closing(sqlite3.connect(path)) as db:
   schema=db.execute('SELECT type,name,sql FROM sqlite_master ORDER BY type,name').fetchall()
   tables=[r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")]
   return schema,{t:sorted(repr(tuple(r)) for r in db.execute('SELECT * FROM "'+t+'"')) for t in tables}
 def test_upgrade64_preserves_inode_entities_and_reopens(self):
  path=self.historical();inode=path.stat().st_ino
  with closing(PlatformStore(path)) as upgraded:
   assert_current_schema(self,upgraded);self.assertEqual(path.stat().st_ino,inode)
   self.assertEqual(upgraded.db.execute('SELECT COUNT(*) FROM entity_redirect_heads').fetchone()[0],0)
   for entity in self.ids:self.assertEqual(EntityRedirects(upgraded).resolve(self.f.admin,self.f.scope,entity_id=entity)['canonical_id'],entity)
   self.assertFalse(upgraded.db.execute('PRAGMA foreign_key_check').fetchall())
  with closing(PlatformStore(path)) as reopened:assert_current_schema(self,reopened)
 def test_partial65_failure_rolls_back_all_schema_and_metadata(self):
  path=self.historical();before=self.snapshot(path);native=Path.read_text
  def broken(file,*args,**kw):
   value=native(file,*args,**kw)
   return value+'\nCREATE TABLE incomplete(' if file.name=='migration_v65.sql' else value
  with patch.object(Path,'read_text',broken),self.assertRaises(Exception):PlatformStore(path)
  self.assertEqual(before,self.snapshot(path))
