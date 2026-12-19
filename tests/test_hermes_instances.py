import tempfile
import unittest
from pathlib import Path
from seraph_platform import PlatformStore, Session, PlatformError, HermesInstances


class HermesInstanceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = PlatformStore(Path(self.temp.name) / 'platform.db')
        self.addCleanup(self.store.close)
        self.addCleanup(self.temp.cleanup)
        boot = self.store.bootstrap('fixture', 'owner')
        self.admin = Session(boot['principal_id'])
        self.scope = self.store.create_scope(self.admin, 'shared')
        self.principal = self.store.provision_principal(self.admin, 'Hermes A')
        self.worker = Session(self.principal)
        self.store.set_grants(self.admin, self.principal, self.scope, ['read', 'write', 'work'])
        self.instances = HermesInstances(self.store)

    def test_two_instances_have_isolated_runtime_state_and_cas(self):
        a = self.instances.register(self.admin, self.scope, profile_id='a', home='/srv/a',
                                    principal_id=self.principal, namespace='a', operation_id='register-a')
        b = self.instances.register(self.admin, self.scope, profile_id='b', home='/srv/b',
                                    principal_id=self.principal, namespace='b', operation_id='register-b')
        self.instances.state_put(self.worker, self.scope, instance_id=a['id'], plugin_id='trilium', key='cursor', value='A')
        self.instances.state_put(self.worker, self.scope, instance_id=b['id'], plugin_id='trilium', key='cursor', value='B')
        self.assertEqual(self.instances.state_get(self.worker, self.scope, instance_id=a['id'], plugin_id='trilium', key='cursor'), 'A')
        self.assertEqual(self.instances.state_get(self.worker, self.scope, instance_id=b['id'], plugin_id='trilium', key='cursor'), 'B')
        with self.assertRaises(PlatformError) as error:
            self.instances.state_put(self.worker, self.scope, instance_id=a['id'], plugin_id='trilium', key='cursor', value='C', expected_revision=0)
        self.assertEqual(error.exception.code, 'REVISION_CONFLICT')
        with self.assertRaises(PlatformError) as error:
            self.instances.active_for_worker(Session(self.admin.principal_id), self.scope, instance_id=a['id'])
        self.assertEqual(error.exception.code, 'HERMES_INSTANCE_PRINCIPAL')

    def test_register_is_idempotent_and_revision_update_is_fenced(self):
        first = self.instances.register(self.admin, self.scope, profile_id='a', home='/srv/a',
                                       principal_id=self.principal, namespace='a', operation_id='same-op')
        replay = self.instances.register(self.admin, self.scope, profile_id='a', home='/srv/a',
                                        principal_id=self.principal, namespace='a', operation_id='same-op')
        self.assertEqual(first['id'], replay['id'])
        updated = self.instances.update(self.admin, self.scope, instance_id=first['id'], expected_revision=1,
                                        status='paused', reason='pause fixture', operation_id='pause-op')
        self.assertEqual(updated['revision'], 2)
        self.assertEqual(updated['status'], 'paused')
        with self.assertRaises(PlatformError) as error:
            self.instances.update(self.admin, self.scope, instance_id=first['id'], expected_revision=1,
                                  status='active', reason='stale fixture', operation_id='stale-op')
        self.assertEqual(error.exception.code, 'REVISION_CONFLICT')

    def test_scope_isolation(self):
        other = self.store.create_scope(self.admin, 'other')
        first = self.instances.register(self.admin, self.scope, profile_id='a', home='/srv/a',
                                       principal_id=self.principal, operation_id='scope-a')
        with self.assertRaises(PlatformError) as error:
            self.instances.get(self.admin, other, instance_id=first['id'])
        self.assertEqual(error.exception.code, 'HERMES_INSTANCE_NOT_FOUND')


if __name__ == '__main__':
    unittest.main()
