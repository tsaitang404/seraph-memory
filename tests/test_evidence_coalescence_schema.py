"""Core85->86 is additive, observed and wholly rollback-safe."""
import sqlite3,unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
from seraph_platform import PlatformStore,PlatformError
from seraph_platform.scope_mutation_tracking import audit
from seraph_platform.read_evidence_index import ReadEvidenceIndex
from test_schema_fixture import without_coalescence_evidence_schema,assert_current_schema
import test_platform_core as fixtures

class CoalescenceSchemaTests(unittest.TestCase):
 def setUp(self):
  self.f=fixtures.PlatformCase();self.addCleanup(self.f.doCleanups);self.f.setUp();self.f.entity();self.f.source()
 def old(self,name):
  path=self.f.path.parent/name
  with closing(sqlite3.connect(path)) as db:self.f.store.db.backup(db);without_coalescence_evidence_schema(db);db.execute("UPDATE platform_meta SET value='85' WHERE key='schema_version'");db.commit()
  return path
 def test_nonempty_upgrade_preserves_ids_rows_inode_and_foreign_keys(self):
  path=self.old('cross-predecessor.db');inode=path.stat().st_ino;tables=('entities','entity_revisions','sources','source_revisions','operations','scope_grants')
  with closing(sqlite3.connect(path)) as db:before={t:db.execute('SELECT * FROM '+t).fetchall() for t in tables}
  with closing(PlatformStore(path)) as store:
   assert_current_schema(self,store);self.assertEqual(path.stat().st_ino,inode);self.assertEqual(before,{t:[tuple(r) for r in store.db.execute('SELECT * FROM '+t)] for t in tables});self.assertFalse(store.db.execute('PRAGMA foreign_key_check').fetchall());self.assertTrue(audit(store)['intact']);self.assertTrue(ReadEvidenceIndex(store).rebuild()['certified']);self.assertEqual(store.db.execute('SELECT count(*) FROM evidence_coalescence_derivations').fetchone()[0],0)
 def test_half_migration_rolls_back_schema_metadata_and_business_data(self):
  path=self.old('cross-rollback.db');read=Path.read_text
  with closing(sqlite3.connect(path)) as db:before=list(db.iterdump())
  def broken(p,*args,**kwargs):return read(p,*args,**kwargs)+'\nCREATE TABLE incomplete(' if p.name=='migration_v86.sql' else read(p,*args,**kwargs)
  with patch.object(Path,'read_text',broken),self.assertRaises(PlatformError):PlatformStore(path)
  with closing(sqlite3.connect(path)) as db:self.assertEqual(before,list(db.iterdump()))
  with closing(PlatformStore(path)) as store:assert_current_schema(self,store)
 def test_missing_guard_is_rejected_without_dynamic_repair(self):
  path=self.old('cross-guard.db')
  with closing(PlatformStore(path)):pass
  with closing(sqlite3.connect(path)) as db:db.execute('DROP TRIGGER evidence_coalescence_seals_no_update');db.commit();before=list(db.iterdump())
  with self.assertRaises(PlatformError):PlatformStore(path)
  with closing(sqlite3.connect(path)) as db:self.assertEqual(before,list(db.iterdump()))
