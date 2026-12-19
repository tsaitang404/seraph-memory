import tempfile
import unittest
from pathlib import Path
from contextlib import contextmanager
from seraph_platform import PlatformStore, Session, HermesInstances, HermesMemoryProjection, PlatformError
from seraph_platform.cache import MemoryCache
from seraph_platform.config_sync import HermesFiles


@contextmanager
def lock(path):
    yield


class MemoryProjectionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.store = PlatformStore(self.root / 'platform.db')
        self.addCleanup(self.store.close)
        self.addCleanup(self.temp.cleanup)
        boot = self.store.bootstrap('fixture', 'owner')
        self.admin = Session(boot['principal_id'])
        self.scope = self.store.create_scope(self.admin, 'shared')
        principal = self.store.provision_principal(self.admin, 'hermes')
        self.worker = Session(principal)
        self.store.set_grants(self.admin, principal, self.scope, ['read', 'write', 'work'])
        self.home = self.root / 'home'
        self.home.mkdir(mode=0o700)
        memories = self.home / 'memories'
        memories.mkdir(mode=0o700)
        self.path = memories / 'MEMORY.md'
        self.path.write_text('Initial canonical memory')
        self.path.chmod(0o600)
        self.files = HermesFiles(self.home, lock=lock)
        self.instance = HermesInstances(self.store).register(
            self.admin, self.scope, profile_id='fixture', home=str(self.home),
            principal_id=principal, namespace='fixture', operation_id='instance')
        self.cache = MemoryCache(self.store).create(
            self.admin, self.scope, name='shared/user-memory',
            content=self.path.read_text(), auto_compress=False,
            operation_id='canonical')
        self.projection = HermesMemoryProjection(self.store)
        self.projection.bind(self.admin, self.scope, instance_id=self.instance['id'],
                             cache_id=self.cache['cache_id'], local_content=self.path.read_text(),
                             expected_cache_revision=1, reason='Bind synthetic memory',
                             operation_id='bind')

    def test_canonical_revision_projects_to_instance_file(self):
        MemoryCache(self.store).write(
            self.admin, self.scope, self.cache['cache_id'], content='Updated canonical',
            expected_revision=1, reason='Synthetic canonical edit', operation_id='canonical-edit')
        result = self.projection.project(self.worker, self.scope,
                                         instance_id=self.instance['id'], files=self.files)
        self.assertEqual(result['state'], 'projected')
        self.assertEqual(self.path.read_text(), 'Updated canonical')
        state = self.projection.get(self.worker, self.scope, instance_id=self.instance['id'])
        self.assertEqual(state['state'], 'projected')
        self.assertEqual(state['cache_revision'], 2)

    def test_local_edit_is_preserved_until_explicit_resolution(self):
        self.path.write_text('Local edit')
        result = self.projection.project(self.worker, self.scope,
                                         instance_id=self.instance['id'], files=self.files)
        self.assertEqual(result['state'], 'local_changed')
        self.assertEqual(self.path.read_text(), 'Local edit')
        self.assertEqual(MemoryCache(self.store).get(self.worker, self.scope, self.cache['cache_id'])['content'],
                         'Initial canonical memory')

    def test_two_sided_edit_records_conflict_without_overwrite(self):
        self.path.write_text('Local edit')
        MemoryCache(self.store).write(
            self.admin, self.scope, self.cache['cache_id'], content='Remote edit',
            expected_revision=1, reason='Synthetic canonical edit', operation_id='canonical-edit')
        result = self.projection.project(self.worker, self.scope,
                                         instance_id=self.instance['id'], files=self.files)
        self.assertEqual(result['state'], 'conflict')
        self.assertEqual(self.path.read_text(), 'Local edit')
        state = self.projection.get(self.worker, self.scope, instance_id=self.instance['id'])
        self.assertEqual(state['failure_code'], 'MEMORY_PROJECTION_CONFLICT')


if __name__ == '__main__':
    unittest.main()
