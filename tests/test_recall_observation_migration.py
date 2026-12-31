"""Synthetic v101 upgrade safety for metadata-only query observations."""
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
import sqlite3
import tempfile
import unittest

from seraph_platform import PlatformStore, PlatformError
from seraph_platform.recall_observation_schema import TABLES, expected_objects
from test_schema_fixture import assert_current_schema, without_recall_observation_schema


class RecallObservationMigrationTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/'fixture.db'
        with closing(PlatformStore(self.path)) as store:
            assert_current_schema(self,store)
        with closing(sqlite3.connect(self.path)) as db:
            without_recall_observation_schema(db)
            db.execute("UPDATE platform_meta SET value='101' WHERE key='schema_version'")
            db.execute("INSERT INTO workspaces VALUES ('synthetic','Synthetic')")
            db.execute("INSERT INTO principals(id,workspace_id,name,admin) VALUES ('owner','synthetic','Synthetic',1)")
            db.execute("INSERT INTO scopes VALUES ('scope','synthetic','Synthetic')")
            db.execute('''INSERT INTO jobs (id,scope_id,kind,dedupe_key,input_digest,payload_json,
                input_versions_json,state,attempts,max_attempts,run_after,created_at,updated_at)
                VALUES ('retained','scope','unrelated','retained','synthetic','{}','[]','queued',0,3,0,1,1)''')
            db.commit()
            self.jobs=list(db.execute('SELECT * FROM jobs'))

    def test_upgrade_preserves_old_rows_does_not_backfill_queries_and_reopens(self):
        for _ in range(2):
            with closing(PlatformStore(self.path)) as store:
                assert_current_schema(self,store)
                self.assertEqual([tuple(row) for row in store.db.execute('SELECT * FROM jobs')],self.jobs)
                for table in TABLES:self.assertEqual(store.db.execute('SELECT count(*) FROM '+table).fetchone()[0],0)
                self.assertEqual(store.db.execute('PRAGMA integrity_check').fetchone()[0],'ok')
                self.assertEqual(store.db.execute('PRAGMA foreign_key_check').fetchall(),[])

    def test_interruption_rolls_back_rows_schema_and_digest_together(self):
        with closing(sqlite3.connect(self.path)) as db:before=list(db.iterdump())
        original=Path.read_text
        def broken(path,*args,**kw):
            value=original(path,*args,**kw)
            return value+'\nCREATE TABLE incomplete_observation(' if path.name=='migration_v102.sql' else value
        with patch.object(Path,'read_text',broken),self.assertRaises(PlatformError):PlatformStore(self.path)
        with closing(sqlite3.connect(self.path)) as db:self.assertEqual(list(db.iterdump()),before)
        with closing(PlatformStore(self.path)) as store:assert_current_schema(self,store)

    def test_changed_or_missing_object_fails_closed_without_repair(self):
        with closing(PlatformStore(self.path)):pass
        for name,sql in expected_objects().items():
            if not sql or sql.startswith('CREATE TABLE'):continue
            candidate=Path(self.tmp.name)/(name+'.db')
            with closing(sqlite3.connect(self.path)) as source,closing(sqlite3.connect(candidate)) as db:
                source.backup(db)
                kind='TRIGGER' if sql.startswith('CREATE TRIGGER') else 'INDEX'
                db.execute('DROP '+kind+' "'+name+'"');db.commit();before=list(db.iterdump())
            with self.assertRaises(PlatformError) as error:PlatformStore(candidate)
            self.assertEqual(error.exception.code,'SCHEMA_VERSION')
            with closing(sqlite3.connect(candidate)) as db:self.assertEqual(list(db.iterdump()),before)

    def test_reverse_fixture_refuses_nonempty_observations(self):
        with closing(PlatformStore(self.path)) as store:
            store.db.execute('''INSERT INTO recall_observation_runs VALUES
                ('run','scope','owner',NULL,'online',NULL,NULL,1,'L2',1000,'synthetic','workbench')''')
        with closing(sqlite3.connect(self.path)) as db:
            with self.assertRaisesRegex(RuntimeError,'Never remove nonempty recall observation history'):
                without_recall_observation_schema(db)
            self.assertEqual(db.execute('SELECT count(*) FROM recall_observation_runs').fetchone()[0],1)
