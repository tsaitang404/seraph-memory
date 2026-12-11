"""Core86->87 registry migration is additive and transactionally recoverable."""
import sqlite3,unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
from seraph_platform import PlatformStore,PlatformError
from seraph_platform.scope_mutation_tracking import audit
from test_schema_fixture import without_coalescence_adoption_schema,assert_current_schema
import test_platform_core as fixtures

class AdoptionSchemaTests(unittest.TestCase):
 def setUp(self):
  self.f=fixtures.PlatformCase();self.addCleanup(self.f.doCleanups);self.f.setUp();self.f.entity();self.f.source()
 def old(self,name):
  path=self.f.path.parent/name
  with closing(sqlite3.connect(path)) as db:self.f.store.db.backup(db);without_coalescence_adoption_schema(db);db.execute("UPDATE platform_meta SET value='86' WHERE key='schema_version'");db.commit()
  return path
 def test_upgrade_preserves_existing_rows_ids_inode_and_foreign_keys(self):
  path=self.old('adoption-predecessor.db');inode=path.stat().st_ino;tables=('entities','entity_revisions','sources','source_revisions','operations','scope_grants')
  with closing(sqlite3.connect(path)) as db:before={t:db.execute('SELECT * FROM '+t).fetchall() for t in tables}
  with closing(PlatformStore(path)) as store:
   assert_current_schema(self,store);self.assertEqual(path.stat().st_ino,inode);self.assertEqual(before,{t:[tuple(r) for r in store.db.execute('SELECT * FROM '+t)] for t in tables});self.assertFalse(store.db.execute('PRAGMA foreign_key_check').fetchall());self.assertTrue(audit(store)['intact']);self.assertEqual(store.db.execute('SELECT count(*) FROM coalescence_adoptions').fetchone()[0],0)
 def test_late_migration_failure_restores_full_schema_metadata_and_data(self):
  path=self.old('adoption-rollback.db');read=Path.read_text
  with closing(sqlite3.connect(path)) as db:before=list(db.iterdump())
  def broken(p,*args,**kwargs):return read(p,*args,**kwargs)+'\nCREATE TABLE incomplete(' if p.name=='migration_v87.sql' else read(p,*args,**kwargs)
  with patch.object(Path,'read_text',broken),self.assertRaises(PlatformError):PlatformStore(path)
  with closing(sqlite3.connect(path)) as db:self.assertEqual(before,list(db.iterdump()))
  with closing(PlatformStore(path)) as store:assert_current_schema(self,store)
 def test_missing_registry_guard_refuses_reopen_without_repair(self):
  path=self.old('adoption-guard.db')
  with closing(PlatformStore(path)):pass
  with closing(sqlite3.connect(path)) as db:db.execute('DROP TRIGGER coalescence_adoption_members_no_delete');db.commit();before=list(db.iterdump())
  with self.assertRaises(PlatformError):PlatformStore(path)
  with closing(sqlite3.connect(path)) as db:self.assertEqual(before,list(db.iterdump()))
