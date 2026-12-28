import tempfile
import unittest
from pathlib import Path

from seraph_platform import HermesInstanceMigration, PlatformError, PlatformStore, Session
from seraph_platform.plugins import PluginRegistry


class HermesMigrationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = PlatformStore(Path(self.temp.name) / 'platform.db')
        self.addCleanup(self.store.close)
        self.addCleanup(self.temp.cleanup)
        boot = self.store.bootstrap('fixture', 'owner')
        self.admin = Session(boot['principal_id'])
        self.scope = self.store.create_scope(self.admin, 'shared')
        self.principal = self.store.provision_principal(self.admin, 'legacy-hermes')
        self.store.set_grants(self.admin, self.principal, self.scope, ['read', 'write', 'work'])
        self.home = str(Path(self.temp.name) / 'hermes')
        PluginRegistry(self.store).configure(
            self.admin, self.scope, plugin_id='hermes', enabled=True,
            grants=['files.read', 'files.write'],
            config={'profile_id': 'legacy', 'home': self.home}, expected_revision=0,
            reason='Synthetic legacy Hermes', operation_id='legacy-hermes-plugin')
        source = self.store.record_source(
            self.admin, self.scope, system='fixture', external_id='legacy-note',
            content='legacy profile', operation_id='legacy-source')
        self.store.db.execute(
            '''INSERT INTO plugin_documents
               (id,scope_id,plugin_id,profile_id,relative_path,note_id,source_id,revision,cache_id,instance_id)
               VALUES (?,?,?,?,?,?,?,?,?,NULL)''',
            ('legacy-doc', self.scope, 'hermes', 'legacy', 'SOUL.md', 'legacy-note',
             source['source_id'], 1, None))
        self.store.db.execute(
            'INSERT INTO plugin_runtime_state VALUES (?,?,?,?)',
            (self.scope, 'trilium', 'cursor', '"legacy"'))
        self.migration = HermesInstanceMigration(self.store)

    def test_preview_apply_and_rollback_preserve_legacy_evidence(self):
        preview = self.migration.preview(
            self.admin, self.scope, profile_id='legacy', home=self.home,
            principal_id=self.principal, namespace='legacy')
        self.assertEqual(len(preview['documents']), 1)
        self.assertEqual(len(preview['runtime']), 1)
        applied = self.migration.apply(
            self.admin, self.scope, profile_id='legacy', home=self.home,
            principal_id=self.principal, namespace='legacy',
            expected_plan_digest=preview['plan_digest'], reason='Adopt legacy Hermes',
            operation_id='legacy-migration-apply')
        instance_id = applied['instance_id']
        self.assertEqual(applied['state'], 'applied')
        self.assertEqual(self.store.db.execute(
            'SELECT instance_id FROM plugin_documents WHERE id=?', ('legacy-doc',)).fetchone()[0], instance_id)
        self.assertEqual(self.store.db.execute(
            'SELECT value_json FROM hermes_instance_runtime_state WHERE instance_id=?', (instance_id,)).fetchone()[0], '"legacy"')
        self.assertIsNone(self.store.db.execute(
            'SELECT instance_id FROM plugin_sync_attempts WHERE id=?', ('missing-attempt',)).fetchone())
        rolled_back = self.migration.rollback(
            self.admin, self.scope, migration_id=applied['migration_id'],
            reason='Restore legacy ownership', operation_id='legacy-migration-rollback')
        self.assertEqual(rolled_back['state'], 'rolled_back')
        self.assertIsNone(self.store.db.execute(
            'SELECT instance_id FROM plugin_documents WHERE id=?', ('legacy-doc',)).fetchone()[0])
        self.assertIsNone(self.store.db.execute(
            'SELECT 1 FROM hermes_instance_runtime_state WHERE instance_id=?', (instance_id,)).fetchone())
        self.assertEqual(self.store.db.execute(
            'SELECT status FROM hermes_instances WHERE id=?', (instance_id,)).fetchone()[0], 'revoked')
        self.assertEqual(self.store.db.execute(
            'SELECT state FROM hermes_instance_migrations WHERE id=?', (applied['migration_id'],)).fetchone()[0], 'rolled_back')

    def test_public_migration_keeps_worker_distinct_from_administrator(self):
        from seraph_platform.service import Credential, ToolService
        owner = Credential('1' * 64, self.admin.principal_id,
                           frozenset({self.scope}), self.store.clock() + 300)
        worker = Credential('2' * 64, self.principal,
                            frozenset({self.scope}), self.store.clock() + 300)
        service = ToolService(self.store, [owner, worker])
        preview_name = 'hermes_instance_migration_preview'
        apply_name = 'hermes_instance_migration_apply'
        schemas = {item['name']: item['inputSchema'] for item in
                   service.native_descriptors(owner, scope_id=self.scope)}
        for name in (preview_name, apply_name):
            self.assertIn('worker_principal_id', schemas[name]['required'])
            self.assertTrue({'session', 'principal_id'}.isdisjoint(schemas[name]['properties']))
        worker_schemas = {item['name'] for item in
                          service.native_descriptors(worker, scope_id=self.scope)}
        self.assertNotIn(preview_name, worker_schemas)
        self.assertNotIn(apply_name, worker_schemas)
        arguments = dict(scope_id=self.scope, profile_id='legacy', home=self.home,
                         worker_principal_id=self.principal, namespace='legacy')
        with self.assertRaises(PlatformError) as rejected:
            service.call(owner, preview_name, {**arguments, 'principal_id': self.principal})
        self.assertEqual(rejected.exception.code, 'INPUT_INVALID')
        for name in (preview_name, apply_name):
            with self.assertRaises(PlatformError) as denied:
                service.call(worker, name, arguments if name == preview_name else
                             dict(arguments, expected_plan_digest='0' * 64,
                                  reason='Forbidden', operation_id='worker-apply'))
            self.assertEqual(denied.exception.code, 'FORBIDDEN')
        plan = service.call(owner, preview_name, arguments)
        self.assertEqual(plan['principal_id'], self.principal)
        applied = service.call(owner, apply_name,
                               dict(arguments, expected_plan_digest=plan['plan_digest'],
                                    reason='Adopt legacy Hermes', operation_id='owner-apply'))
        self.assertEqual(applied['state'], 'applied')
        row = self.store.db.execute(
            'SELECT i.principal_id, m.principal_id FROM hermes_instances i '
            'JOIN hermes_instance_migrations m ON m.instance_id=i.id WHERE m.id=?',
            (applied['migration_id'],)).fetchone()
        self.assertEqual(tuple(row), (self.principal, self.admin.principal_id))

    def test_apply_rejects_stale_plan(self):
        preview = self.migration.preview(
            self.admin, self.scope, profile_id='legacy', home=self.home,
            principal_id=self.principal, namespace='legacy')
        self.store.db.execute(
            'UPDATE plugin_documents SET relative_path=? WHERE id=?', ('profile/SOUL.md', 'legacy-doc'))
        with self.assertRaises(PlatformError) as error:
            self.migration.apply(
                self.admin, self.scope, profile_id='legacy', home=self.home,
                principal_id=self.principal, namespace='legacy',
                expected_plan_digest=preview['plan_digest'], reason='Stale plan',
                operation_id='legacy-migration-stale')
        self.assertEqual(error.exception.code, 'MIGRATION_PLAN_STALE')


if __name__ == '__main__':
    unittest.main()
