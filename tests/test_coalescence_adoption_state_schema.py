"""Core87->88 preserves real native adoption anchors; no eager state copies."""
import sqlite3,unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
from seraph_platform import PlatformStore,PlatformError
from seraph_platform.scope_mutation_tracking import audit
from seraph_platform.coalescence_adoptions import CoalescenceAdoptions
from test_schema_fixture import without_coalescence_adoption_state_schema,assert_current_schema
import test_coalescence_adoptions as fixtures

class AdoptionStateSchemaTests(unittest.TestCase):
 def setUp(self):
  self.f=fixtures.CoalescenceAdoptionTests();self.addCleanup(self.f.doCleanups);self.f.setUp();self.adoption=self.f.adopt();self.store=self.f.store
 def old(self,name):
  path=self.store.path.parent/name
  with closing(sqlite3.connect(path)) as db:self.store.db.backup(db);without_coalescence_adoption_state_schema(db);db.execute("UPDATE platform_meta SET value='87' WHERE key='schema_version'");db.commit()
  return path
 def test_nonempty_adoption_upgrade_retains_rows_ids_inode_and_implicit_active_zero(self):
  path=self.old('lifecycle-predecessor.db');inode=path.stat().st_ino;tables=('coalescence_adoptions','coalescence_adoption_members','operations','assertions','assertion_revisions','acceptances','scope_grants')
  with closing(sqlite3.connect(path)) as db:before={t:db.execute('SELECT * FROM '+t).fetchall() for t in tables}
  with closing(PlatformStore(path,clock=self.store.clock)) as store:
   assert_current_schema(self,store);self.assertEqual(path.stat().st_ino,inode);self.assertEqual(before,{t:[tuple(r) for r in store.db.execute('SELECT * FROM '+t)] for t in tables});self.assertFalse(store.db.execute('PRAGMA foreign_key_check').fetchall());self.assertTrue(audit(store)['intact']);state=CoalescenceAdoptions(store).inspect(self.f.admin,self.f.scope,adoption_id=self.adoption['id']);self.assertEqual(state['lifecycle']['revision'],0);self.assertTrue(state['inputs_current']);self.assertEqual(store.db.execute('SELECT count(*) FROM coalescence_adoption_states').fetchone()[0],0)
 def test_late_failure_restores_schema_metadata_data_and_retry_succeeds(self):
  path=self.old('lifecycle-rollback.db');read=Path.read_text
  with closing(sqlite3.connect(path)) as db:before=list(db.iterdump())
  def broken(p,*args,**kwargs):return read(p,*args,**kwargs)+'\nCREATE TABLE unfinished(' if p.name=='migration_v88.sql' else read(p,*args,**kwargs)
  with patch.object(Path,'read_text',broken),self.assertRaises(PlatformError):PlatformStore(path,clock=self.store.clock)
  with closing(sqlite3.connect(path)) as db:self.assertEqual(before,list(db.iterdump()))
  with closing(PlatformStore(path,clock=self.store.clock)) as store:assert_current_schema(self,store)
 def test_missing_head_guard_refuses_reopen_without_repair(self):
  path=self.old('lifecycle-guard.db')
  with closing(PlatformStore(path,clock=self.store.clock)):pass
  with closing(sqlite3.connect(path)) as db:db.execute('DROP TRIGGER coalescence_adoption_state_head_update');db.commit();before=list(db.iterdump())
  with self.assertRaises(PlatformError):PlatformStore(path,clock=self.store.clock)
  with closing(sqlite3.connect(path)) as db:self.assertEqual(before,list(db.iterdump()))
