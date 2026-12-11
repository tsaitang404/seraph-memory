"""Live endpoint approvals gate actual automatic L3 and active descendants."""
import unittest
from seraph_platform import PlatformError
from seraph_platform.core import encode
from seraph_platform.promotion import Promotion
from seraph_platform.review import KnowledgeReview
from seraph_platform.trust import EvidenceTrust
from seraph_platform.identity_evidence_revision import revise_candidate
from seraph_platform.endpoint_review_dependencies import check,SQL
from seraph_platform.entity_redirects import EntityRedirects
import test_interpretation_decision as fixtures


class EndpointReviewDependencyTests(unittest.TestCase):
    def setUp(self):
        self.h=fixtures.InterpretationDecisionTests();self.addCleanup(self.h.doCleanups);self.h.setUp()
        self.f=self.h.f;self.store=self.h.store;self.aid=self.h.aid;self.review=self.h.source();self.h.apply(self.review)
        self.promotion=Promotion(self.store);self.trust=EvidenceTrust(self.store)
        refs=self.store.get_assertion(self.f.admin,self.f.scope,self.aid)['evidence']
        for index,ref in enumerate(refs):self.attest(ref,'fact:'+str(index))
        self.promotion.policy_configure(self.f.admin,self.f.scope,values=dict(enabled=True,min_confidence=.95,min_independent_sources=1,require_structured=True),
            expected_revision=0,reason='Synthetic endpoint policy',operation_id='endpoint-dependency-policy')
        self.assess(2)
    def attest(self,ref,operation):
        self.trust.source_attest(self.f.admin,self.f.scope,ref['source_id'],source_revision=ref['source_revision'],expected_attestation_revision=0,
            status='verified',origin_family='synthetic-'+operation.replace(':','-'),origin_ref='synthetic://'+operation,reason='Synthetic independent fact evidence',operation_id='attest:'+operation)
    def assess(self,version):
        refs=self.store.get_assertion(self.f.admin,self.f.scope,self.aid,version)['evidence'];api=KnowledgeReview(self.store)
        api.assess(self.f.admin,self.f.scope,self.aid,assertion_revision=version,expected_review_revision=api.get(self.f.admin,self.f.scope,self.aid)['review_revision'],
            status='verified',confidence=1,evidence=refs,reason='Synthetic qualified fact review',operation_id='endpoint-dependency-confidence:'+str(version))
    def revoke(self):
        self.trust.source_attest(self.f.admin,self.f.scope,self.review['source_id'],source_revision=1,expected_attestation_revision=1,status='disputed',
            origin_family='manual-endpoint-review',origin_ref='synthetic://endpoint-review',reason='Synthetic endpoint review revoked',operation_id='revoke-dependent-review')
    def dependencies(self,version):
        with self.store.transaction(read_only=True):return check(self.store,self.f.agent,self.f.scope,self.aid,version)
    def inherit(self):
        record=self.store.get_assertion(self.f.admin,self.f.scope,self.aid)
        with self.store.transaction():revise_candidate(self.store,self.f.admin,self.f.scope,assertion_id=self.aid,body=record['body'],evidence=record['evidence'],
            expected_revision=2,reason='Synthetic same-identity descendant',revision_operation_id='dependent-v3',attachment_operation_prefix='dependent-edge:',registration_operation_id='dependent-inheritance')
        self.assess(3)

    def test_active_review_allows_qualified_native_automatic_acceptance(self):
        report=self.promotion.check(self.f.agent,self.f.scope,self.aid)
        self.assertTrue(report['ready']);self.assertEqual(report['endpoint_reviews']['required_revisions'],[2])
        self.assertEqual(self.store.get_accepted(self.f.admin,self.f.scope,self.aid)['revision'],2)

    def test_revoked_review_blocks_promotion_and_disputes_only_managed_acceptance(self):
        self.revoke();report=self.promotion.check(self.f.agent,self.f.scope,self.aid)
        self.assertFalse(report['ready']);self.assertIn('ENDPOINT_REVIEW_INACTIVE',report['reasons'])
        result=self.promotion.apply(self.f.admin,self.f.scope,self.aid);self.assertEqual(result['action'],'disputed')
        self.assertEqual(self.store.db.execute('SELECT status FROM acceptances WHERE assertion_id=?',(self.aid,)).fetchone()[0],'disputed')

    def test_active_identity_descendant_keeps_required_review_from_parent(self):
        self.inherit();self.assertEqual(self.dependencies(3)['required_revisions'],[2]);self.revoke()
        report=self.promotion.check(self.f.agent,self.f.scope,self.aid)
        self.assertEqual(report['endpoint_reviews']['inactive_revisions'],[2]);self.assertFalse(report['ready'])
        self.assertEqual(self.promotion.apply(self.f.admin,self.f.scope,self.aid)['action'],'disputed')

    def test_independent_current_revision_does_not_inherit_old_approval_requirement(self):
        record=self.store.get_assertion(self.f.admin,self.f.scope,self.aid)
        source=self.store.record_source(self.f.admin,self.f.scope,system='synthetic.fresh',external_id='independent',content='Synthetic fresh independent fact',operation_id='independent-endpoint-source')
        ref=dict(source_id=source['source_id'],source_revision=1);self.attest(ref,'fresh-fact')
        self.store.revise_assertion(self.f.admin,self.f.scope,self.aid,body=record['body'],source_id=ref['source_id'],source_revision=1,
            expected_revision=2,reason='Synthetic independent current fact',operation_id='independent-endpoint-v3')
        self.assess(3);self.revoke()
        self.assertEqual(self.dependencies(3)['required_revisions'],[]);self.assertTrue(self.promotion.check(self.f.agent,self.f.scope,self.aid)['ready'])

    def test_existing_promotion_worker_finds_review_source_outside_fact_evidence(self):
        self.revoke()
        for _ in range(60):
            result=self.promotion.run_one(self.f.admin,self.f.scope)
            if result['state']=='idle':break
        else:self.fail('Synthetic promotion queue did not settle')
        self.assertEqual(self.store.db.execute('SELECT status FROM acceptances WHERE assertion_id=?',(self.aid,)).fetchone()[0],'disputed')

    def test_target_alias_event_rechecks_automatic_acceptance(self):
        with self.store.transaction():EntityRedirects(self.store)._append_in_transaction(self.f.admin,self.f.scope,source_id=self.h.ids['a'],target_id=self.h.ids['root'],
            state='active',expected_redirect_revision=2,expected_source_revision=1,expected_target_revision=1,
            reason='Synthetic changed approved target',operation_id='dependency-target-changed')
        report=self.promotion.check(self.f.agent,self.f.scope,self.aid)
        self.assertIn('ENDPOINT_REVIEW_INACTIVE',report['reasons']);self.assertEqual(self.promotion.apply(self.f.admin,self.f.scope,self.aid)['action'],'disputed')

    def test_malformed_binding_cannot_be_mistaken_for_no_approval(self):
        with self.store.transaction():
            guard=self.store.db.execute("SELECT sql FROM sqlite_master WHERE name='immutable_operations_update'").fetchone()[0]
            self.store.db.execute('DROP TRIGGER immutable_operations_update')
            self.store.db.execute("UPDATE operations SET result_json='broken' WHERE operation_id GLOB 'endpoint-review-binding:*'")
            self.store.db.execute(guard)
        before=self.store.db.total_changes
        with self.assertRaises(PlatformError) as error:self.promotion.check(self.f.agent,self.f.scope,self.aid)
        self.assertEqual(error.exception.code,'MAPPING_INTEGRITY');self.assertEqual(before,self.store.db.total_changes)

    def test_exact_binding_lookup_uses_native_index(self):
        plan=' '.join(str(tuple(r)) for r in self.store.db.execute('EXPLAIN QUERY PLAN '+SQL,(self.f.scope,self.f.scope,self.aid)))
        self.assertIn('endpoint_review_bindings',plan);self.assertIn('SEARCH',plan)

    def test_manual_acceptance_is_not_overwritten_by_automatic_reassessment(self):
        old=self.store.db.execute('SELECT revision FROM acceptances WHERE assertion_id=?',(self.aid,)).fetchone()[0]
        self.store.accept(self.f.admin,self.f.scope,self.aid,assertion_revision=2,expected_assertion_revision=2,
            expected_acceptance_revision=old,reason='Synthetic explicit manual acceptance',operation_id='manual-reviewed-endpoint-acceptance')
        self.revoke();before=tuple(self.store.db.execute('SELECT * FROM acceptances WHERE assertion_id=?',(self.aid,)).fetchone())
        self.assertEqual(self.promotion.apply(self.f.admin,self.f.scope,self.aid)['action'],'blocked')
        self.assertEqual(tuple(self.store.db.execute('SELECT * FROM acceptances WHERE assertion_id=?',(self.aid,)).fetchone()),before)


if __name__=='__main__':unittest.main()
