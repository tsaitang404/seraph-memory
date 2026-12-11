"""Schema78 upgrade is additive, atomic, and refuses unreviewed reserved sources."""
from contextlib import closing
from pathlib import Path
import sqlite3
import unittest
from unittest.mock import patch
import test_platform_core as fixtures
from test_schema_fixture import without_alias_schema
from seraph_platform import PlatformStore, PlatformError


class AliasMigrationTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.PlatformCase();self.f.setUp();self.addCleanup(self.f.doCleanups);self.f.source();self.f.entity()
    def historical(self):
        path=self.f.path.parent/'historical78.db'
        with closing(sqlite3.connect(path)) as db:
            self.f.store.db.backup(db);without_alias_schema(db)
            db.execute("UPDATE platform_meta SET value='78' WHERE key='schema_version'");db.commit()
        return path
    def test_populated_upgrade_retains_original_rows_and_initializes_empty_alias_index(self):
        path=self.historical()
        with closing(sqlite3.connect(path)) as db:before=db.execute('SELECT * FROM sources').fetchall();entities=db.execute('SELECT * FROM entities').fetchall()
        with closing(PlatformStore(path)) as upgraded:
            self.assertEqual([tuple(r) for r in upgraded.db.execute('SELECT * FROM sources')],before);self.assertEqual([tuple(r) for r in upgraded.db.execute('SELECT * FROM entities')],entities)
            self.assertEqual(upgraded.db.execute('SELECT COUNT(*) FROM entity_aliases').fetchone()[0],0)
            self.assertEqual(upgraded.db.execute('PRAGMA foreign_key_check').fetchall(),[])
            from seraph_platform.scope_mutation_tracking import audit
            self.assertTrue(audit(upgraded)['intact']);self.assertNotIn('entity_aliases',audit(upgraded)['global_tables'])
            from seraph_platform.read_mutation_tracking import OrdinaryMutationPlan
            self.assertTrue(OrdinaryMutationPlan.inspect(upgraded.db).audit(upgraded.db)['ordinary_tracking_intact'])
    def test_failed_migration_rolls_back_schema_and_version(self):
        path=self.historical();native=Path.read_text
        def invalid(file,*a,**kw):return native(file,*a,**kw)+('\nCREATE TABLE incomplete(' if file.name=='migration_v79.sql' else '')
        with patch.object(Path,'read_text',invalid),self.assertRaises(PlatformError):PlatformStore(path)
        with closing(sqlite3.connect(path)) as db:
            self.assertEqual(db.execute("SELECT value FROM platform_meta WHERE key='schema_version'").fetchone()[0],'78');self.assertIsNone(db.execute("SELECT 1 FROM sqlite_master WHERE name='entity_aliases'").fetchone())
    def test_reserved_source_collision_requires_explicit_offline_inspection(self):
        path=self.historical()
        # A prior generic source may have used the now-reserved system name.
        # Preserve it byte-for-byte and refuse to claim it as native aliases.
        with closing(sqlite3.connect(path)) as db:
            db.execute("UPDATE sources SET system='platform.entity-aliases/1'");db.commit();before=list(db.iterdump())
        with self.assertRaises(PlatformError) as error:PlatformStore(path)
        self.assertEqual(error.exception.code,'ALIAS_MIGRATION_REQUIRED')
        with closing(sqlite3.connect(path)) as db:self.assertEqual(list(db.iterdump()),before)
