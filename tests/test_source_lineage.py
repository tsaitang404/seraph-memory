import unittest
import test_knowledge_views as fixtures
from seraph_platform import PlatformError
from seraph_platform.source_lineage import SourceLineage
from seraph_platform.trust import EvidenceTrust
from seraph_platform.archives import SourceArchives


class SourceLineageTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.KnowledgeViewsTests();self.f.setUp();self.addCleanup(self.f.tearDown)
        self.api=SourceLineage(self.f.store);self.counter=0;self.attestations={}
        self.root=self.f.source['source_id']
    def source(self):
        self.counter+=1;return self.f.store.record_source(self.f.owner,self.f.scope,system='fixture',external_id=f'lineage-{self.counter}',content=f'Fictional private evidence {self.counter}',operation_id=f'lineage-{self.counter}')['source_id']
    def parent(self,child,parents):
        rev=self.attestations.get(child,0)
        EvidenceTrust(self.f.store).source_attest(self.f.owner,self.f.scope,child,source_revision=1,expected_attestation_revision=rev,status='verified',origin_family='fixture',origin_ref='fictional',reason='Fictional explicit provenance',operation_id=f'attest-{child}-{rev}',parents=[{'source_id':p,'source_revision':1} for p in parents])
        self.attestations[child]=rev+1
    def preview(self,**kw):return self.api.descendants(self.f.owner,self.f.scope,source_id=self.root,**kw)
    def test_multi_hop_diamond_is_shared_not_cyclic(self):
        a,b,c=self.source(),self.source(),self.source();self.parent(a,[self.root]);self.parent(b,[self.root]);self.parent(c,[a,b])
        before=self.f.store.db.total_changes;r=self.preview()
        self.assertEqual(len(r['nodes']),4);self.assertEqual(len(r['edges']),4)
        self.assertFalse(r['cycle_detected']);self.assertFalse(r['truncated']);self.assertEqual(self.f.store.db.total_changes,before)
        self.assertNotIn('Fictional private evidence',str(r));self.assertFalse(r['deletion_authorized'])
    def test_history_cycle_is_reported_without_unbounded_traversal(self):
        child=self.source();self.parent(child,[self.root]);self.parent(child,[]);self.parent(self.root,[child])
        r=self.preview();self.assertTrue(r['cycle_detected']);self.assertEqual(len(r['nodes']),2)
        self.assertEqual(len(r['edges']),2);self.assertFalse(r['truncated'])
    def test_node_and_edge_and_depth_limits_are_explicit(self):
        a,b=self.source(),self.source();self.parent(a,[self.root]);self.parent(b,[a])
        for kw,reason in (({'max_nodes':1},'node_limit'),({'max_edges':1},'edge_limit'),({'max_depth':1},'depth_limit')):
            r=self.preview(**kw);self.assertTrue(r['truncated']);self.assertIn(reason,r['truncation_reasons'])
            self.assertLessEqual(len(r['nodes']),kw.get('max_nodes',100));self.assertLessEqual(len(r['edges']),kw.get('max_edges',300))
    def test_archive_uses_original_revision_and_does_not_read_body(self):
        archived=SourceArchives(self.f.store).ensure(self.f.owner,self.f.scope,self.root,1)
        r=self.preview();self.assertIn({'parent_source_id':self.root,'parent_source_revision':1,'child_source_id':archived,'child_source_revision':1,'kind':'l1_archive'},r['edges'])
    def test_all_root_revisions_are_seeds_and_revision_limit_is_visible(self):
        self.f.store.record_source(self.f.owner,self.f.scope,system='test',external_id='evidence',content='Fictional updated evidence',expected_revision=1,operation_id='updated-evidence')
        self.assertEqual({n['source_revision'] for n in self.preview()['nodes']}, {1,2})
        r=self.preview(max_nodes=1);self.assertIn('root_revision_limit',r['truncation_reasons'])
    def test_invalid_budgets_rejected(self):
        for kw in ({'max_nodes':True},{'max_nodes':501},{'max_edges':0},{'max_depth':41}):
            with self.assertRaises(PlatformError):self.preview(**kw)
    def test_permission_and_scope_boundaries(self):
        with self.assertRaises(PlatformError):self.api.descendants(self.f.agent,self.f.scope,source_id=self.root)
        with self.assertRaises(PlatformError):self.api.descendants(self.f.owner,self.f.private,source_id=self.root)
    def test_restore_and_external_coverage_not_overclaimed(self):
        r=self.preview();self.assertEqual(r['coverage']['cache_restore_links'],'not_traversed')
        self.assertEqual(r['coverage']['external_copies'],'not_inspected');self.assertFalse(r['network_request_made'])


class CompressionLineageTests(unittest.TestCase):
    def test_compressed_cache_revision_is_linked_through_its_archive(self):
        import test_memory_cache as fixtures
        f=fixtures.CacheTests();f.setUp();self.addCleanup(f.doCleanups)
        created=f.create();source=f.store.db.execute('SELECT source_id FROM memory_caches WHERE id=?',(created['cache_id'],)).fetchone()[0]
        self.assertEqual(f.cache.run_one(f.agent,f.scope)['state'],'succeeded')
        before=f.store.db.total_changes;calls=f.transport.calls
        result=SourceLineage(f.store).descendants(f.admin,f.scope,source_id=source)
        self.assertIn('l1_compression',{e['kind'] for e in result['edges']})
        self.assertIn('l1_archive',{e['kind'] for e in result['edges']})
        self.assertFalse(result['cycle_detected']);self.assertFalse(result['truncated'])
        self.assertEqual(f.store.db.total_changes,before);self.assertEqual(f.transport.calls,calls)
