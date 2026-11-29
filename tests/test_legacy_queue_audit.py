"""Unfinished old API queue work must not disappear behind a green import."""
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from seraph_platform import PlatformError,PlatformStore,Session
from seraph_platform.importer import read_legacy_sqlite,OfflineImporter
from seraph_platform.legacy_queue_audit import read_queue_audit

ROOT=Path(__file__).resolve().parents[1]


class QueueAuditTests(unittest.TestCase):
    def setUp(self):
        scratch=ROOT/'artifacts/queue-audit-tests';scratch.mkdir(parents=True,exist_ok=True)
        self.temp=tempfile.TemporaryDirectory(dir=scratch);self.addCleanup(self.temp.cleanup)
        self.source=Path(self.temp.name)/'legacy.db'
        with closing(sqlite3.connect(self.source)) as db,db:
            db.executescript('CREATE TABLE facts(fact_id INTEGER PRIMARY KEY,content TEXT);'
                'CREATE TABLE entities(entity_id INTEGER PRIMARY KEY,name TEXT,entity_type TEXT);'
                'CREATE TABLE pending_extractions(id INTEGER PRIMARY KEY,note_id TEXT,content TEXT,status TEXT,retries INTEGER);')
            db.execute("INSERT INTO facts VALUES (1,'Original fact')")
            db.execute("INSERT INTO entities VALUES (1,'Host','host')")
            db.execute("INSERT INTO pending_extractions VALUES (1,'note','synthetic-private-queue-content','done',2)")

    def update(self,status,retries=2):
        with closing(sqlite3.connect(self.source)) as db,db:
            db.execute('UPDATE pending_extractions SET status=?,retries=?',(status,retries))

    def cli(self,*args):
        site=os.environ.get('SERAPH_PLATFORM_TEST_SITE',str(ROOT))
        runner=('import sys;from pathlib import Path;site=Path(sys.argv.pop(1)).resolve();'
                'sys.path.insert(0,str(site));import seraph_platform;'
                'assert Path(seraph_platform.__file__).resolve().is_relative_to(site);'
                'from seraph_platform.cli import main;raise SystemExit(main())')
        return subprocess.run([sys.executable,'-I','-c',runner,site,*args],cwd=self.temp.name,
                              capture_output=True,text=True,timeout=30)

    def test_drained_queue_is_read_only_and_does_not_change_domain_export_identity(self):
        before=hashlib.sha256(self.source.read_bytes()).hexdigest()
        report=read_queue_audit(self.source)
        self.assertTrue(report['drained']);self.assertEqual(report['states']['done'],1)
        self.assertEqual(report['max_recorded_failures'],2)
        self.assertFalse(report['history_imported_as_jobs']);self.assertFalse(report['ready_for_cutover'])
        data=read_legacy_sqlite(self.source)
        self.assertNotIn('pending_extractions',data)
        self.assertEqual(data['facts'][0]['content'],'Original fact')
        self.assertEqual(hashlib.sha256(self.source.read_bytes()).hexdigest(),before)
        self.assertNotIn('synthetic-private-queue-content',json.dumps(report))

    def test_each_unfinished_state_blocks_without_retrying_or_mutating_source(self):
        for state in ('pending','processing','failed'):
            self.update(state)
            before=self.source.read_bytes()
            report=read_queue_audit(self.source)
            self.assertFalse(report['drained']);self.assertEqual(report['states'][state],1)
            with self.assertRaises(PlatformError) as error:read_legacy_sqlite(self.source)
            self.assertEqual(error.exception.code,'IMPORT_QUEUE_NOT_DRAINED')
            self.assertEqual(self.source.read_bytes(),before)

    def test_cli_reports_counts_and_import_refuses_before_creating_target(self):
        self.update('processing')
        audit=self.cli('queue-audit','--legacy-db',str(self.source))
        self.assertEqual(audit.returncode,0,audit.stderr)
        self.assertEqual(json.loads(audit.stdout)['states']['processing'],1)
        missing=Path(self.temp.name)/'must-not-create.db'
        result=self.cli('import','--legacy-db',str(self.source),'--instance','fixture','--database',str(missing),
                        '--principal','unused','--scope','unused')
        self.assertEqual(result.returncode,2)
        self.assertEqual(json.loads(result.stderr)['code'],'IMPORT_QUEUE_NOT_DRAINED')
        self.assertFalse(missing.exists())
        self.assertNotIn('synthetic-private-queue-content',result.stdout+result.stderr+audit.stdout)

    def test_json_export_cannot_bypass_the_same_gate(self):
        store=PlatformStore(Path(self.temp.name)/'target.db')
        try:
            owner=Session(store.bootstrap('Fixture','Owner')['principal_id']);scope=store.create_scope(owner,'Import')
            changes=store.db.total_changes
            with self.assertRaises(PlatformError) as error:
                OfflineImporter(store).import_data(owner,scope,instance_id='fixture',data={
                    'facts':[],'entities':[],'pending_extractions':[{'status':'pending','retries':0}]})
            self.assertEqual(error.exception.code,'IMPORT_QUEUE_NOT_DRAINED')
            self.assertEqual(changes,store.db.total_changes)
        finally:store.close()

    def test_malformed_status_or_retry_count_is_not_assumed_done(self):
        for state,retries in (('unknown-sensitive-status',0),('done',None),('done',-1),('done','bad-count')):
            self.update(state,retries)
            with self.assertRaises(PlatformError) as error:read_queue_audit(self.source)
            self.assertEqual(error.exception.code,'IMPORT_QUEUE_FORMAT')
            self.assertNotIn(state,str(error.exception))

    def test_absent_queue_is_explicit_and_missing_input_is_not_created(self):
        with closing(sqlite3.connect(self.source)) as db,db:db.execute('DROP TABLE pending_extractions')
        report=read_queue_audit(self.source)
        self.assertFalse(report['table_present']);self.assertEqual(report['rows'],0)
        self.assertTrue(report['drained'])
        missing=Path(self.temp.name)/'missing.db'
        with self.assertRaises(PlatformError):read_queue_audit(missing)
        self.assertFalse(missing.exists())
