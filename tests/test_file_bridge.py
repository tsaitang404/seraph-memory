from contextlib import contextmanager
import fcntl
from pathlib import Path
import unittest
import test_platform_service as fixtures
from seraph_platform.client import PlatformClient, ClientError
from seraph_platform.file_bridge import CacheFileBridge, fingerprint


@contextmanager
def writer_lock(path):
    with path.with_suffix(path.suffix+'.lock').open('a') as stream:
        fcntl.flock(stream,fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(stream,fcntl.LOCK_UN)


class FileBridgeTests(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.ServiceTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.client = PlatformClient(f'http://127.0.0.1:{self.fixture.server.server_port}',
                                    self.fixture.scope,'secret://agent',lambda _:self.fixture.token)
        self.cache = self.client.call('memory_cache_create',{'name':'fixture/MEMORY.md','content':'Original 中文 memory',
                                     'auto_compress':False,'operation_id':'file-cache'})['cache_id']
        self.path = Path(self.fixture.temp.name)/'MEMORY.md'
        self.path.write_text('Original 中文 memory')
        self.path.chmod(0o600)
        self.state = self.path.parent/'file-state.json'
        self.bridge = self.new_bridge()

    def new_bridge(self, client=None):
        return CacheFileBridge(self.client if client is None else client,cache_id=self.cache,path=self.path,
                               state_path=self.state,lock=writer_lock)

    def bind(self):
        return self.bridge.bind(expected_local_hash=fingerprint('Original 中文 memory'),expected_revision=1)

    def remote_write(self, content, revision=1):
        return self.client.call('memory_cache_write',{'cache_id':self.cache,'content':content,
            'expected_revision':revision,'reason':'Synthetic remote edit','operation_id':'remote-'+str(revision)})

    def test_bind_push_restart_and_remote_pull_full_content(self):
        with self.assertRaises(ClientError) as caught:
            self.bridge.sync()
        self.assertEqual(caught.exception.code,'FILE_UNBOUND')
        self.bind()
        self.path.write_text('Local full edit 中文\nSecond line')
        self.assertEqual(self.bridge.sync(),{'state':'pushed','revision':2})
        self.remote_write('Remote complete revision',2)
        restored = self.new_bridge()
        self.assertEqual(restored.sync(),{'state':'pulled','revision':3})
        self.assertEqual(self.path.read_text(),'Remote complete revision')
        self.assertEqual(restored.sync(),{'state':'unchanged','revision':3})

    def test_both_changed_conflict_neither_side_overwritten(self):
        self.bind()
        self.path.write_text('Local changed')
        self.remote_write('Remote changed')
        with self.assertRaises(ClientError) as caught:
            self.bridge.sync()
        self.assertEqual(caught.exception.code,'FILE_CONFLICT')
        self.assertEqual(self.path.read_text(),'Local changed')
        self.assertEqual(self.client.call('memory_cache_get',{'cache_id':self.cache})['content'],'Remote changed')

    def test_ambiguous_push_commits_then_recovers_without_new_revision(self):
        self.bind()
        self.path.write_text('Locally corrected memory')
        real = self.client
        class Ambiguous:
            binding_id = real.binding_id
            def call(self, name, args):
                result = real.call(name,args)
                if name == 'memory_cache_write':
                    raise ClientError('CLIENT_TRANSPORT_ERROR')
                return result
        with self.assertRaises(ClientError):
            self.new_bridge(Ambiguous()).sync()
        self.assertEqual(self.new_bridge().sync(),{'state':'unchanged','revision':2})
        self.assertEqual(self.client.call('memory_cache_get',{'cache_id':self.cache})['current_revision'],2)

    def test_stale_initial_binding_and_credential_file_guard(self):
        with self.assertRaises(ClientError) as caught:
            self.bridge.bind(expected_local_hash='0'*64,expected_revision=1)
        self.assertEqual(caught.exception.code,'FILE_BINDING_STALE')
        self.bind()
        self.path.write_text('password: synthetic-placeholder')
        with self.assertRaises(ClientError) as caught:
            self.bridge.sync()
        self.assertEqual(caught.exception.code,'FILE_CREDENTIAL')
        self.path.chmod(0o666)
        with self.assertRaises(ClientError):
            self.bridge.sync()


if __name__ == '__main__':
    unittest.main()
