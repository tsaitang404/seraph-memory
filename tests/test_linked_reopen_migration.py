"""Core68 fixture upgrade, native SQL guard, and partial-DDL rollback."""
from test_schema_fixture import assert_current_schema
import sqlite3,unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
from seraph_platform import PlatformStore,PlatformError
from test_schema_fixture import without_linked_reopen_schema, pre_v101_extraction_fixture
import test_extraction_linked_reopen as fixtures

class LinkedReopenMigrationTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.LinkedReopenTests();self.addCleanup(self.h.doCleanups)
  with pre_v101_extraction_fixture():self.h.setUp()
  self.f=self.h.f
 def historical(self):
  path=self.f.store.path.parent/'historical68.db'
  with closing(sqlite3.connect(path)) as db:
   self.f.store.db.backup(db);without_linked_reopen_schema(db);db.execute("UPDATE platform_meta SET value='68' WHERE key='schema_version'");db.commit()
  return path
 def test_unwithdrawn_link_is_rejected_by_native_sql_guard(self):
  h=self.h;plan=h.plan()
  with self.assertRaises(sqlite3.IntegrityError),self.f.store.transaction():
   self.f.extraction._append_review(self.f.admin,self.f.scope,plan,'reopen',{},'Synthetic raw attempt','raw-reopen')
  self.assertEqual(self.f.store.db.execute('SELECT count(*) FROM extraction_review_events').fetchone()[0],0)
 def test_nonempty68_upgrade_retains_original_decision_and_inode(self):
  path=self.historical();inode=path.stat().st_ino
  with closing(sqlite3.connect(path)) as db:before=[tuple(r) for r in db.execute('SELECT * FROM extraction_review_resolutions')]
  with closing(PlatformStore(path)) as store:
   assert_current_schema(self,store);self.assertEqual(path.stat().st_ino,inode)
   self.assertEqual([tuple(r) for r in store.db.execute('SELECT * FROM extraction_review_resolutions')],before)
   self.assertFalse(store.db.execute('SELECT 1 FROM extraction_review_events').fetchone());self.assertFalse(store.db.execute('PRAGMA foreign_key_check').fetchall())
 def test_partial69_migration_rolls_back_guard_and_metadata(self):
  path=self.historical()
  with closing(sqlite3.connect(path)) as db:
   guard=db.execute("SELECT sql FROM sqlite_master WHERE name='extraction_review_event_transition'").fetchone()[0]
   metadata=list(db.execute('SELECT * FROM platform_meta ORDER BY key'))
  native=Path.read_text
  def broken(path,*args,**kwargs):
   value=native(path,*args,**kwargs);return value+'\nCREATE TABLE incomplete_linked_reopen(' if path.name=='migration_v69.sql' else value
  with patch.object(Path,'read_text',broken),self.assertRaises(PlatformError):PlatformStore(path)
  with closing(sqlite3.connect(path)) as db:
   self.assertEqual(list(db.execute('SELECT * FROM platform_meta ORDER BY key')),metadata)
   self.assertEqual(db.execute("SELECT sql FROM sqlite_master WHERE name='extraction_review_event_transition'").fetchone()[0],guard)
 def test_missing_guard_on_current_schema_fails_closed(self):
  path=self.f.store.path.parent/'missing69-guard.db'
  with closing(sqlite3.connect(path)) as db:self.f.store.db.backup(db);db.execute('DROP TRIGGER extraction_review_event_transition');db.commit()
  with self.assertRaises(PlatformError) as error:PlatformStore(path)
  self.assertEqual(error.exception.code,'SCHEMA_VERSION')
