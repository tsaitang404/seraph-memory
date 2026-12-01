import copy
import unittest
import test_knowledge_views as fixtures
from seraph_platform import PlatformError,Session
from seraph_platform.forgetting_plan import ForgettingPlans
from seraph_platform.trust import EvidenceTrust


class ForgettingPlanTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.KnowledgeViewsTests();self.f.setUp();self.addCleanup(self.f.tearDown)
        self.now=1000.;self.f.store.clock=lambda:self.now;self.api=ForgettingPlans(self.f.store)
    def preview(self):return self.api.preview(self.f.owner,self.f.scope,source_id=self.f.source['source_id'])
    def check(self,review):return self.api.check(self.f.owner,self.f.scope,review=review)
    def test_review_is_metadata_only_read_only_and_not_execution(self):
        before=self.f.store.db.total_changes;r=self.preview();result=self.check(r)
        self.assertEqual(self.f.store.db.total_changes,before);self.assertTrue(result['matches_current_metadata'])
        self.assertEqual(r['expires_at']-r['observed_at'],300)
        self.assertNotIn(self.f.body['text'],str(r));self.assertNotIn('Original independently',str(r))
        self.assertFalse(result['execution_available']);self.assertFalse(result['deletion_authorized'])
        self.assertIn('backups',r['snapshot']['unresolved']);self.assertEqual(r['snapshot']['entities'],'preserve_shared_entities')
    def test_new_shared_evidence_invalidates_review_without_new_assertion_revision(self):
        f=self.f;r=self.preview()
        extra=f.store.record_source(f.owner,f.scope,system='fixture',external_id='other',content='Independent fictional input',operation_id='other-source')
        same=f.store.create_assertion(f.owner,f.scope,body=f.body,source_id=extra['source_id'],source_revision=1,operation_id='other-evidence')
        self.assertEqual(same['assertion_id'],f.claim);self.assertEqual(same['revision'],1)
        self.assertFalse(self.check(r)['matches_current_metadata'])
        current=self.preview()['snapshot'];self.assertTrue(current['shared_evidence_requires_manual_review'])
        self.assertEqual(current['assertions'][0]['other_source_revision_links'],1)
    def test_old_l3_and_new_l2_are_distinguished(self):
        self.f.accept();self.f.edit();r=self.preview()['snapshot']['assertions'][0]
        self.assertEqual(r['current_revision'],2);self.assertEqual(r['accepted_revision'],1)
        self.assertEqual(r['affects_current'],0);self.assertEqual(r['affects_accepted'],1)
    def test_tamper_scope_and_principal_cannot_reuse_review(self):
        r=self.preview();tampered=copy.deepcopy(r);tampered['expires_at']+=300
        with self.assertRaises(PlatformError):self.check(tampered)
        with self.assertRaises(PlatformError):self.api.check(self.f.owner,self.f.private,review=r)
        other=Session(self.f.store.provision_principal(self.f.owner,'Other administrator',admin=True))
        with self.assertRaises(PlatformError):self.api.check(other,self.f.scope,review=r)
    def test_expiry_and_clock_rollback_reject(self):
        r=self.preview();self.now=1300
        with self.assertRaises(PlatformError) as e:self.check(r)
        self.assertEqual(e.exception.code,'FORGETTING_REVIEW_EXPIRED')
        self.now=999
        with self.assertRaises(PlatformError):self.check(r)
    def test_restart_invalidates_ephemeral_signature(self):
        r=self.preview()
        with self.assertRaises(PlatformError):ForgettingPlans(self.f.store).check(self.f.owner,self.f.scope,review=r)
    def test_assertion_limit_blocks_complete_review(self):
        f=self.f;f.store.create_assertion(f.owner,f.scope,body={'text':'Second fictional claim'},source_id=f.source['source_id'],source_revision=1,operation_id='second')
        self.api.ASSERTION_LIMIT=1;r=self.preview()['snapshot']
        self.assertEqual(r['total_assertions'],2);self.assertEqual(len(r['assertions']),1)
        self.assertIn('ASSERTION_LIMIT',r['blockers']);self.assertFalse(r['execution_available'])
    def test_exact_descendant_revision_does_not_expand_to_unrelated_versions(self):
        f=self.f;child=f.store.record_source(f.owner,f.scope,system='fixture',external_id='child',content='Unrelated older content',operation_id='child')
        old=f.store.create_assertion(f.owner,f.scope,body={'text':'Unrelated older claim'},source_id=child['source_id'],source_revision=1,operation_id='old-child-claim')
        f.store.record_source(f.owner,f.scope,system='fixture',external_id='child',content='Derived newer content',expected_revision=1,operation_id='child-new')
        EvidenceTrust(f.store).source_attest(f.owner,f.scope,child['source_id'],source_revision=2,expected_attestation_revision=0,status='verified',origin_family='fixture',origin_ref='child',reason='Explicit provenance',operation_id='attest-child',parents=[{'source_id':f.source['source_id'],'source_revision':1}])
        new=f.store.create_assertion(f.owner,f.scope,body={'text':'Derived newer claim'},source_id=child['source_id'],source_revision=2,operation_id='new-child-claim')
        snapshot=self.preview()['snapshot'];ids={r['assertion_id'] for r in snapshot['assertions']}
        self.assertNotIn(old['assertion_id'],ids);self.assertIn(new['assertion_id'],ids)
        self.assertNotIn({'source_id':child['source_id'],'source_revision':1},snapshot['targets'])
    def test_invalid_review_shape_and_oversize_are_domain_errors(self):
        for invalid in (None,{}, {'extra':'x'*500001}):
            with self.assertRaises(PlatformError):self.check(invalid)
    def test_agent_tool_schema_declares_review_object_and_integer_budgets(self):
        from seraph_platform.service import ToolService
        tools={t['name']:t for t in ToolService(self.f.store,[]).descriptors()}
        schema=tools['source_forgetting_plan_check']['inputSchema']
        self.assertEqual(schema['properties']['review']['type'],'object');self.assertIn('review',schema['required'])
        props=tools['source_descendants']['inputSchema']['properties']
        for key,maximum in (('max_nodes',500),('max_edges',2000),('max_depth',40),('max_restore_candidates',10000)):
            self.assertEqual(props[key],{'type':'integer','minimum':1,'maximum':maximum})
    def test_credential_maintenance_ceiling_is_enforced(self):
        from seraph_platform.service import ToolService,Credential
        f=self.f;service=ToolService(f.store,[])
        args={'scope_id':f.scope,'source_id':f.source['source_id']}
        read=Credential('0'*64,f.owner.principal_id,frozenset([f.scope]),9999999999,permissions=frozenset(['read']))
        with self.assertRaises(PlatformError):service.call(read,'source_forgetting_plan_preview',args)
        maint=Credential('1'*64,f.owner.principal_id,frozenset([f.scope]),9999999999,permissions=frozenset(['maintenance']))
        review=service.call(maint,'source_forgetting_plan_preview',args)
        self.assertTrue(service.call(maint,'source_forgetting_plan_check',{'scope_id':f.scope,'review':review})['matches_current_metadata'])


class ForgettingPlanCompositionTests(unittest.TestCase):
    def test_vector_inventory_uses_exact_source_linked_assertions(self):
        import test_vector_index as vectors
        f=vectors.VectorTests();f.setUp();self.addCleanup(f.doCleanups)
        f.build();f.build(f.cat,operation='cat-vector')
        calls=f.transport.calls;before=f.store.db.total_changes
        plan=ForgettingPlans(f.store).preview(f.admin,f.scope,source_id=f.source['source_id'])
        self.assertEqual(plan['snapshot']['source_linked_vectors'],1)
        self.assertEqual(f.store.db.total_changes,before);self.assertEqual(f.transport.calls,calls)
    def test_cache_compression_and_restore_targets_are_composed_without_model_calls(self):
        import test_memory_cache as caches
        f=caches.CacheTests();f.setUp();self.addCleanup(f.doCleanups)
        created=f.create();f.cache.run_one(f.agent,f.scope)
        f.cache.restore(f.agent,f.scope,created['cache_id'],target_revision=1,expected_revision=2,reason='Restore original fixture',operation_id='restore-plan')
        source=f.store.db.execute('SELECT source_id FROM memory_caches WHERE id=?',(created['cache_id'],)).fetchone()[0]
        calls=f.transport.calls;before=f.store.db.total_changes
        snapshot=ForgettingPlans(f.store).preview(f.admin,f.scope,source_id=source)['snapshot']
        self.assertEqual(snapshot['related_l1_caches'],[{'cache_id':created['cache_id'],'current_revision':3,'affects_current':1}])
        self.assertIn('l1_restore',{e['kind'] for e in snapshot['lineage']['edges']})
        self.assertEqual(f.store.db.total_changes,before);self.assertEqual(f.transport.calls,calls)
