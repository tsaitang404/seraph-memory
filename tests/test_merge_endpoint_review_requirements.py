"""Public merge previews describe exact native knowledge reviews without granting writes."""
import unittest
from unittest.mock import patch
from seraph_platform import PlatformError
from seraph_platform.core import digest,encode,request_authority
from seraph_platform.interpretation_decision import verify
from seraph_platform.trust import EvidenceTrust
import test_merge_fixed_counterpart as fixtures


class MergeEndpointReviewRequirementTests(unittest.TestCase):
    def setUp(self):
        self.h=fixtures.MergeFixedCounterpartTests();self.addCleanup(self.h.doCleanups);self.h.setUp()
        self.f=self.h.f;self.store=self.h.store;self.aid=self.h.aid
        record=self.store.get_assertion(self.f.admin,self.f.scope,self.aid)
        with self.store.transaction():self.h.api._capture_in_transaction(self.f.admin,self.f.scope,assertion_id=self.aid,assertion_revision=2,
            expected_body_fingerprint=digest(record['body']),basis_digest='synthetic-merge-review-needed',operation_id='fix-merge-source')

    def plan(self):return self.h.h.preview()

    def requirement(self,plan=None):
        items=(plan or self.plan())['knowledge_endpoint_reviews']['items']
        return next(row for row in items if row['assertion_id']==self.aid)

    def approve(self,item):
        source=self.store.record_source(self.f.admin,self.f.scope,system='manual.endpoint-review',external_id='merge-current-endpoint',
            content=encode(item['review_template']),operation_id='merge-endpoint-review-source')
        EvidenceTrust(self.store).source_attest(self.f.admin,self.f.scope,source['source_id'],source_revision=1,expected_attestation_revision=0,
            status='verified',origin_family='manual-merge-endpoint-review',origin_ref='synthetic://merge-endpoint-review',reason='Synthetic independently checked current meaning',operation_id='merge-endpoint-review-attest')
        return dict(source_id=source['source_id'],source_revision=1,fields=item['fields'])

    def body(self,item):
        record=self.store.get_assertion(self.f.admin,self.f.scope,self.aid,item['assertion_revision'])
        return {**record['body'],**item['proposed_endpoints']}

    def test_exact_template_is_read_only_stable_and_does_not_unlock_merge(self):
        before=self.store.db.total_changes;plan=self.plan();item=self.requirement(plan)
        self.assertEqual(item['assertion_revision'],2);self.assertEqual(item['fields'],['subject_id'])
        self.assertEqual(item['proposed_endpoints']['subject_id'],self.h.h.h.ids[1])
        self.assertEqual(item['proposed_endpoints']['object_entity_id'],self.h.outside[1])
        self.assertEqual(item['review_template']['schema'],'seraph.current-endpoint-review/1')
        self.assertFalse(plan['execution_available']);self.assertFalse(item['review_is_approval'])
        self.assertFalse(plan['knowledge_endpoint_reviews']['sources_created'])
        self.assertEqual(self.plan(),plan);self.assertEqual(self.store.db.total_changes,before)

    def test_preview_works_with_admin_read_ceiling_without_write_accept(self):
        with request_authority([self.f.scope],{'admin','read'}):
            item=self.requirement();self.assertEqual(item['assertion_revision'],2)

    def test_template_matches_existing_native_review_verifier(self):
        item=self.requirement();ref=self.approve(item);before=self.store.db.total_changes
        with self.store.transaction(read_only=True):proof=verify(self.store,self.f.admin,self.f.scope,self.aid,2,self.body(item),ref)
        self.assertEqual(proof['source_id'],ref['source_id']);self.assertEqual(self.store.db.total_changes,before)
        plan=self.plan();self.assertFalse(plan['execution_available'])
        with self.assertRaises(PlatformError):self.h.h.apply(plan_digest=plan['plan_digest'])

    def test_target_revision_change_invalidates_the_old_endpoint_review(self):
        item=self.requirement();ref=self.approve(item);target=self.h.h.h.ids[1]
        self.store.revise_entity(self.f.admin,self.f.scope,target,name='Synthetic revised merge target',description='',expected_revision=1,
            reason='Synthetic target changed after review',operation_id='change-merge-review-target')
        with self.store.transaction(read_only=True),self.assertRaises(PlatformError) as error:
            verify(self.store,self.f.admin,self.f.scope,self.aid,2,self.body(item),ref)
        self.assertEqual(error.exception.code,'INTERPRETATION_REVIEW_REQUIRED')

    def test_old_fixed_revisions_are_preservation_requirements_not_current_reviews(self):
        # A native ordinary revision preserves both current fixed endpoints.
        record=self.store.get_assertion(self.f.admin,self.f.scope,self.aid);ref=self.h.h.h.evidence
        self.store.revise_assertion(self.f.admin,self.f.scope,self.aid,body={**record['body'],'text':'Synthetic later wording'},source_id=ref['source_id'],source_revision=1,
            expected_revision=2,reason='Synthetic wording revision',operation_id='review-wording-v3')
        data=self.plan()['knowledge_endpoint_reviews'];current=self.requirement({'knowledge_endpoint_reviews':data})
        self.assertEqual(current['assertion_revision'],3)
        self.assertTrue(any(row['assertion_id']==self.aid and row['assertion_revision']==2 and row['action']=='preserve_historical_meaning' for row in data['historical_preservation']))

    def test_requirements_return_no_knowledge_text_or_sources_and_budget_is_complete(self):
        plan=self.plan();data=plan['knowledge_endpoint_reviews']
        self.assertNotIn('Synthetic fixed counterpart relation',encode(data))
        with patch('seraph_platform.entity_merge_endpoint_reviews.encode',return_value='x'*524289):
            with self.assertRaises(PlatformError) as error:self.plan()
        self.assertEqual(error.exception.code,'MERGE_PREVIEW_LIMIT')
