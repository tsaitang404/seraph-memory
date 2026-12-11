"""Core84->85 association storage is additive, observed and rollback-safe."""
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
import sqlite3,unittest
from seraph_platform import PlatformStore,PlatformError
from test_schema_fixture import without_assertion_identity_schema,assert_current_schema
from seraph_platform.read_mutation_tracking import OrdinaryMutationPlan
from seraph_platform.scope_mutation_tracking import audit
import test_platform_core as fixtures


class AssertionIdentitySchemaTests(unittest.TestCase):
 def setUp(self):
  self.f=fixtures.PlatformCase();self.f.setUp();self.addCleanup(self.f.doCleanups);self.f.entity();self.f.source()
 def old(self,name):
  path=self.f.path.parent/name
  with closing(sqlite3.connect(path)) as db:self.f.store.db.backup(db);without_assertion_identity_schema(db);db.execute("UPDATE platform_meta SET value='84' WHERE key='schema_version'");db.commit()
  return path
 def test_nonempty_upgrade_preserves_business_rows_ids_and_inode(self):
  path=self.old('knowledge84.db');inode=path.stat().st_ino;tables=('entities','entity_revisions','sources','source_revisions','scope_grants','operations')
  with closing(sqlite3.connect(path)) as db:before={t:db.execute('SELECT * FROM '+t).fetchall() for t in tables}
  with closing(PlatformStore(path)) as store:
   assert_current_schema(self,store);self.assertEqual(path.stat().st_ino,inode)
   self.assertEqual(before,{t:[tuple(r) for r in store.db.execute('SELECT * FROM '+t)] for t in tables});self.assertFalse(store.db.execute('PRAGMA foreign_key_check').fetchall());self.assertEqual(store.db.execute('SELECT count(*) FROM assertion_identity_link_revisions').fetchone()[0],0);self.assertTrue(OrdinaryMutationPlan.inspect(store.db).audit(store.db)['ordinary_tracking_intact']);self.assertTrue(audit(store)['intact'])
 def test_half_migration_rolls_back_all_objects_metadata_and_rows(self):
  path=self.old('knowledge84-rollback.db');read=Path.read_text
  with closing(sqlite3.connect(path)) as db:before=list(db.iterdump())
  def broken(p,*args,**kwargs):return read(p,*args,**kwargs)+'\nCREATE TABLE incomplete(' if p.name=='migration_v85.sql' else read(p,*args,**kwargs)
  with patch.object(Path,'read_text',broken),self.assertRaises(PlatformError):PlatformStore(path)
  with closing(sqlite3.connect(path)) as db:self.assertEqual(before,list(db.iterdump()))
  with closing(PlatformStore(path)) as store:assert_current_schema(self,store)
 def test_missing_guard_is_rejected_without_dynamic_repair(self):
  path=self.old('knowledge84-guard.db')
  with closing(PlatformStore(path)):pass
  with closing(sqlite3.connect(path)) as db:db.execute('DROP TRIGGER assertion_identity_link_no_update');db.commit();before=list(db.iterdump())
  with self.assertRaises(PlatformError):PlatformStore(path)
  with closing(sqlite3.connect(path)) as db:self.assertEqual(before,list(db.iterdump()))
