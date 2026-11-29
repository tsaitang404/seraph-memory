import hashlib
import json
import subprocess
import sqlite3
import sys
from pathlib import Path
import unittest
import test_platform_service as fixtures
from seraph_platform.client import PlatformClient, ClientError
from seraph_platform.delivery import SessionDelivery
from seraph_platform.hermes_adapter import NativeHermesProvider


class SessionDeliveryTests(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.ServiceTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.path = Path(self.fixture.temp.name)/'delivery.db'
        self.client = PlatformClient(f'http://127.0.0.1:{self.fixture.server.server_port}',
                                    self.fixture.scope, 'secret://agent', lambda _: self.fixture.token)

    def arguments(self):
        content = 'Synthetic conversation'
        return dict(system='memory.l1/1', external_id='snapshot', operation_id='snapshot',
                    content=content, external_revision=hashlib.sha256(content.encode()).hexdigest())

    def test_restart_replays_after_server_commit_and_lost_response(self):
        real = self.client
        class Ambiguous:
            binding_id = real.binding_id
            def call(self, name, args):
                real.call(name, args)
                raise ClientError('CLIENT_TRANSPORT_ERROR')
        queue = SessionDelivery(self.path, Ambiguous())
        args = self.arguments()
        queue.enqueue(args)
        with self.assertRaises(ClientError):
            queue.deliver('snapshot')
        self.assertEqual(queue.status(), {'total':1,'pending':1,'attempts':1})
        queue.close()
        script = '''import json,sys
from seraph_platform.client import PlatformClient
from seraph_platform.delivery import SessionDelivery
data=json.load(sys.stdin)
client=PlatformClient(data['endpoint'],data['scope'],'secret://agent',lambda _:data['token'])
queue=SessionDelivery(data['path'],client)
print(json.dumps(queue.retry_pending()))
queue.close()
'''
        completed = subprocess.run([sys.executable,'-c',script],
            cwd=Path(__file__).resolve().parents[1], input=json.dumps({
                'endpoint':f'http://127.0.0.1:{self.fixture.server.server_port}',
                'scope':self.fixture.scope,'token':self.fixture.token,'path':str(self.path)}),
            capture_output=True,text=True,timeout=10)
        self.assertEqual(completed.returncode,0)
        self.assertEqual(json.loads(completed.stdout), {'stored':1,'failed':0})
        queue = SessionDelivery(self.path, real)
        self.addCleanup(queue.close)
        self.assertEqual(queue.retry_pending(), {'stored':0,'failed':0})
        self.assertEqual(queue.status(), {'total':1,'pending':0,'attempts':2})
        queue.enqueue(args)
        self.assertEqual(queue.retry_pending(), {'stored':0,'failed':0})
        self.assertEqual(self.fixture.store.db.execute('SELECT COUNT(*) FROM sources').fetchone()[0],1)
        self.assertEqual(queue._db.execute('SELECT payload FROM deliveries').fetchone()[0], None)

    def test_target_binding_and_private_paths(self):
        queue = SessionDelivery(self.path, self.client)
        queue.close()
        other = PlatformClient(f'http://127.0.0.1:{self.fixture.server.server_port}',
                               self.fixture.private,'secret://agent',lambda _:self.fixture.token)
        with self.assertRaises(ClientError) as caught:
            SessionDelivery(self.path, other)
        self.assertEqual(caught.exception.code, 'DELIVERY_BINDING_MISMATCH')
        self.path.chmod(0o644)
        with self.assertRaises(ClientError):
            SessionDelivery(self.path, self.client)
        link = self.path.parent/'link'
        link.symlink_to(self.path)
        with self.assertRaises(OSError):
            SessionDelivery(link, self.client)

    def test_adapter_queues_before_authentication_failure_and_replays(self):
        queue = SessionDelivery(self.path, self.client)
        self.addCleanup(queue.close)
        provider = NativeHermesProvider(self.client, archive_sessions=True, producer_id='fixture', delivery=queue)
        provider.initialize('session')
        self.fixture.now += 3601
        with self.assertRaises(ClientError):
            provider.on_session_end([{'role':'user','content':'Synthetic memory'}])
        self.assertEqual(queue.status()['pending'],1)
        self.fixture.now -= 3601
        self.assertEqual(queue.retry_pending(), {'stored':1,'failed':0})

    def test_reused_operation_and_non_snapshot_writes_rejected(self):
        queue = SessionDelivery(self.path, self.client)
        self.addCleanup(queue.close)
        args = self.arguments()
        queue.enqueue(args)
        changed = {**args, 'content':'Changed'}
        changed['external_revision'] = hashlib.sha256(changed['content'].encode()).hexdigest()
        with self.assertRaises(ClientError) as caught:
            queue.enqueue(changed)
        self.assertEqual(caught.exception.code, 'DELIVERY_OPERATION_REUSED')
        with self.assertRaises(ClientError):
            queue.enqueue({**args,'system':'memory.archive/1'})

    def test_multipart_restart_midway_then_lost_finalize_response(self):
        real = self.client
        content = json.dumps({'schema':'seraph.session/1','messages':[{'content':'中文'*100000}]},ensure_ascii=False)
        class Interrupted:
            binding_id = real.binding_id
            lose = 'stage'
            def call(self, name, args):
                result = real.call(name,args)
                if ((self.lose == 'stage' and name == 'session_stage' and args['ordinal'] == 1)
                        or (self.lose == 'finalize' and name == 'session_finalize')):
                    raise ClientError('CLIENT_TRANSPORT_ERROR')
                return result
        interrupted = Interrupted()
        queue = SessionDelivery(self.path,interrupted)
        key = queue.enqueue_snapshot(external_key='fixture-session',content=content)
        with self.assertRaises(ClientError):
            queue.deliver(key)
        self.assertEqual(self.fixture.store.db.execute('SELECT COUNT(*) FROM sources').fetchone()[0],0)
        queue.close()
        interrupted.lose = 'finalize'
        queue = SessionDelivery(self.path,interrupted)
        with self.assertRaises(ClientError):
            queue.deliver(key)
        count = self.fixture.store.db.execute('SELECT COUNT(*) FROM sources').fetchone()[0]
        self.assertEqual(count,(len(content)+31999)//32000)
        self.assertEqual(queue.status()['pending'],1)
        queue.close()
        script = '''import json,sys
from seraph_platform.client import PlatformClient
from seraph_platform.delivery import SessionDelivery
d=json.load(sys.stdin)
c=PlatformClient(d['endpoint'],d['scope'],'secret://agent',lambda _:d['token'])
q=SessionDelivery(d['path'],c)
print(json.dumps(q.retry_pending()))
q.close()
'''
        child = subprocess.run([sys.executable,'-c',script],cwd=Path(__file__).resolve().parents[1],
            input=json.dumps({'endpoint':f'http://127.0.0.1:{self.fixture.server.server_port}',
                'scope':self.fixture.scope,'token':self.fixture.token,'path':str(self.path)}),
            text=True,capture_output=True,timeout=15)
        self.assertEqual(child.returncode,0)
        self.assertEqual(json.loads(child.stdout),{'stored':1,'failed':0})
        self.assertEqual(self.fixture.store.db.execute('SELECT COUNT(*) FROM sources').fetchone()[0],count)
        queue = SessionDelivery(self.path,real)
        self.addCleanup(queue.close)
        receipt = queue.deliver(key)
        pieces = [real.call('session_part',{'snapshot_id':receipt['snapshot_id'],'ordinal':i})['content'] for i in range(count)]
        self.assertEqual(''.join(pieces),content)
        self.assertEqual(queue._db.execute('SELECT payload FROM deliveries').fetchone()[0],None)

    def test_adapter_large_transcript_uses_persistent_multipart(self):
        queue = SessionDelivery(self.path,self.client)
        self.addCleanup(queue.close)
        provider = NativeHermesProvider(self.client,archive_sessions=True,producer_id='fixture',delivery=queue)
        provider.initialize('session')
        provider.on_session_end([{'role':'user','content':'Large 中文 '*40000}])
        first = provider.archive_status()
        self.assertEqual(first['state'],'stored')
        self.assertGreater(first['parts'],1)
        provider.on_session_end([{'role':'user','content':'Large 中文 '*40000}])
        self.assertEqual(first,provider.archive_status())
        self.assertEqual(queue.status()['total'],1)

    def test_upgrade_v1_keeps_pending_source_delivery(self):
        db = sqlite3.connect(self.path)
        db.execute('CREATE TABLE delivery_metadata(version INTEGER NOT NULL,binding TEXT NOT NULL)')
        db.execute('INSERT INTO delivery_metadata VALUES (1,?)',(self.client.binding_id,))
        db.execute('''CREATE TABLE deliveries(operation_id TEXT PRIMARY KEY,payload TEXT,payload_hash TEXT NOT NULL,
                      receipt TEXT,attempts INTEGER NOT NULL DEFAULT 0,error TEXT,
                      CHECK((payload IS NULL)!=(receipt IS NULL)))''')
        payload = json.dumps(self.arguments(),sort_keys=True,ensure_ascii=False)
        db.execute('INSERT INTO deliveries(operation_id,payload,payload_hash) VALUES (?,?,?)',
                   ('snapshot',payload,hashlib.sha256(payload.encode()).hexdigest()))
        db.commit()
        db.close()
        self.path.chmod(0o600)
        queue = SessionDelivery(self.path,self.client)
        self.addCleanup(queue.close)
        self.assertEqual(queue.retry_pending(),{'stored':1,'failed':0})
        self.assertEqual(queue._db.execute('SELECT version FROM delivery_metadata').fetchone()[0],2)


if __name__ == '__main__':
    unittest.main()
