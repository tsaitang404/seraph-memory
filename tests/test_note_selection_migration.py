"""Nonempty Core69 migration and rollback keep original note mappings intact."""
from test_schema_fixture import assert_current_schema
from contextlib import closing
from pathlib import Path
import sqlite3
import unittest
from unittest.mock import patch
from seraph_platform import PlatformStore,PlatformError
from test_schema_fixture import without_note_selection_schema
import test_trilium_note_selection_storage as fixtures


class NoteSelectionMigrationTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.StoredSelectionTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.store=self.h.store
 def historical(self):
  path=self.store.path.parent/'historical69-note-selection.db'
  with closing(sqlite3.connect(path)) as db:
   self.store.db.backup(db);without_note_selection_schema(db);db.execute("UPDATE platform_meta SET value='69' WHERE key='schema_version'");db.commit()
  return path
 def test_nonempty69_upgrade_keeps_mappings_baselines_grants_and_inode(self):
  path=self.historical();inode=path.stat().st_ino
  with closing(sqlite3.connect(path)) as db:before={t:list(db.execute('SELECT * FROM '+t)) for t in ('trilium_sync_maps','trilium_sync_baselines','trilium_notes','scope_grants','operations','outbox')}
  with closing(PlatformStore(path)) as store:
   assert_current_schema(self,store);self.assertEqual(path.stat().st_ino,inode)
   for table,rows in before.items():self.assertEqual([tuple(r) for r in store.db.execute('SELECT * FROM '+table)],rows)
   self.assertEqual(store.db.execute('SELECT count(*) FROM trilium_note_selection_revisions').fetchone()[0],0)
   self.assertFalse(store.db.execute('PRAGMA foreign_key_check').fetchall());self.assertEqual(store.db.execute('PRAGMA integrity_check').fetchone()[0],'ok')
 def test_partial70_ddl_rolls_back_new_table_and_migration_metadata(self):
  path=self.historical()
  with closing(sqlite3.connect(path)) as db:before=list(db.execute('SELECT * FROM platform_meta ORDER BY key'))
  native=Path.read_text
  def broken(p,*args,**kwargs):
   value=native(p,*args,**kwargs);return value+'\nCREATE TABLE incomplete_note_selection(' if p.name=='migration_v70.sql' else value
  with patch.object(Path,'read_text',broken),self.assertRaises(PlatformError):PlatformStore(path)
  with closing(sqlite3.connect(path)) as db:
   self.assertEqual(list(db.execute('SELECT * FROM platform_meta ORDER BY key')),before)
   self.assertIsNone(db.execute("SELECT 1 FROM sqlite_master WHERE name='trilium_note_selection_revisions'").fetchone())
 def test_current70_missing_history_guard_is_not_repaired_on_startup(self):
  path=self.store.path.parent/'missing-choice-history-guard.db'
  with closing(sqlite3.connect(path)) as db:self.store.db.backup(db);db.execute('DROP TRIGGER trilium_note_selection_no_delete');db.commit()
  with self.assertRaises(PlatformError) as error:PlatformStore(path)
  self.assertEqual(error.exception.code,'SCHEMA_VERSION')
