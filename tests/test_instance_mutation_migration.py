"""v100 ordinary mutation tracking and historical fixture safety."""
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
import sqlite3
import tempfile
import unittest

from seraph_platform import PlatformStore, PlatformError
from test_schema_fixture import (INSTANCE_TABLES, INSTANCE_MUTATION_OBJECTS,
                                 without_instance_mutation_schema, without_instance_schema,
                                 without_extraction_event_schema, assert_current_schema)


ROWS = {
    'hermes_instances': ('id,scope_id,profile_id,home,principal_id,namespace,status,revision,created_at,updated_at',
                         ('instance','scope','profile','/synthetic','principal','synthetic','active',1,1.,1.)),
    'hermes_instance_runtime_state': ('scope_id,instance_id,plugin_id,key,value_json,revision,updated_at',
                                      ('scope','instance','plugin','key','{}',1,1.)),
    'hermes_instance_events': ('id,scope_id,instance_id,kind,payload_json,operation_id,created_at',
                               ('event','scope','instance','synthetic','{}','event-op',1.)),
    'hermes_memory_projections': ('id,scope_id,instance_id,cache_id,relative_path,cache_revision,file_hash,state,revision,updated_at',
                                  ('projection','scope','instance','cache','memory.md',1,'hash','bound',1,1.)),
    'hermes_instance_revisions': ('instance_id,revision,config_json,reason,principal_id,operation_id,created_at',
                                  ('instance',1,'{}','synthetic','principal','revision-op',1.)),
    'hermes_instance_migrations': ('id,scope_id,profile_id,home,namespace,instance_id,plan_digest,state,document_snapshot_json,attempt_ids_json,runtime_snapshot_json,principal_id,operation_id,reason,created_at',
                                   ('migration','scope','profile','/synthetic','synthetic','instance','hash','applied','[]','[]','{}','principal','migration-op','synthetic',1.)),
}


class InstanceMutationMigrationTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/'platform.db'
        with closing(PlatformStore(self.path)) as store:
            assert_current_schema(self,store)
        self.old=Path(self.tmp.name)/'v99.db'
        with closing(sqlite3.connect(self.path)) as source,closing(sqlite3.connect(self.old)) as db:
            source.backup(db);without_instance_mutation_schema(db)
            db.execute("UPDATE platform_meta SET value='99' WHERE key='schema_version'")
            db.commit()

    def test_v99_upgrade_is_idempotent_and_tracks_each_table_and_operation(self):
        with closing(PlatformStore(self.old)) as store:
            assert_current_schema(self,store)
            self.assertEqual({r[0] for r in store.db.execute("SELECT name FROM sqlite_master WHERE type='trigger' AND name LIKE 'read_mutation_track_hermes_%'")},INSTANCE_MUTATION_OBJECTS)
            with store.transaction():
                store.db.execute('PRAGMA defer_foreign_keys=ON')
                for table in INSTANCE_TABLES:
                    columns,values=ROWS[table]
                    store.db.execute('INSERT INTO '+table+' ('+columns+') VALUES ('+','.join('?' for _ in values)+')',values)
                for table in reversed(INSTANCE_TABLES):
                    column=ROWS[table][0].split(',')[0]
                    store.db.execute('UPDATE '+table+' SET '+column+'='+column)
                    store.db.execute('DELETE FROM '+table)
            events=[tuple(r) for r in store.db.execute("SELECT table_name,operation FROM read_mutation_events WHERE table_name LIKE 'hermes_%' ORDER BY sequence")]
            self.assertEqual(events,[(table,'INSERT') for table in INSTANCE_TABLES]+
                             [(table,operation) for table in reversed(INSTANCE_TABLES) for operation in ('UPDATE','DELETE')])
            self.assertEqual(store.db.execute('PRAGMA foreign_key_check').fetchall(),[])
        with closing(PlatformStore(self.old)) as reopened:assert_current_schema(self,reopened)

    def test_interrupted_upgrade_rolls_back_schema_version_digest_and_rows(self):
        with closing(sqlite3.connect(self.old)) as db:before=list(db.iterdump())
        native=Path.read_text
        def broken(path,*args,**kwargs):
            text=native(path,*args,**kwargs)
            return text+'\nCREATE TABLE incomplete_mutation(' if path.name=='migration_v100.sql' else text
        with patch.object(Path,'read_text',broken),self.assertRaises(PlatformError) as error:
            PlatformStore(self.old)
        self.assertIn('Incomplete migration statement',str(error.exception))
        with closing(sqlite3.connect(self.old)) as db:self.assertEqual(list(db.iterdump()),before)

    def test_interrupted_v101_upgrade_rolls_back_all_migrations(self):
        with closing(sqlite3.connect(self.old)) as db:before=list(db.iterdump())
        native=Path.read_text
        def broken(path,*args,**kwargs):
            text=native(path,*args,**kwargs)
            return text+'\nCREATE TABLE incomplete_extraction_event(' if path.name=='migration_v101.sql' else text
        with patch.object(Path,'read_text',broken),self.assertRaises(PlatformError):
            PlatformStore(self.old)
        with closing(sqlite3.connect(self.old)) as db:self.assertEqual(list(db.iterdump()),before)
        with closing(PlatformStore(self.old)) as upgraded:assert_current_schema(self,upgraded)

    def test_populated_v100_job_is_not_backfilled_and_future_transitions_are_recorded(self):
        with closing(sqlite3.connect(self.path)) as db:
            without_extraction_event_schema(db)
            db.execute("UPDATE platform_meta SET value='100' WHERE key='schema_version'")
            db.execute("INSERT INTO workspaces (id,name) VALUES ('synthetic-workspace','Synthetic')")
            db.execute("INSERT INTO scopes (id,workspace_id,name) VALUES ('synthetic-scope','synthetic-workspace','Synthetic')")
            db.execute("""INSERT INTO jobs (id,scope_id,kind,dedupe_key,input_digest,payload_json,
                input_versions_json,state,attempts,max_attempts,run_after,created_at,updated_at)
                VALUES ('old-job','synthetic-scope','knowledge.extract','old-key','digest','{}','[]',
                        'failed',1,3,0,1,2)""")
            db.commit()
        with closing(PlatformStore(self.path)) as store:
            self.assertEqual(store.db.execute('SELECT count(*) FROM extraction_job_events').fetchone()[0],0)
            store.db.execute("UPDATE jobs SET state='queued',updated_at=3 WHERE id='old-job'")
            self.assertEqual([tuple(r) for r in store.db.execute('SELECT event,attempt,at FROM extraction_job_events')],
                             [('queued',1,3.0)])
            self.assertEqual(store.db.execute('SELECT state FROM jobs WHERE id=\'old-job\'').fetchone()[0],'queued')

    def test_legacy_v100_digest_upgrades_when_tracking_is_exact(self):
        legacy_digest = 'eca68584c837db1bb8964e84caed970942e89414263fa9aa80f972ea5dae24e0'
        with closing(sqlite3.connect(self.path)) as db:
            without_extraction_event_schema(db)
            db.execute("UPDATE platform_meta SET value='100' WHERE key='schema_version'")
            db.execute("UPDATE platform_meta SET value=? WHERE key='migration_100_digest'", (legacy_digest,))
            db.commit()
        with closing(PlatformStore(self.path)) as store:
            self.assertEqual(store.db.execute("SELECT value FROM platform_meta WHERE key='schema_version'").fetchone()[0], PlatformStore.SCHEMA_VERSION)
            self.assertEqual(store.db.execute("SELECT value FROM platform_meta WHERE key='migration_100_digest'").fetchone()[0], legacy_digest)
            self.assertEqual({r[0] for r in store.db.execute("SELECT name FROM sqlite_master WHERE type='trigger' AND name LIKE 'read_mutation_track_hermes_%'")}, INSTANCE_MUTATION_OBJECTS)
        with closing(PlatformStore(self.path)) as reopened:
            self.assertEqual(reopened.db.execute("SELECT value FROM platform_meta WHERE key='schema_version'").fetchone()[0], PlatformStore.SCHEMA_VERSION)

    def test_legacy_v100_digest_rejects_missing_trigger_and_rolls_back(self):
        with closing(sqlite3.connect(self.path)) as db:
            without_extraction_event_schema(db)
            db.execute("UPDATE platform_meta SET value='100' WHERE key='schema_version'")
            db.execute("UPDATE platform_meta SET value=? WHERE key='migration_100_digest'", ('eca68584c837db1bb8964e84caed970942e89414263fa9aa80f972ea5dae24e0',))
            db.execute('DROP TRIGGER read_mutation_track_hermes_instances_insert')
            db.commit()
            before = list(db.iterdump())
        with self.assertRaises(PlatformError) as error:
            PlatformStore(self.path)
        self.assertEqual(error.exception.code, 'SCHEMA_VERSION')
        self.assertIn('mutation tracking', str(error.exception))
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(list(db.iterdump()), before)

    def test_legacy_v100_digest_does_not_allow_a_modified_migration_file(self):
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("UPDATE platform_meta SET value=? WHERE key='migration_100_digest'", ('eca68584c837db1bb8964e84caed970942e89414263fa9aa80f972ea5dae24e0',))
            db.commit()
            before = list(db.iterdump())
        native = Path.read_text
        def modified(path, *args, **kwargs):
            text = native(path, *args, **kwargs)
            return text + '\n-- modified' if path.name == 'migration_v100.sql' else text
        with patch.object(Path, 'read_text', modified), self.assertRaises(PlatformError) as error:
            PlatformStore(self.path)
        self.assertEqual(error.exception.code, 'SCHEMA_VERSION')
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(list(db.iterdump()), before)

    def test_unknown_v100_digest_remains_rejected(self):
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("UPDATE platform_meta SET value=? WHERE key='migration_100_digest'", ('0' * 64,))
            db.commit()
            before = list(db.iterdump())
        with self.assertRaises(PlatformError) as error:
            PlatformStore(self.path)
        self.assertEqual(error.exception.code, 'SCHEMA_VERSION')
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(list(db.iterdump()), before)

    def test_missing_or_tampered_trigger_refuses_reopen(self):
        with closing(sqlite3.connect(self.path)) as db:
            db.execute('DROP TRIGGER read_mutation_track_hermes_instances_insert');db.commit()
            before=list(db.iterdump())
        with self.assertRaises(PlatformError) as error:PlatformStore(self.path)
        self.assertEqual(error.exception.code,'SCHEMA_VERSION')
        with closing(sqlite3.connect(self.path)) as db:self.assertEqual(list(db.iterdump()),before)

    def test_extraction_event_objects_are_verified_without_repair(self):
        from seraph_platform.extraction_event_schema import expected_objects
        for name, sql in expected_objects().items():
            if name == 'extraction_job_events':
                continue  # Removing the table also removes its attached objects.
            for tamper in (False, True):
                with self.subTest(name=name, tamper=tamper):
                    path = Path(self.tmp.name)/(name+str(tamper)+'.db')
                    with closing(sqlite3.connect(self.path)) as source, closing(sqlite3.connect(path)) as db:
                        source.backup(db)
                        kind = 'INDEX' if name == 'extraction_job_events_job' else 'TRIGGER'
                        db.execute('DROP '+kind+' "'+name+'"')
                        if tamper:
                            if kind == 'INDEX':
                                db.execute('CREATE INDEX '+name+' ON extraction_job_events(job_id)')
                            else:
                                db.execute('CREATE TRIGGER "'+name+'" AFTER INSERT ON jobs BEGIN SELECT 1; END')
                        db.commit()
                        before = list(db.iterdump())
                    with self.assertRaises(PlatformError) as error:
                        PlatformStore(path)
                    self.assertEqual(error.exception.code, 'SCHEMA_VERSION')
                    with closing(sqlite3.connect(path)) as db:
                        self.assertEqual(list(db.iterdump()), before)

    def test_historical_reverse_refuses_nonempty_instance_history(self):
        with closing(sqlite3.connect(self.path)) as db:
            columns,values=ROWS['hermes_instances']
            db.execute('INSERT INTO hermes_instances ('+columns+') VALUES ('+','.join('?' for _ in values)+')',values)
            db.commit()
            with self.assertRaisesRegex(RuntimeError,'Never remove nonempty Hermes instance history'):
                without_instance_schema(db)
            db.rollback()
            self.assertEqual(db.execute('SELECT count(*) FROM hermes_instances').fetchone()[0],1)
