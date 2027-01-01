"""Contention regressions use disposable WAL databases and no model network."""
import contextlib
import io
import sqlite3
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from seraph_platform.core import PlatformStore, Session
from seraph_platform.models import ModelConfiguration
from seraph_platform.skills import SkillRegistry


class RuntimeContentionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / 'platform.db'
        self.store = PlatformStore(self.path)
        self.addCleanup(self.store.close)
        self.session = Session(self.store.bootstrap('fixture', 'owner')['principal_id'])
        self.scope = self.store.create_scope(self.session, 'fixture')
        self.writer = sqlite3.connect(self.path, isolation_level=None, check_same_thread=False)
        self.addCleanup(self.writer.close)
        self.store.db.execute('PRAGMA busy_timeout=30')

    def test_preflight_reads_do_not_compete_with_a_writer(self):
        self.writer.execute('BEGIN IMMEDIATE')
        try:
            self.assertEqual(ModelConfiguration(self.store).get(self.session, self.scope)['revision'], 0)
            self.assertEqual(SkillRegistry(self.store).get(self.session, self.scope, 'memory.verify')['state'], 'builtin')
            self.assertTrue(SkillRegistry(self.store).list(self.session, self.scope)['items'])
            self.assertTrue(self.writer.in_transaction)
            self.assertFalse(self.store.db.in_transaction)
        finally:
            self.writer.rollback()

    def test_authenticated_http_preflight_under_write_contention(self):
        import hashlib
        import json
        import urllib.request
        from seraph_platform.service import Credential, ToolService, local_server
        token = 'synthetic-contention-token-' + 'x' * 32
        credential = Credential(hashlib.sha256(token.encode()).hexdigest(), self.session.principal_id,
                                frozenset({self.scope}), time.time()+60)
        server = local_server(ToolService(self.store, [credential]))
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        self.writer.execute('BEGIN IMMEDIATE')
        try:
            for name, arguments in [('model_configuration_get', {}),
                                    ('skill_get', {'skill_id': 'memory.verify', 'skill_revision': 0})]:
                body = json.dumps({'name': name, 'arguments': {'scope_id': self.scope, **arguments}}).encode()
                request = urllib.request.Request('http://127.0.0.1:%d/v1/tools/call' % server.server_port,
                    data=body, headers={'Authorization': 'Bearer '+token, 'Content-Type': 'application/json'})
                with urllib.request.urlopen(request, timeout=2) as response:
                    self.assertEqual(response.status, 200)
                    self.assertIn('result', json.load(response))
        finally:
            self.writer.rollback()
            server.shutdown()
            thread.join()
            server.server_close()

    def test_explicit_timeout_covers_startup_and_transaction_admission(self):
        self.writer.execute('BEGIN IMMEDIATE')
        release = threading.Event()
        def unlock():
            release.wait(.15)
            self.writer.rollback()
        thread = threading.Thread(target=unlock)
        thread.start()
        opened = None
        try:
            opened = PlatformStore(self.path, timeout=1)
            self.assertEqual(opened.db.execute('PRAGMA busy_timeout').fetchone()[0], 1000)
            self.writer.execute('BEGIN IMMEDIATE')
            thread.join()
            release.clear()
            thread = threading.Thread(target=unlock)
            thread.start()
            calls = []
            with opened.transaction():
                calls.append('entered')
                opened.db.execute("INSERT INTO platform_meta VALUES ('contention_fixture','one')")
            self.assertEqual(calls, ['entered'])
            self.assertEqual(opened.db.execute("SELECT value FROM platform_meta WHERE key='contention_fixture'").fetchone()[0], 'one')
        finally:
            release.set()
            thread.join()
            if opened is not None:
                opened.close()

    def test_timeout_never_replays_a_transaction_body(self):
        self.writer.execute('BEGIN IMMEDIATE')
        self.store.db.execute('PRAGMA busy_timeout=30')
        entered = []
        try:
            with self.assertRaises(sqlite3.OperationalError):
                with self.store.transaction():
                    entered.append(True)
            self.assertEqual(entered, [])
            self.assertFalse(self.store.db.in_transaction)
        finally:
            self.writer.rollback()
        with self.store.transaction():
            entered.append(True)
        self.assertEqual(entered, [True])

    def test_worker_cli_applies_batch_and_open_timeout(self):
        from seraph_platform import worker
        instances = []
        def open_store(path, **options):
            instances.append(options)
            return PlatformStore(path, **options)
        class StubWorker:
            def __init__(self, *args, **kwargs):
                pass
            def step(self, session, scope, *, limit):
                self.limit = limit
                calls.append(limit)
                return {'state': 'stepped'}
        calls = []
        with patch('seraph_platform.core.PlatformStore', side_effect=open_store), \
             patch.object(worker, 'PipelineWorker', StubWorker), contextlib.redirect_stdout(io.StringIO()):
            result = worker.main(['--database', str(self.path), '--principal', self.session.principal_id,
                                  '--scope', self.scope, '--once', '--batch-size', '7', '--database-timeout', '1'])
        self.assertEqual(result, 0)
        self.assertEqual(calls, [7])
        self.assertEqual(instances, [{'timeout': 1.0}])


if __name__ == '__main__':
    unittest.main()
