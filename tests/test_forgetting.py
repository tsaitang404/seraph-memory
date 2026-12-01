import unittest
import test_knowledge_views as fixtures
from seraph_platform import PlatformError
from seraph_platform.forgetting import Forgetting
from seraph_platform.cache import MemoryCache


class ForgettingTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.KnowledgeViewsTests();self.f.setUp();self.addCleanup(self.f.tearDown)
        self.api=Forgetting(self.f.store)
    def preview(self,**kwargs):return self.api.source_impact(self.f.owner,self.f.scope,source_id=self.f.source['source_id'],**kwargs)
    def test_read_only_metadata_inventory_does_not_imply_deletion(self):
        f=self.f;f.accept();before=f.store.db.total_changes;r=self.preview()
        self.assertEqual(f.store.db.total_changes,before);self.assertEqual(r['total_assertions'],1)
        self.assertNotIn(f.body['text'],str(r));self.assertNotIn('Original independently',str(r))
        self.assertEqual(r['items'][0]['accepted_revision_references_source'],1)
        self.assertFalse(r['deletion_plan']);self.assertFalse(r['physical_deletion_performed'])
        self.assertEqual(r['coverage']['backups'],'not_inspected')
    def test_historical_reference_is_not_confused_with_current_revision(self):
        f=self.f;f.accept();f.edit();r=self.preview();item=r['items'][0]
        self.assertEqual(item['current_revision'],2);self.assertEqual(item['accepted_revision'],1)
        self.assertEqual(item['current_revision_references_source'],0)
        self.assertEqual(item['accepted_revision_references_source'],1)
        self.assertEqual(item['other_source_links'],1)
        self.assertEqual(item['referenced_revisions'],1)
    def test_primary_and_supplemental_reference_are_deduplicated(self):
        r=self.preview();self.assertEqual(r['items'][0]['referenced_revisions'],1)
        self.assertEqual(r['total_assertions'],1)
    def test_shared_source_is_reported_without_modifying_either_assertion(self):
        f=self.f;f.store.create_assertion(f.owner,f.scope,body={'text':'Other fictional knowledge'},source_id=f.source['source_id'],source_revision=1,operation_id='other-claim')
        before=f.store.db.total_changes;r=self.preview(limit=1)
        self.assertEqual(r['total_assertions'],2);self.assertEqual(len(r['items']),1);self.assertIsNotNone(r['next_after'])
        second=self.preview(limit=1,after=r['next_after']);self.assertEqual(len(second['items']),1)
        self.assertNotEqual(second['items'][0]['assertion_id'],r['items'][0]['assertion_id']);self.assertIsNone(second['next_after'])
        self.assertEqual(f.store.db.total_changes,before)
    def test_l1_cache_reference_is_metadata_only(self):
        f=self.f;cache=MemoryCache(f.store).create(f.owner,f.scope,name='memory/FICTIONAL.md',content='Fictional private cache body',auto_compress=False,operation_id='cache')
        row=f.store.db.execute('SELECT source_id FROM memory_caches WHERE id=?',(cache['cache_id'],)).fetchone()
        result=self.api.source_impact(f.owner,f.scope,source_id=row[0])
        self.assertEqual(result['known_related_l1_caches'],1);self.assertEqual(result['total_assertions'],0)
        self.assertNotIn('Fictional private cache body',str(result))
    def test_cross_scope_and_nonmaintenance_reader_are_rejected(self):
        f=self.f
        with self.assertRaises(PlatformError):self.api.source_impact(f.owner,f.private,source_id=f.source['source_id'])
        with self.assertRaises(PlatformError):self.api.source_impact(f.agent,f.scope,source_id=f.source['source_id'])
    def test_tool_enforces_credential_permission_and_scope_ceiling(self):
        from seraph_platform.service import ToolService,Credential
        f=self.f;service=ToolService(f.store,[])
        credential=Credential('0'*64,f.owner.principal_id,frozenset([f.scope]),9999999999,permissions=frozenset(['read']))
        args={'scope_id':f.scope,'source_id':f.source['source_id']}
        with self.assertRaises(PlatformError):service.call(credential,'source_forgetting_impact',args)
        privileged=Credential('1'*64,f.owner.principal_id,frozenset([f.scope]),9999999999,permissions=frozenset(['maintenance']))
        self.assertEqual(service.call(privileged,'source_forgetting_impact',args)['total_assertions'],1)
        with self.assertRaises(PlatformError):service.call(privileged,'source_forgetting_impact',dict(args,scope_id=f.private))
    def test_invalid_bounds_and_cursor_are_rejected(self):
        for kw in ({'limit':True},{'limit':101},{'limit':0},{'after':None},{'after':'x'*201}):
            with self.assertRaises(PlatformError):self.preview(**kw)
    def test_withdrawal_preserves_source_impact_inventory(self):
        from seraph_platform.knowledge_lifecycle import KnowledgeLifecycle
        f=self.f;life=KnowledgeLifecycle(f.store);plan=life.preview(f.owner,f.scope,assertion_id=f.claim)
        life.apply(f.owner,f.scope,assertion_id=f.claim,expected_assertion_revision=1,expected_acceptance_revision=0,plan_digest=plan['plan_digest'],reason='Fictional withdrawal',operation_id='withdraw')
        r=self.preview();self.assertEqual(r['total_assertions'],1);self.assertEqual(r['items'][0]['acceptance_status'],'retracted')


class ForgettingVectorTests(unittest.TestCase):
    def test_only_source_linked_vector_revisions_are_counted(self):
        import test_vector_index as vectors
        f=vectors.VectorTests();f.setUp();self.addCleanup(f.doCleanups)
        f.build();f.build(f.cat,operation='cat-vector')
        before=f.store.db.total_changes;r=Forgetting(f.store).source_impact(f.admin,f.scope,source_id=f.source['source_id'])
        self.assertEqual(r['known_source_linked_vectors'],1);self.assertEqual(r['total_assertions'],1)
        self.assertEqual(f.store.db.total_changes,before);self.assertEqual(f.transport.calls,2)


class ForgettingMappingTests(unittest.TestCase):
    def test_related_entity_mapping_is_reported_without_external_content_claim(self):
        import test_trilium_mapping as mappings
        f=mappings.TriliumMappingTests();f.setUp();self.addCleanup(f.doCleanups)
        source=f.store.record_source(f.session,f.scope,system='fictional',external_id='impact',content='Fictional relation evidence',operation_id='impact-source')
        f.store.create_assertion(f.session,f.scope,body={'text':'Fictional entity attribute','subject_id':f.entity,'predicate':'has_label','object_value':{'type':'string','value':'fictional'}},source_id=source['source_id'],source_revision=1,operation_id='impact-assertion')
        before=f.store.db.total_changes
        result=Forgetting(f.store).source_impact(f.session,f.scope,source_id=source['source_id'])
        self.assertEqual(result['known_related_trilium_mappings'],1)
        self.assertEqual(result['coverage']['plugin_mirror_content'],'not_inspected')
        self.assertEqual(f.store.db.total_changes,before)
