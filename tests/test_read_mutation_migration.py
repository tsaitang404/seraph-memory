"""Versioned Core62->63 migration of synthetic native data, never deployment."""
from contextlib import closing
from pathlib import Path
from collections import Counter
from unittest.mock import patch
import sqlite3,unittest
import test_reader_version as fixtures
from test_schema_fixture import without_read_mutation_schema,READ_MUTATION_OBJECTS,REVIEW_LOOKUP_OBJECTS
from seraph_platform import PlatformStore,PlatformError
from seraph_platform.read_mutation_tracking import OrdinaryMutationPlan


class MutationMigrationTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.ReaderVersionTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        f=self.f
        self.source=f.store.record_source(f.owner,f.scope,system='synthetic',external_id='root',content='Original synthetic evidence',operation_id='original')

    def snapshot(self,db):
        return {name:sorted(repr(tuple(row)) for row in db.execute('SELECT * FROM "'+name.replace('"','""')+'"')) for name, in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}

    def historical62(self):
        f=self.f;path=f.store.path.parent/'historical62.db'
        with closing(sqlite3.connect(path)) as db:
            f.store.db.backup(db);without_read_mutation_schema(db)
            db.execute("UPDATE platform_meta SET value='62' WHERE key='schema_version'");db.commit()
        return path

    def test_nonempty_upgrade_preserves_rows_ids_grants_inode_and_exact_objects(self):
        f=self.f;path=self.historical62();inode=path.stat().st_ino
        with closing(sqlite3.connect(path)) as db:
            before=self.snapshot(db);objects={row[0] for row in db.execute('SELECT name FROM sqlite_master')}
        with closing(PlatformStore(path)) as upgraded:
            after=self.snapshot(upgraded.db)
            self.assertEqual(upgraded.SCHEMA_VERSION,'64');self.assertEqual(path.stat().st_ino,inode)
            self.assertEqual({k:v for k,v in after.items() if k in before and k!='platform_meta'},{k:v for k,v in before.items() if k!='platform_meta'})
            self.assertEqual({row[0] for row in upgraded.db.execute('SELECT name FROM sqlite_master')}-objects,READ_MUTATION_OBJECTS|REVIEW_LOOKUP_OBJECTS)
            self.assertTrue(OrdinaryMutationPlan.inspect(upgraded.db).audit(upgraded.db)['ordinary_tracking_intact'])
            self.assertEqual(upgraded.get_source(f.agent,f.scope,self.source['source_id'],1)['revision'],1)
            self.assertEqual(upgraded.db.execute('PRAGMA foreign_key_check').fetchall(),[])
            before_count=upgraded.db.execute('SELECT count(*) FROM read_mutation_events').fetchone()[0]
            self.assertEqual(upgraded.record_source(f.owner,f.scope,system='synthetic',external_id='root',content='Original synthetic evidence',operation_id='original'),self.source)
            self.assertEqual(upgraded.db.execute('SELECT count(*) FROM read_mutation_events').fetchone()[0],before_count)

    def test_partial63_migration_rolls_back_all_schema_and_data(self):
        path=self.historical62();read=Path.read_text
        with closing(sqlite3.connect(path)) as db:before=self.snapshot(db);objects=db.execute('SELECT type,name,sql FROM sqlite_master ORDER BY type,name').fetchall()
        def broken(file,*args,**kwargs):return read(file,*args,**kwargs)+'\nCREATE TABLE incomplete(' if file.name=='migration_v63.sql' else read(file,*args,**kwargs)
        with patch.object(Path,'read_text',broken),self.assertRaises(PlatformError):PlatformStore(path)
        with closing(sqlite3.connect(path)) as db:
            self.assertEqual(self.snapshot(db),before);self.assertEqual(db.execute('SELECT type,name,sql FROM sqlite_master ORDER BY type,name').fetchall(),objects)
        with closing(PlatformStore(path)) as upgraded:self.assertEqual(upgraded.SCHEMA_VERSION,'64')

    def test_cross_connection_native_source_write_and_reader_snapshot_are_recorded(self):
        f=self.f
        with f.reader.transaction(read_only=True):
            last=f.reader.db.execute('SELECT max(sequence) FROM read_mutation_events').fetchone()[0]
            with closing(PlatformStore(f.store.path)) as writer:
                writer.record_source(f.owner,f.scope,system='synthetic',external_id='root',content='Concurrent synthetic evidence',expected_revision=1,operation_id='concurrent')
            self.assertEqual(f.reader.db.execute('SELECT max(sequence) FROM read_mutation_events').fetchone()[0],last)
        with f.reader.transaction(read_only=True):
            events=f.reader.db.execute('SELECT table_name,operation FROM read_mutation_events WHERE sequence>?',(last,)).fetchall()
            self.assertEqual(Counter(tuple(row) for row in events),{('sources','UPDATE'):1,('source_revisions','INSERT'):1,('outbox','INSERT'):1,('operations','INSERT'):1})
        self.assertEqual(f.reader.db.total_changes,0)

    def test_native_rollback_and_readonly_boundary_hold(self):
        f=self.f;before=self.snapshot(f.store.db)
        try:
            with f.store.transaction():
                f.store.record_source(f.owner,f.scope,system='synthetic',external_id='root',content='Rolled back synthetic evidence',expected_revision=1,operation_id='rollback')
                raise RuntimeError('Synthetic rollback')
        except RuntimeError:pass
        self.assertEqual(self.snapshot(f.store.db),before)
        with f.reader.transaction(read_only=True),self.assertRaises(sqlite3.OperationalError):f.reader.db.execute("INSERT INTO read_mutation_events(table_name,operation) VALUES ('sources','UPDATE')")
        self.assertEqual(f.reader.db.total_changes,0)
