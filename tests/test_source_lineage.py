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
        for kw in ({'max_nodes':True},{'max_nodes':501},{'max_edges':0},{'max_depth':41},{'max_restore_candidates':True},{'max_restore_candidates':10001}):
            with self.assertRaises(PlatformError):self.preview(**kw)
    def test_permission_and_scope_boundaries(self):
        with self.assertRaises(PlatformError):self.api.descendants(self.f.agent,self.f.scope,source_id=self.root)
        with self.assertRaises(PlatformError):self.api.descendants(self.f.owner,self.f.private,source_id=self.root)
    def test_restore_and_external_coverage_not_overclaimed(self):
        r=self.preview();self.assertEqual(r['coverage']['cache_restore_links'],'bounded_current_metadata_scan')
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


class RestoreLineageTests(unittest.TestCase):
    def setUp(self):
        import test_memory_cache as fixtures
        self.f=fixtures.CacheTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.created=self.f.create();self.key=self.created['cache_id']
        self.source=self.f.store.db.execute('SELECT source_id FROM memory_caches WHERE id=?',(self.key,)).fetchone()[0]
        self.api=SourceLineage(self.f.store)
    def preview(self,**kwargs):return self.api.descendants(self.f.admin,self.f.scope,source_id=self.source,**kwargs)
    def test_original_restore_records_parent_without_becoming_model_derived(self):
        f=self.f;f.cache.run_one(f.agent,f.scope)
        restored=f.cache.restore(f.agent,f.scope,self.key,target_revision=1,expected_revision=2,reason='Restore original fixture',operation_id='original-restore')
        head=f.cache.get(f.agent,f.scope,self.key)
        self.assertEqual(head['content_origin'],'agent_cache')
        self.assertFalse(EvidenceTrust(f.store).lineage(f.scope,self.source,head['source_revision'])['derived'])
        self.assertEqual(head['derived_from']['kind'],'original')
        before=f.store.db.total_changes;result=self.preview()
        self.assertIn({'parent_source_id':self.source,'parent_source_revision':1,'child_source_id':self.source,'child_source_revision':head['source_revision'],'kind':'l1_restore'},result['edges'])
        self.assertFalse(result['cycle_detected']);self.assertEqual(f.store.db.total_changes,before)
        self.assertEqual(restored,f.cache.restore(f.agent,f.scope,self.key,target_revision=1,expected_revision=2,reason='Restore original fixture',operation_id='original-restore'))
    def test_summary_restore_remains_derived_and_points_to_exact_old_revision(self):
        f=self.f;f.cache.run_one(f.agent,f.scope)
        f.cache.write(f.agent,f.scope,self.key,content='Fictional fresh cache',expected_revision=2,reason='Fresh input',operation_id='write')
        f.cache.restore(f.agent,f.scope,self.key,target_revision=2,expected_revision=3,reason='Restore summary fixture',operation_id='summary-restore')
        head=f.cache.get(f.agent,f.scope,self.key)
        self.assertEqual(head['content_origin'],'restored_summary')
        self.assertTrue(EvidenceTrust(f.store).lineage(f.scope,self.source,head['source_revision'])['derived'])
        edges=self.preview()['edges'];self.assertIn({'parent_source_id':self.source,'parent_source_revision':2,'child_source_id':self.source,'child_source_revision':head['source_revision'],'kind':'l1_restore'},edges)
    def test_scan_truncation_is_explicit_even_when_no_link_found(self):
        self.f.cache.run_one(self.f.agent,self.f.scope)
        result=self.preview(max_restore_candidates=1)
        self.assertTrue(result['truncated']);self.assertIn('restore_scan_limit',result['truncation_reasons'])
        self.assertEqual(result['restore_inventory']['cache_revisions_scanned'],1)
    def test_legacy_two_field_metadata_is_still_read(self):
        from seraph_platform.core import digest,encode
        f=self.f;f.cache.write(f.agent,f.scope,self.key,content='Fictional previous implementation restore',expected_revision=1,reason='Fixture',operation_id='old-write')
        f.store.record_source(f.admin,f.scope,system='platform.cache-lineage/1',external_id=digest([self.source,2]),content=encode({'parent_source_id':self.source,'parent_source_revision':1}),operation_id='old-metadata')
        self.assertIn('l1_restore',{e['kind'] for e in self.preview()['edges']})
    def test_invalid_or_cross_scope_restore_parent_is_reported_without_exposure(self):
        from seraph_platform.core import digest,encode
        f=self.f;other=f.store.create_scope(f.admin,'Other fixture')
        private=f.store.record_source(f.admin,other,system='test',external_id='private',content='Fictional private content',operation_id='private')
        f.store.record_source(f.admin,f.scope,system='platform.cache-lineage/1',external_id=digest([self.source,1]),content=encode({'parent_source_id':private['source_id'],'parent_source_revision':1}),operation_id='invalid-parent')
        result=self.preview();self.assertTrue(result['truncated']);self.assertIn('invalid_restore_metadata',result['truncation_reasons'])
        self.assertNotIn(private['source_id'],str(result))

    def test_restore_metadata_failure_rolls_back_new_content_and_revision(self):
        from unittest.mock import patch
        f=self.f;f.cache.run_one(f.agent,f.scope)
        before=f.cache.get(f.agent,f.scope,self.key)
        count=f.store.db.execute('SELECT count(*) FROM source_revisions').fetchone()[0]
        original=f.store.record_source
        def record(*args,**kwargs):
            if kwargs.get('system')=='platform.cache-lineage/1':raise RuntimeError('Synthetic metadata failure')
            return original(*args,**kwargs)
        with patch.object(f.store,'record_source',side_effect=record):
            with self.assertRaises(RuntimeError):f.cache.restore(f.agent,f.scope,self.key,target_revision=1,expected_revision=2,reason='Restore original',operation_id='failed-restore')
        self.assertEqual(f.cache.get(f.agent,f.scope,self.key),before)
        self.assertEqual(f.store.db.execute('SELECT count(*) FROM source_revisions').fetchone()[0],count)
    def test_malformed_metadata_is_reported_and_never_echoed(self):
        from seraph_platform.core import digest
        f=self.f
        f.store.record_source(f.admin,f.scope,system='platform.cache-lineage/1',external_id=digest([self.source,1]),content='{"parent_source_id":"fictional-secret-marker","parent_source_id":"duplicate","parent_source_revision":1}',operation_id='malformed')
        result=self.preview();self.assertIn('invalid_restore_metadata',result['truncation_reasons'])
        self.assertNotIn('fictional-secret-marker',str(result));self.assertNotIn('duplicate',str(result))
