"""Additive schema79->80 cursor indexes preserve data and ordered query plans."""
from contextlib import closing
import sqlite3
import unittest
from pathlib import Path
from unittest.mock import patch
import test_platform_core as fixtures
from test_schema_fixture import without_extraction_refresh_schema
from seraph_platform import PlatformStore, PlatformError


class RefreshSchemaTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.PlatformCase();self.f.setUp();self.addCleanup(self.f.doCleanups);self.f.source();self.f.entity()
    def test_upgrade_preserves_rows_and_uses_cursor_indexes_without_sort(self):
        path=self.f.path.parent/'historical79.db'
        with closing(sqlite3.connect(path)) as db:
            self.f.store.db.backup(db);without_extraction_refresh_schema(db);db.execute("UPDATE platform_meta SET value='79' WHERE key='schema_version'");db.commit();before=db.execute('SELECT * FROM sources').fetchall()
        with closing(PlatformStore(path)) as upgraded:
            self.assertEqual([tuple(r) for r in upgraded.db.execute('SELECT * FROM sources')],before);self.assertEqual(upgraded.db.execute('PRAGMA foreign_key_check').fetchall(),[])
            page=[r[3] for r in upgraded.db.execute("EXPLAIN QUERY PLAN SELECT id FROM jobs INDEXED BY extraction_refresh_candidates WHERE scope_id=? AND kind='knowledge.extract' AND rowid<=? AND id>? AND state IN ('queued','retry_wait','running','superseded') ORDER BY id LIMIT 26",(self.f.scope,100,''))]
            self.assertTrue(any('extraction_refresh_candidates' in line for line in page));self.assertFalse(any('TEMP B-TREE' in line for line in page))
            frontier=[r[3] for r in upgraded.db.execute("EXPLAIN QUERY PLAN SELECT rowid FROM jobs INDEXED BY extraction_refresh_frontier WHERE scope_id=? AND kind='knowledge.extract' ORDER BY rowid DESC LIMIT 1",(self.f.scope,))]
            self.assertTrue(any('extraction_refresh_frontier' in line for line in frontier));self.assertFalse(any('TEMP B-TREE' in line for line in frontier))
    def test_missing_or_replaced_cursor_index_is_not_accepted_on_open(self):
        with self.f.store.transaction():self.f.store.db.execute('DROP INDEX extraction_refresh_candidates')
        with self.assertRaises(PlatformError) as error:PlatformStore(self.f.path)
        self.assertEqual(error.exception.code,'SCHEMA_VERSION')
    def test_failed_index_migration_rolls_back_both_indexes_and_version(self):
        path=self.f.path.parent/'failed80.db'
        with closing(sqlite3.connect(path)) as db:
            self.f.store.db.backup(db);without_extraction_refresh_schema(db);db.execute("UPDATE platform_meta SET value='79' WHERE key='schema_version'");db.commit();before=list(db.iterdump())
        native=Path.read_text
        def broken(file,*args,**kwargs):return native(file,*args,**kwargs)+('\nCREATE TABLE unfinished(' if file.name=='migration_v80.sql' else '')
        with patch.object(Path,'read_text',broken),self.assertRaises(PlatformError):PlatformStore(path)
        with closing(sqlite3.connect(path)) as db:self.assertEqual(list(db.iterdump()),before)
