import tempfile
import threading
import unittest
from pathlib import Path

from seraph_platform import HermesInstances, PlatformStore, Session
from seraph_platform.plugin_worker import NativePluginWorker
from seraph_platform.plugins import PluginRegistry


class MultiInstanceE2ETests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / 'platform.db'
        self.store = PlatformStore(self.path)
        self.addCleanup(self.store.close)
        self.addCleanup(self.temp.cleanup)
        boot = self.store.bootstrap('fixture', 'owner')
        self.admin = Session(boot['principal_id'])
        self.scope = self.store.create_scope(self.admin, 'shared')
        self.principal = self.admin.principal_id
        self.worker_session = Session(self.principal)
        self.store.set_grants(self.admin, self.principal, self.scope, ['read', 'write', 'work'])
        registry = PluginRegistry(self.store)
        registry.configure(self.admin, self.scope, plugin_id='hermes', enabled=True,
                           grants=['files.read', 'files.write'],
                           config={'profile_id': 'fixture', 'home': self.temp.name},
                           expected_revision=0, reason='E2E fixture', operation_id='hermes-e2e')
        self.instances = HermesInstances(self.store)
        self.a = self.instances.register(self.admin, self.scope, profile_id='a', home=self.temp.name,
                                         principal_id=self.principal, namespace='a', operation_id='instance-a')
        self.b = self.instances.register(self.admin, self.scope, profile_id='b', home=self.temp.name,
                                         principal_id=self.principal, namespace='b', operation_id='instance-b')
        source = self.store.record_source(self.admin, self.scope, system='fixture', external_id='e2e',
                                          content='fixture', operation_id='e2e-source')
        for instance, suffix in ((self.a, 'a'), (self.b, 'b')):
            self.store.db.execute(
                '''INSERT INTO plugin_documents
                   (id,scope_id,plugin_id,profile_id,relative_path,note_id,source_id,revision,cache_id,instance_id)
                   VALUES (?,?,?,?,?,?,?,?,?,?)''',
                ('doc-' + suffix, self.scope, 'hermes', instance['profile_id'], 'SOUL.md',
                 'note-' + suffix, source['source_id'], 1, None, instance['id']))

    def test_two_workers_page_separate_documents_and_cursors(self):
        worker_a = NativePluginWorker(self.store, resolver=lambda _: None, instance_id=self.a['id'])
        worker_b = NativePluginWorker(self.store, resolver=lambda _: None, instance_id=self.b['id'])
        self.assertEqual(worker_a._page(self.worker_session, self.scope, 'plugin_documents', 'document_cursor', 10), ['doc-a'])
        self.assertEqual(worker_b._page(self.worker_session, self.scope, 'plugin_documents', 'document_cursor', 10), ['doc-b'])
        self.assertEqual(self.instances.state_get(self.worker_session, self.scope, instance_id=self.a['id'],
                                                  plugin_id='trilium', key='document_cursor'), '')
        self.assertEqual(self.instances.state_get(self.worker_session, self.scope, instance_id=self.b['id'],
                                                  plugin_id='trilium', key='document_cursor'), '')

    def test_concurrent_runtime_writes_remain_instance_scoped(self):
        other = PlatformStore(self.path)
        self.addCleanup(other.close)
        barrier = threading.Barrier(2)
        errors = []

        def write(store, instance_id, value):
            try:
                worker = NativePluginWorker(store, resolver=lambda _: None, instance_id=instance_id)
                barrier.wait(timeout=5)
                for _ in range(8):
                    worker._save(self.worker_session, self.scope, 'lock_probe', value)
            except Exception as error:  # captured for the assertion below
                errors.append(error)

        left = threading.Thread(target=write, args=(self.store, self.a['id'], 'A'))
        right = threading.Thread(target=write, args=(other, self.b['id'], 'B'))
        left.start(); right.start(); left.join(timeout=20); right.join(timeout=20)
        self.assertFalse(left.is_alive() or right.is_alive())
        self.assertEqual(errors, [])
        rows = self.store.db.execute(
            'SELECT instance_id,value_json FROM hermes_instance_runtime_state WHERE scope_id=? AND key=? ORDER BY instance_id',
            (self.scope, 'lock_probe')).fetchall()
        self.assertEqual({row['instance_id']: row['value_json'] for row in rows},
                         {self.a['id']: '"A"', self.b['id']: '"B"'})

    def test_transport_failure_is_requeued_only_for_the_same_instance(self):
        worker_a = NativePluginWorker(self.store, resolver=lambda _: None, instance_id=self.a['id'])
        worker_b = NativePluginWorker(self.store, resolver=lambda _: None, instance_id=self.b['id'])
        worker_a._retry_priority(self.worker_session, self.scope, 'document', 'doc-a', 'TRILIUM_REMOTE_ERROR')
        worker_b._retry_priority(self.worker_session, self.scope, 'document', 'doc-b', 'TRILIUM_REMOTE_ERROR')
        self.assertEqual(worker_a._state(self.worker_session, self.scope, 'document_pending', []), ['doc-a'])
        self.assertEqual(worker_b._state(self.worker_session, self.scope, 'document_pending', []), ['doc-b'])


if __name__ == '__main__':
    unittest.main()
