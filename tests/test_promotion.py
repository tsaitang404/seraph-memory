"""Guarded promotion over synthetic reviewed sources and stable entity identities."""
import unittest
from test_retrieval import RetrievalTests
from seraph_platform import PlatformError
from seraph_platform.trust import EvidenceTrust
from seraph_platform.promotion import Promotion
from seraph_platform.review import KnowledgeReview
from seraph_platform.archives import SourceArchives


class PromotionTests(RetrievalTests):
    def setUp(self):
        super().setUp()
        self.trust=EvidenceTrust(self.store);self.promotion=Promotion(self.store)
        self.entities=[]
        for key,kind in [('service','service'),('host','host')]:
            entity=self.store.create_entity(self.admin,self.scope,namespace='inventory',external_key=key,type_key=kind,name=key,operation_id='entity-'+key)
            self.entities.append(entity['entity_id'])
        self.a=self.store.record_source(self.admin,self.scope,system='primary',external_id='doc-a',content='Engineering record A: service runs on host.',operation_id='source-a')
        self.b=self.store.record_source(self.admin,self.scope,system='primary',external_id='doc-b',content='Independent inventory B confirms deployment.',operation_id='source-b')
        self.body={'text':'Service runs on host.','subject_id':self.entities[0],'predicate':'runs_on','object_entity_id':self.entities[1]}
        self.fact=self.store.create_assertion(self.admin,self.scope,body=self.body,source_id=self.a['source_id'],source_revision=1,operation_id='fact-a')
        self.store.create_assertion(self.admin,self.scope,body=self.body,source_id=self.b['source_id'],source_revision=1,operation_id='fact-b')
        self.id=self.fact['assertion_id']

    def identities(self):
        for key,entity in zip(('service','host'),self.entities):
            self.trust.identity_attest(self.admin,self.scope,entity,entity_revision=1,expected_attestation_revision=0,status='verified',namespace='inventory',external_key=key,reason='Verified resource ID',operation_id='identity-'+key)

    def attest(self,source,family,*,expected=0,status='verified',parents=None):
        return self.trust.source_attest(self.admin,self.scope,source['source_id'],source_revision=source['revision'],expected_attestation_revision=expected,status=status,
            origin_family=family,origin_ref='record://'+family,parents=parents,reason='Origin investigated',operation_id=f'attest:{source["source_id"]}:{expected}')

    def assess(self,**kwargs):
        values=dict(assertion_revision=1,expected_review_revision=0,status='verified',confidence=.99,
            evidence=[{'source_id':s['source_id'],'source_revision':s['revision']} for s in (self.a,self.b)],reason='Evidence checked',operation_id='review')
        values.update(kwargs)
        return KnowledgeReview(self.store).assess(self.admin,self.scope,self.id,**values)

    def ready(self):
        self.identities();self.attest(self.a,'engineering');self.attest(self.b,'inventory');self.assess()

    def drain(self):
        for _ in range(12):
            if self.promotion.run_one(self.admin,self.scope)['state']=='idle':break

    def test_reviewed_independent_sources_and_identities_promote_automatically(self):
        self.ready()
        self.assertEqual(self.store.db.execute('SELECT status FROM acceptances WHERE assertion_id=?',(self.id,)).fetchone()[0],'accepted')
        self.assertEqual(self.search('Service',layer='L3')['total'],1)
        self.assertEqual(self.promotion.check(self.agent,self.scope,self.id)['independent_sources'],2)
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM promotion_records').fetchone()[0],1)
        self.assess()
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM promotion_records').fetchone()[0],1)

    def test_managed_recall_shares_structural_source_checks_within_snapshot_only(self):
        from unittest.mock import patch
        from seraph_platform.retrieval import Retrieval
        self.ready()
        for number in range(3):
            body={**self.body,'text':'Service shared managed '+str(number),'predicate':'observed_'+str(number)}
            for i,source in enumerate((self.a,self.b)):
                claim=self.store.create_assertion(self.admin,self.scope,body=body,
                    source_id=source['source_id'],source_revision=1,operation_id=f'shared-managed-{number}-{i}')
            KnowledgeReview(self.store).assess(self.admin,self.scope,claim['assertion_id'],
                assertion_revision=1,expected_review_revision=0,status='verified',confidence=.99,
                evidence=[{'source_id':v['source_id'],'source_revision':1} for v in (self.a,self.b)],
                reason='Synthetic shared evidence',operation_id='shared-managed-review-'+str(number))
        original=Retrieval._source_eligible;before=self.store.db.total_changes
        original_candidate=Promotion._source_candidate
        with patch.object(Promotion,'_source_candidate',autospec=True,side_effect=original_candidate) as candidates, \
             patch.object(Retrieval,'_source_eligible',autospec=True,side_effect=original) as checked:
            result=self.search('Service',layer='L3')
            self.assertEqual(candidates.call_count,2)
            self.assertEqual(result['total'],4)
            self.assertEqual(checked.call_count,2)
        self.assertEqual(self.store.db.total_changes,before)
        with patch.object(Retrieval,'_source_eligible',autospec=True,side_effect=original) as checked:
            self.assertEqual(self.search('Service',layer='L3'),result)
            self.assertEqual(checked.call_count,2)
        self.attest(self.a,'engineering',expected=1,status='retracted')
        self.assertEqual(self.search('Service',layer='L3')['total'],0)
        self.attest(self.a,'engineering',expected=2)
        restored=self.search('Service',layer='L3')
        self.assertEqual(restored['items'],result['items'])
        self.assertEqual(restored['total'],result['total'])
        self.assertGreater(restored['watermark'],result['watermark'])

    def test_source_provenance_reuse_does_not_share_review_membership_or_escape_query(self):
        from unittest.mock import patch
        self.ready()
        unreviewed={**self.body,'predicate':'unreviewed','text':'Service unreviewed counterpart'}
        for number,source in enumerate((self.a,self.b)):
            other=self.store.create_assertion(self.admin,self.scope,body=unreviewed,
                source_id=source['source_id'],source_revision=1,operation_id='unreviewed-'+str(number))['assertion_id']
        with self.store.transaction(read_only=True):
            cache={}
            expected=self.promotion.check(self.agent,self.scope,self.id)
            self.assertEqual(self.promotion.check(self.agent,self.scope,self.id,_source_provenance=cache),expected)
            self.assertEqual(len(cache),2)
            before=dict(cache)
            report=self.promotion.check(self.agent,self.scope,other,_source_provenance=cache)
            self.assertEqual(report['eligible_sources'],[])
            self.assertEqual({v['reason'] for v in report['excluded_sources']},{'NOT_REVIEWED_EVIDENCE'})
            self.assertFalse(report['ready'])
            self.assertEqual(cache,before)
        original=Promotion._source_candidate
        with patch.object(Promotion,'_source_candidate',autospec=True,side_effect=original) as checked:
            for _ in range(2):self.promotion.check(self.agent,self.scope,self.id)
            self.assertEqual(checked.call_count,4)

    def test_promotion_identity_state_preserves_guards_without_display_key_scan(self):
        self.ready()
        expected=self.promotion.check(self.agent,self.scope,self.id)
        statements=[]
        self.store.db.set_trace_callback(statements.append)
        try:self.assertEqual(self.promotion.check(self.agent,self.scope,self.id),expected)
        finally:self.store.db.set_trace_callback(None)
        self.assertFalse(any('FROM entity_keys' in sql for sql in statements))
        detail=self.trust.identity_get(self.agent,self.scope,self.entities[0])
        self.assertEqual(detail['keys'],[{'namespace':'inventory','external_key':'service'}])
        self.assertEqual(detail['status'],'verified')
        self.store.revise_entity(self.admin,self.scope,self.entities[0],name='Changed identity',description='',
            expected_revision=1,reason='Synthetic revision',operation_id='identity-state-edit')
        self.assertIn('ENTITY_IDENTITY_UNVERIFIED',self.promotion.check(self.agent,self.scope,self.id)['reasons'])
        self.assertEqual(self.trust.identity_get(self.agent,self.scope,self.entities[0])['status'],'unverified')
        self.store.set_grants(self.admin,self.agent.principal_id,self.scope,[])
        with self.assertRaises(PlatformError):self.promotion.check(self.agent,self.scope,self.id)
        with self.assertRaises(PlatformError):self.trust.identity_get(self.agent,self.scope,self.entities[0])

    def test_recall_policy_snapshot_is_shared_only_for_current_query(self):
        from unittest.mock import patch
        from seraph_platform.automation import AutomationPolicy
        from seraph_platform.predicate_policy import PredicatePolicy
        self.ready()
        for number in range(3):
            body={**self.body,'text':'Service policy snapshot '+str(number),'predicate':'snapshot_'+str(number)}
            for i,source in enumerate((self.a,self.b)):
                claim=self.store.create_assertion(self.admin,self.scope,body=body,
                    source_id=source['source_id'],source_revision=1,operation_id=f'policy-claim-{number}-{i}')
            KnowledgeReview(self.store).assess(self.admin,self.scope,claim['assertion_id'],
                assertion_revision=1,expected_review_revision=0,status='verified',confidence=.99,
                evidence=[{'source_id':v['source_id'],'source_revision':1} for v in (self.a,self.b)],
                reason='Synthetic policy snapshot',operation_id='policy-review-'+str(number))
        before=self.store.db.total_changes
        for _ in range(2):
            with patch.object(Promotion,'_policy',autospec=True,side_effect=Promotion._policy) as promote, \
                 patch.object(AutomationPolicy,'_read',autospec=True,side_effect=AutomationPolicy._read) as auto, \
                 patch.object(PredicatePolicy,'_read',autospec=True,side_effect=PredicatePolicy._read) as predicate:
                result=self.search('Service',layer='L3')
                self.assertEqual(result['total'],4)
                self.assertEqual((promote.call_count,auto.call_count,predicate.call_count),(1,1,1))
        self.assertEqual(self.store.db.total_changes,before)
        values={**self.promotion._policy(self.scope)['values'],'min_confidence':1}
        self.promotion.policy_configure(self.admin,self.scope,values=values,expected_revision=0,
            reason='Synthetic stricter threshold',operation_id='snapshot-stricter')
        self.assertEqual(self.search('Service',layer='L3')['total'],0)
        self.promotion.policy_configure(self.admin,self.scope,values={**values,'min_confidence':.95},expected_revision=1,
            reason='Synthetic restore threshold',operation_id='snapshot-restore')
        self.assertEqual(self.search('Service',layer='L3')['items'],result['items'])
        AutomationPolicy(self.store).configure(self.admin,self.scope,values={'auto_verify':True,'verify_below':1},
            expected_revision=0,reason='Synthetic verification threshold',operation_id='snapshot-verification')
        self.assertEqual(self.search('Service',layer='L3')['total'],0)

    def test_high_score_alone_never_promotes_without_provenance(self):
        self.assess()
        report=self.promotion.check(self.agent,self.scope,self.id)
        self.assertFalse(report['ready'])
        self.assertIn('ENTITY_IDENTITY_UNVERIFIED',report['reasons'])
        self.assertIn('INDEPENDENT_EVIDENCE_REQUIRED',report['reasons'])
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM acceptances').fetchone()[0],0)

    def test_same_family_and_explicit_copy_are_not_independent(self):
        self.identities();self.attest(self.a,'same-author');self.attest(self.b,'same-author');self.assess()
        self.assertEqual(self.promotion.check(self.agent,self.scope,self.id)['independent_sources'],1)
        self.attest(self.b,'claimed-new-family',expected=1,parents=[{'source_id':self.a['source_id'],'source_revision':1}])
        self.assertEqual(self.promotion.check(self.agent,self.scope,self.id)['independent_sources'],1)
        self.drain()
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM acceptances').fetchone()[0],0)

    def test_retracted_provenance_stops_recall_before_background_dispute(self):
        self.ready()
        self.attest(self.a,'engineering',expected=1,status='retracted')
        self.assertEqual(self.search('Service',layer='L3')['total'],0)
        self.drain()
        self.assertEqual(self.store.db.execute('SELECT status FROM acceptances WHERE assertion_id=?',(self.id,)).fetchone()[0],'disputed')
        self.attest(self.a,'engineering',expected=2)
        self.drain()
        self.assertEqual(self.store.db.execute('SELECT status FROM acceptances WHERE assertion_id=?',(self.id,)).fetchone()[0],'accepted')

    def test_manual_retraction_is_never_automatically_reversed(self):
        self.ready()
        self.store.accept(self.admin,self.scope,self.id,assertion_revision=1,expected_assertion_revision=1,expected_acceptance_revision=1,status='retracted',reason='User withdrew knowledge',operation_id='manual-retract')
        self.assertEqual(self.promotion.apply(self.admin,self.scope,self.id)['action'],'manual_hold')
        self.drain()
        self.assertEqual(self.store.db.execute('SELECT status FROM acceptances WHERE assertion_id=?',(self.id,)).fetchone()[0],'retracted')

    def test_only_reviewed_evidence_counts_and_entity_edits_need_reverification(self):
        self.identities();self.attest(self.a,'engineering');self.attest(self.b,'inventory')
        self.assess(evidence=[{'source_id':self.a['source_id'],'source_revision':1}])
        self.assertEqual(self.promotion.check(self.agent,self.scope,self.id)['independent_sources'],1)
        self.store.revise_entity(self.admin,self.scope,self.entities[0],name='Renamed service',description='',expected_revision=1,reason='Edit',operation_id='rename')
        self.assertIn('ENTITY_IDENTITY_UNVERIFIED',self.promotion.check(self.agent,self.scope,self.id)['reasons'])

    def test_sources_with_equal_content_and_archive_versions_are_coalesced(self):
        self.identities()
        origin=self.store.record_source(self.admin,self.scope,system='memory.l1/1',external_id='cache',content='Original observation.',operation_id='origin-1')
        archives=SourceArchives(self.store)
        a=archives.ensure(self.admin,self.scope,origin['source_id'],1)
        self.store.record_source(self.admin,self.scope,system='memory.l1/1',external_id='cache',content='Later observation.',expected_revision=1,operation_id='origin-2')
        b=archives.ensure(self.admin,self.scope,origin['source_id'],2)
        for key in (a,b):self.store.create_assertion(self.admin,self.scope,body=self.body,source_id=key,source_revision=1,operation_id='attach-'+key)
        self.attest({'source_id':a,'revision':1},'archive-a');self.attest({'source_id':b,'revision':1},'archive-b')
        self.assess(evidence=[{'source_id':key,'source_revision':1} for key in (a,b)])
        self.assertEqual(self.promotion.check(self.agent,self.scope,self.id)['independent_sources'],1)

    def test_cycles_and_unprivileged_attestations_are_rejected(self):
        self.attest(self.a,'a');self.attest(self.b,'b',parents=[{'source_id':self.a['source_id'],'source_revision':1}])
        with self.assertRaises(PlatformError):self.attest(self.a,'a',expected=1,parents=[{'source_id':self.b['source_id'],'source_revision':1}])
        with self.assertRaises(PlatformError):
            self.trust.source_attest(self.agent,self.scope,self.a['source_id'],source_revision=1,expected_attestation_revision=1,status='verified',origin_family='fake',origin_ref='fake',reason='Self certify',operation_id='self')
        with self.assertRaises(PlatformError):self.promotion.apply(self.agent,self.scope,self.id)

    def test_identical_content_in_different_containers_is_one_family(self):
        self.identities()
        self.b=self.store.record_source(self.admin,self.scope,system='primary',external_id='doc-b',content='Engineering record A: service runs on host.',expected_revision=1,operation_id='same-content-b')
        self.store.create_assertion(self.admin,self.scope,body=self.body,source_id=self.b['source_id'],source_revision=2,operation_id='attach-b2')
        self.attest(self.a,'container-a');self.attest(self.b,'container-b');self.assess()
        report=self.promotion.check(self.agent,self.scope,self.id)
        self.assertEqual(len(report['eligible_sources']),2)
        self.assertEqual(report['independent_sources'],1)

    def test_transitive_parent_families_count_even_when_parent_is_not_selected_evidence(self):
        self.identities();self.attest(self.a,'canonical-origin')
        self.attest(self.b,'copy-container',parents=[{'source_id':self.a['source_id'],'source_revision':1}])
        third=self.store.record_source(self.admin,self.scope,system='primary',external_id='doc-c',content='Another container from the same canonical author.',operation_id='source-c')
        self.store.create_assertion(self.admin,self.scope,body=self.body,source_id=third['source_id'],source_revision=1,operation_id='attach-c')
        self.attest(third,'canonical-origin')
        self.assess(evidence=[{'source_id':s['source_id'],'source_revision':s['revision']} for s in (self.b,third)])
        self.assertEqual(self.promotion.check(self.agent,self.scope,self.id)['independent_sources'],1)

    def test_model_derived_summary_never_becomes_independent_evidence(self):
        from seraph_platform.cache import MemoryCache
        from seraph_platform.models import ModelConfiguration
        from test_memory_cache import CompressionFixture
        from test_model_transport import configuration
        self.identities();self.attest(self.a,'primary-a')
        ModelConfiguration(self.store).configure(self.admin,self.scope,values=configuration(),expected_revision=0,reason='Synthetic compression',operation_id='model')
        cache=MemoryCache(self.store,transport=CompressionFixture())
        created=cache.create(self.admin,self.scope,name='memory/WORK.md',content='Keep this decision. '+('Transient detail. '*12),capacity_chars=100,operation_id='cache')
        from seraph_platform.extraction import Extraction
        from test_extraction import FixtureLanguage
        self.assertEqual(Extraction(self.store,transport=FixtureLanguage()).run_one(self.admin,self.scope)['state'],'succeeded')
        self.assertEqual(cache.run_one(self.admin,self.scope)['state'],'succeeded')
        summary=cache.get(self.admin,self.scope,created['cache_id'])
        source={'source_id':summary['source_id'],'revision':summary['source_revision']}
        self.store.create_assertion(self.admin,self.scope,body=self.body,source_id=source['source_id'],source_revision=source['revision'],operation_id='attach-derived')
        self.attest(source,'claimed-independent-model')
        self.assess(evidence=[{'source_id':s['source_id'],'source_revision':s['revision']} for s in (self.a,source)])
        report=self.promotion.check(self.agent,self.scope,self.id)
        self.assertEqual(report['independent_sources'],1)
        self.assertIn('MODEL_DERIVED_SOURCE',[r['reason'] for r in report['excluded_sources']])

    def test_disabling_auto_promotion_preserves_existing_acceptance_and_manual_policy(self):
        self.ready()
        from seraph_platform.promotion import DEFAULTS
        result=self.promotion.policy_configure(self.admin,self.scope,values={**DEFAULTS,'enabled':False},expected_revision=0,reason='Pause automation',operation_id='disable')
        self.assertEqual(result['revision'],1)
        self.assertEqual(self.promotion.apply(self.admin,self.scope,self.id)['action'],'disabled')
        self.assertEqual(self.search('Service',layer='L3')['total'],1)
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM promotion_records').fetchone()[0],1)

    def test_unprivileged_writer_cannot_rename_an_entity_used_by_l3(self):
        self.ready()
        self.store.set_grants(self.admin,self.agent.principal_id,self.scope,['read','write','work'])
        with self.assertRaises(PlatformError):self.store.revise_entity(self.agent,self.scope,self.entities[0],name='Poisoned label',description='',expected_revision=1,reason='Unauthorized L3 edit',operation_id='bad-rename')
        self.assertEqual(self.store.get_entity(self.admin,self.scope,self.entities[0])['current_revision'],1)

    def test_retracted_unselected_ancestor_invalidates_copied_evidence(self):
        self.identities();self.attest(self.a,'origin-a')
        self.attest(self.b,'copy-a',parents=[{'source_id':self.a['source_id'],'source_revision':1}])
        third=self.store.record_source(self.admin,self.scope,system='primary',external_id='third',content='Independent original C.',operation_id='source-third')
        self.attest(third,'origin-c')
        body={**self.body,'text':'Service connected to host.','predicate':'connected_to'}
        fact=self.store.create_assertion(self.admin,self.scope,body=body,source_id=self.b['source_id'],source_revision=1,operation_id='copied-fact-b')
        self.store.create_assertion(self.admin,self.scope,body=body,source_id=third['source_id'],source_revision=1,operation_id='copied-fact-c')
        KnowledgeReview(self.store).assess(self.admin,self.scope,fact['assertion_id'],assertion_revision=1,expected_review_revision=0,status='verified',confidence=.99,
            evidence=[{'source_id':s['source_id'],'source_revision':1} for s in (self.b,third)],reason='Checked',operation_id='review-copy')
        self.assertEqual(self.search('connected',layer='L3')['total'],1)
        self.attest(self.a,'origin-a',expected=1,status='retracted')
        self.assertEqual(self.search('connected',layer='L3')['total'],0)
        self.drain()
        self.assertEqual(self.store.db.execute('SELECT status FROM acceptances WHERE assertion_id=?',(fact['assertion_id'],)).fetchone()[0],'disputed')

    def test_omitted_parent_metadata_preserves_existing_derivation(self):
        self.attest(self.a,'a')
        parents=[{'source_id':self.a['source_id'],'source_revision':1}]
        self.attest(self.b,'b',parents=parents)
        self.attest(self.b,'b',expected=1,status='disputed')
        current=self.trust.source_get(self.agent,self.scope,self.b['source_id'])
        self.assertEqual(current['parents'],parents)
        self.assertTrue(current['lineage']['invalid_ancestor'])
        self.attest(self.b,'b',expected=2)
        self.assertEqual(self.trust.source_get(self.agent,self.scope,self.b['source_id'])['parents'],parents)

    def test_promotion_policy_recheck_is_versioned_bounded_and_preserves_history(self):
        self.ready()
        from seraph_platform.promotion import DEFAULTS
        values={**DEFAULTS,'min_confidence':1.}
        first=self.promotion.policy_configure(self.admin,self.scope,values=values,expected_revision=0,reason='Stricter rule',operation_id='strict-policy')
        self.assertEqual(first,self.promotion.policy_configure(self.admin,self.scope,values=values,expected_revision=0,reason='Stricter rule',operation_id='strict-policy'))
        with self.assertRaises(PlatformError):self.promotion.policy_configure(self.admin,self.scope,values=values,expected_revision=0,reason='Stale',operation_id='stale-policy')
        for _ in range(12):
            task=self.promotion.run_one(self.admin,self.scope,limit=1)
            if task['state']=='idle':break
            self.assertLessEqual(task['result']['processed'],1)
        self.assertEqual(self.store.db.execute('SELECT status FROM acceptances WHERE assertion_id=?',(self.id,)).fetchone()[0],'disputed')
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM promotion_records').fetchone()[0],2)


def load_tests(loader,tests,pattern):
    # Only local cases: inherited retrieval cases have their own module. Avoid a
    # hand-maintained name list silently excluding newly added promotion guards.
    return unittest.TestSuite(PromotionTests(name) for name in sorted(PromotionTests.__dict__)
                              if name.startswith('test_'))
