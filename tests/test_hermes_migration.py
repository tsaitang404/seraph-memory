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
