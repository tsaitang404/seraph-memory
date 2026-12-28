import tempfile
import unittest
from pathlib import Path
from seraph_platform import PlatformStore, Session, PlatformError, HermesInstances
from seraph_platform.plugin_worker import NativePluginWorker
from test_schema_fixture import without_instance_mutation_schema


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

    def test_schema_98_upgrade_backfills_instance_config_history(self):
        instance = self.instances.register(self.admin, self.scope, profile_id='upgrade', home='/srv/upgrade',
                                           principal_id=self.principal, namespace='upgrade', operation_id='upgrade-register')
        path = Path(self.temp.name) / 'schema97.db'
        import sqlite3
        with sqlite3.connect(path) as old:
            self.store.db.backup(old)
            without_instance_mutation_schema(old)
            old.execute('DROP TABLE hermes_instance_revisions')
            old.execute('DROP TABLE hermes_instance_migrations')
            old.execute("DELETE FROM platform_meta WHERE key LIKE 'migration_' || '98' || '_digest' OR key LIKE 'migration_' || '99' || '_digest'")
            old.execute("UPDATE platform_meta SET value='97' WHERE key='schema_version'")
            old.commit()
        upgraded = PlatformStore(path)
        self.addCleanup(upgraded.close)
        config = HermesInstances(upgraded).config_get(self.worker, self.scope, instance_id=instance['id'])
        self.assertEqual(config['revision'], 1)
        self.assertEqual(config['config']['home'], '/srv/upgrade')

    def test_instance_config_is_versioned_and_rejects_credential_values(self):
        instance = self.instances.register(self.admin, self.scope, profile_id='cfg', home='/srv/cfg',
                                           principal_id=self.principal, namespace='cfg', operation_id='config-register')
        initial = self.instances.config_get(self.worker, self.scope, instance_id=instance['id'])
        self.assertEqual(initial['revision'], 1)
        updated = self.instances.config_update(
            self.admin, self.scope, instance_id=instance['id'], expected_revision=1,
            config={'soul_path': 'profile/SOUL.md', 'tool_grants': ['memory.read.shared']},
            reason='Configure synthetic instance', operation_id='config-update')
        self.assertEqual(updated['revision'], 2)
        self.assertEqual(self.instances.config_get(self.worker, self.scope, instance_id=instance['id'])['config']['soul_path'],
                         'profile/SOUL.md')
        runtime = self.instances.runtime_config(self.worker, self.scope, instance_id=instance['id'])
        self.assertEqual(runtime['skills_path'], 'skills')
        self.assertEqual(self.instances.list(self.worker, self.scope)['items'][0]['id'], instance['id'])
        with self.assertRaises(PlatformError) as error:
            self.instances.config_update(
                self.admin, self.scope, instance_id=instance['id'], expected_revision=2,
                config={'model_config': {'api_key': 'synthetic-secret'}},
                reason='Reject synthetic secret', operation_id='config-secret')
        self.assertEqual(error.exception.code, 'CREDENTIAL_CONTENT')

    def test_instance_worker_state_does_not_fall_back_to_legacy_shared_state(self):
        instance = self.instances.register(self.admin, self.scope, profile_id='worker', home='/srv/worker',
                                           principal_id=self.principal, namespace='worker', operation_id='worker-register')
        self.store.db.execute('INSERT INTO plugin_runtime_state VALUES (?,?,?,?)',
                              (self.scope, 'trilium', 'document_cursor', 'legacy-value'))
        worker = NativePluginWorker(self.store, resolver=lambda _: None, instance_id=instance['id'])
        self.assertIsNone(worker._state(self.worker, self.scope, 'document_cursor', None))
        worker._save(self.worker, self.scope, 'document_cursor', 'instance-value')
        self.assertEqual(worker._state(self.worker, self.scope, 'document_cursor', None), 'instance-value')
        self.assertEqual(self.store.db.execute(
            'SELECT value_json FROM plugin_runtime_state WHERE scope_id=? AND plugin_id=? AND key=?',
            (self.scope, 'trilium', 'document_cursor')).fetchone()[0], 'legacy-value')

    def test_instance_local_soul_and_skills_are_loaded_from_bound_home(self):
        from contextlib import contextmanager
        from seraph_platform.config_sync import HermesFiles
        @contextmanager
        def lock(_path):
            yield
        home_a = Path(self.temp.name) / 'home-a'
        home_a.mkdir(mode=0o700)
        (home_a / 'skills' / 'local').mkdir(mode=0o700, parents=True)
        (home_a / 'SOUL.md').write_text('instance A soul', encoding='utf-8')
        (home_a / 'skills' / 'local' / 'SKILL.md').write_text('instance A skill', encoding='utf-8')
        instance = self.instances.register(self.admin, self.scope, profile_id='local-a', home=str(home_a),
                                           principal_id=self.principal, namespace='local-a', operation_id='local-register')
        self.instances.config_update(self.admin, self.scope, instance_id=instance['id'], expected_revision=1,
                                     config={'tool_grants': ['memory.read.shared'], 'model_config': {'model': 'fixture-model'}},
                                     reason='Configure local fixture', operation_id='local-config')
        files = HermesFiles(home_a, lock=lock)
        loaded = self.instances.load_local_files(self.worker, self.scope, instance_id=instance['id'], files=files)
        self.assertEqual(loaded['soul'], 'instance A soul')
        self.assertEqual(loaded['skills'], {'skills/local/SKILL.md': 'instance A skill'})
        self.assertEqual(loaded['tool_grants'], ['memory.read.shared'])
        self.assertEqual(loaded['model_config'], {'model': 'fixture-model'})

        (home_a / 'skills' / 'local' / 'secret').mkdir(mode=0o700)
        (home_a / 'skills' / 'local' / 'secret' / 'SKILL.md').write_text('API_KEY=synthetic-secret', encoding='utf-8')
        with self.assertRaises(PlatformError) as error:
            self.instances.load_local_files(self.worker, self.scope, instance_id=instance['id'], files=files)
        self.assertEqual(error.exception.code, 'CREDENTIAL_CONTENT')
        with self.assertRaises(PlatformError) as error:
            self.instances.config_update(self.admin, self.scope, instance_id=instance['id'], expected_revision=2,
                                         config={'skills_path': '../shared'}, reason='Reject path escape', operation_id='local-path-escape')
        self.assertEqual(error.exception.code, 'INPUT_INVALID')

    def test_scope_isolation(self):
        other = self.store.create_scope(self.admin, 'other')
        first = self.instances.register(self.admin, self.scope, profile_id='a', home='/srv/a',
                                       principal_id=self.principal, operation_id='scope-a')
        with self.assertRaises(PlatformError) as error:
            self.instances.get(self.admin, other, instance_id=first['id'])
        self.assertEqual(error.exception.code, 'HERMES_INSTANCE_NOT_FOUND')


if __name__ == '__main__':
    unittest.main()
