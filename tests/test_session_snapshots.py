import hashlib
import json
import unittest
from unittest.mock import patch
import test_platform_core as fixtures
import test_platform_service as service_fixtures
from seraph_platform import PlatformError
from seraph_platform.sessions import SessionSnapshots


class SnapshotTests(fixtures.PlatformCase):
    def setUp(self):
        super().setUp()
        self.snapshots = SessionSnapshots(self.store)
        self.document = json.dumps({'schema':'seraph.session/1','messages':[{'role':'user','content':'中文 memory '*8000}]},ensure_ascii=False)
        self.parts = [self.document[i:i+32000] for i in range(0,len(self.document),32000)]

    def stage(self, ordinal, **changes):
        args = dict(external_key='fixture-session',content_hash=hashlib.sha256(self.document.encode()).hexdigest(),
                    total_bytes=len(self.document.encode()),part_count=len(self.parts),ordinal=ordinal,
                    content=self.parts[ordinal],operation_id='stage-'+str(ordinal))
        args.update(changes)
        return self.snapshots.stage(self.agent,self.scope,**args)

    def test_out_of_order_complete_reconstruct_replay_and_source_protection(self):
        for i in reversed(range(len(self.parts))):
            snapshot = self.stage(i)['snapshot_id']
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM sources').fetchone()[0],0)
        result = self.snapshots.finalize(self.agent,self.scope,snapshot_id=snapshot,operation_id='finalize')
        self.assertEqual(result,self.snapshots.finalize(self.agent,self.scope,snapshot_id=snapshot,operation_id='finalize'))
        self.assertEqual(len(result['sources']),len(self.parts))
        from seraph_platform.trust import EvidenceTrust
        roots = [EvidenceTrust(self.store).lineage(self.scope,s['source_id'],1)['roots'] for s in result['sources']]
        self.assertTrue(all(value == roots[0] for value in roots))
        self.assertEqual(''.join(self.snapshots.part(self.agent,self.scope,snapshot_id=snapshot,ordinal=i)['content']
                                 for i in range(len(self.parts))),self.document)
        from seraph_platform.service import ToolService
        source = self.store.db.execute('SELECT * FROM sources WHERE id=?',(result['sources'][0]['source_id'],)).fetchone()
        self.code('CACHE_MANAGED',lambda:ToolService(self.store,[])._record_source(self.agent,self.scope,
            system=source['system'],external_id=source['external_id'],content='changed',operation_id='overwrite'))
        self.code('NOT_FOUND',lambda:self.snapshots.get(self.worker,self.scope,snapshot_id=snapshot))

    def test_incomplete_mismatch_and_conflicting_part_no_publish(self):
        snapshot = self.stage(0)['snapshot_id']
        self.code('SESSION_INCOMPLETE',lambda:self.snapshots.finalize(self.agent,self.scope,snapshot_id=snapshot,operation_id='incomplete'))
        self.code('SESSION_CONFLICT',lambda:self.stage(0,content='different',operation_id='conflict'))
        for i in range(1,len(self.parts)):
            self.stage(i)
        # Corruption is not converted into successful evidence.
        self.store.db.execute("UPDATE session_snapshot_parts SET content='broken' WHERE snapshot_id=? AND ordinal=0",(snapshot,))
        self.code('SESSION_CONFLICT',lambda:self.snapshots.finalize(self.agent,self.scope,snapshot_id=snapshot,operation_id='bad-hash'))
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM sources').fetchone()[0],0)

    def test_finalize_last_failure_rolls_back_all_sources_and_events(self):
        for i in range(len(self.parts)):
            snapshot = self.stage(i)['snapshot_id']
        original = self.store.record_source
        count = [0]
        def fail_late(*args, **kwargs):
            count[0] += 1
            result = original(*args,**kwargs)
            if count[0] == 2:
                raise RuntimeError('synthetic interruption')
            return result
        with patch.object(self.store,'record_source',side_effect=fail_late):
            with self.assertRaises(RuntimeError):
                self.snapshots.finalize(self.agent,self.scope,snapshot_id=snapshot,operation_id='finalize')
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM sources').fetchone()[0],0)
        self.assertEqual(self.store.db.execute("SELECT COUNT(*) FROM outbox WHERE event_type='source.recorded'").fetchone()[0],0)
        self.assertEqual(self.snapshots.get(self.agent,self.scope,snapshot_id=snapshot)['state'],'staging')
        self.assertEqual(self.snapshots.finalize(self.agent,self.scope,snapshot_id=snapshot,operation_id='finalize')['state'],'complete')


class SnapshotHTTPTests(unittest.TestCase):
    def setUp(self):
        self.fixture = service_fixtures.ServiceTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)

    def test_actual_http_large_document_and_descriptor_types(self):
        data = json.dumps({'schema':'seraph.session/1','messages':[{'content':'中文'*80000}]},ensure_ascii=False)
        parts = [data[i:i+32000] for i in range(0,len(data),32000)]
        for ordinal,content in enumerate(parts):
            status,result = self.fixture.call('session_stage',external_key='http-session',
                content_hash=hashlib.sha256(data.encode()).hexdigest(),total_bytes=len(data.encode()),
                part_count=len(parts),ordinal=ordinal,content=content,operation_id='http-stage-'+str(ordinal))
            self.assertEqual(status,200)
            snapshot = result['result']['snapshot_id']
        status,result = self.fixture.call('session_finalize',snapshot_id=snapshot,operation_id='http-finalize')
        self.assertEqual(status,200)
        self.assertEqual(result['result']['state'],'complete')
        status,result = self.fixture.request({},path='/v1/tools/list')
        schema = next(x['inputSchema'] for x in result['result']['tools'] if x['name']=='session_stage')
        self.assertEqual(schema['properties']['ordinal']['type'],'integer')
        self.assertEqual(schema['properties']['total_bytes']['maximum'],8388608)


def load_tests(loader, tests, pattern):
    suite = unittest.TestSuite()
    suite.addTests(loader.loadTestsFromTestCase(SnapshotTests))
    suite.addTests(loader.loadTestsFromTestCase(SnapshotHTTPTests))
    return suite


if __name__ == '__main__':
    unittest.main()
