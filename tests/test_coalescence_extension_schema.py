"""Core88->89 adds a pending inbox without changing adopted support or pauses."""
import sqlite3,unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
from seraph_platform import PlatformStore,PlatformError
from seraph_platform.scope_mutation_tracking import audit
from seraph_platform.coalescence_adoption_states import CoalescenceAdoptionStates
from test_schema_fixture import without_coalescence_extension_schema,assert_current_schema
import test_coalescence_adoption_states as fixtures

class ExtensionSchemaTests(unittest.TestCase):
 def setUp(self):
  self.f=fixtures.AdoptionLifecycleTests();self.addCleanup(self.f.doCleanups);self.f.setUp();self.f.change();self.store=self.f.store
 def old(self,name):
  path=self.store.path.parent/name
  with closing(sqlite3.connect(path)) as db:self.store.db.backup(db);without_coalescence_extension_schema(db);db.execute("UPDATE platform_meta SET value='88' WHERE key='schema_version'");db.commit()
  return path
 def test_nonempty_upgrade_preserves_state_history_ids_rows_inode_and_foreign_keys(self):
  path=self.old('extension-predecessor.db');inode=path.stat().st_ino;tables=('coalescence_adoptions','coalescence_adoption_members','coalescence_adoption_states','coalescence_adoption_state_heads','operations','assertions','assertion_revisions','assertion_evidence','evidence_contributions')
  with closing(sqlite3.connect(path)) as db:before={t:db.execute('SELECT * FROM '+t).fetchall() for t in tables}
  with closing(PlatformStore(path,clock=self.store.clock)) as store:
   assert_current_schema(self,store);self.assertEqual(path.stat().st_ino,inode);self.assertEqual(before,{t:[tuple(r) for r in store.db.execute('SELECT * FROM '+t)] for t in tables});self.assertFalse(store.db.execute('PRAGMA foreign_key_check').fetchall());self.assertTrue(audit(store)['intact']);self.assertEqual(CoalescenceAdoptionStates(store).get(self.f.admin,self.f.scope,adoption_id=self.f.adoption['id'])['state'],'paused');self.assertEqual(store.db.execute('SELECT count(*) FROM coalescence_evidence_extensions').fetchone()[0],0)
 def test_late_migration_failure_restores_whole_predecessor_and_allows_retry(self):
  path=self.old('extension-rollback.db');read=Path.read_text
  with closing(sqlite3.connect(path)) as db:before=list(db.iterdump())
  def broken(p,*args,**kwargs):return read(p,*args,**kwargs)+'\nCREATE TABLE incomplete(' if p.name=='migration_v89.sql' else read(p,*args,**kwargs)
  with patch.object(Path,'read_text',broken),self.assertRaises(PlatformError):PlatformStore(path,clock=self.store.clock)
  with closing(sqlite3.connect(path)) as db:self.assertEqual(before,list(db.iterdump()))
  with closing(PlatformStore(path,clock=self.store.clock)) as store:assert_current_schema(self,store)
 def test_missing_extension_guard_refuses_reopen_without_implicit_repair(self):
  path=self.old('extension-guard.db')
  with closing(PlatformStore(path,clock=self.store.clock)):pass
  with closing(sqlite3.connect(path)) as db:db.execute('DROP TRIGGER coalescence_extensions_no_update');db.commit();before=list(db.iterdump())
  with self.assertRaises(PlatformError):PlatformStore(path,clock=self.store.clock)
  with closing(sqlite3.connect(path)) as db:self.assertEqual(before,list(db.iterdump()))
