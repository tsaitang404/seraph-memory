"""Independent exact endpoint sources authorize candidate migration, never old acceptance."""
import unittest
from unittest.mock import patch
from seraph_platform import PlatformError
from seraph_platform.interpretation_decision import inspect
from seraph_platform.core import request_authority,encode,digest
import test_merge_endpoint_review_requirements as fixtures


class ReviewedMergeEndpointTests(unittest.TestCase):
    def setUp(self):
        self.h=fixtures.MergeEndpointReviewRequirementTests();self.addCleanup(self.h.doCleanups);self.h.setUp()
        self.f=self.h.f;self.store=self.h.store;self.aid=self.h.aid;self.public=self.h.h.h
        item=self.h.requirement();ref=self.h.approve(item)
        self.refs=[dict(assertion_id=self.aid,assertion_revision=2,**ref)]
        self.public.drain()

    def plan(self,reviews=None):return self.public.preview(endpoint_reviews=self.refs if reviews is None else reviews)

    def apply(self,**kw):
        args=dict(endpoint_reviews=self.refs,plan_digest=kw['plan_digest'] if 'plan_digest' in kw else self.plan()['plan_digest']);args.update(kw)
        return self.public.apply(**args)

    def test_reviewed_fixed_source_migrates_with_native_binding_and_compensates(self):
        old=self.h.h.meaning(2);plan=self.plan();self.assertTrue(plan['execution_available'])
        self.apply(plan_digest=plan['plan_digest'])
        current=self.h.h.meaning(3);self.assertFalse(current['endpoints']['subject_id']['pinned'])
        self.assertEqual(current['endpoints']['subject_id']['interpreted_entity_id'],self.public.h.ids[1])
        self.assertEqual(current['endpoints']['object_entity_id'],old['endpoints']['object_entity_id'])
        audit=inspect(self.store,self.f.admin,self.f.scope,self.aid,3)
        self.assertTrue(audit['native_binding_verified']);self.assertTrue(audit['current_applicability_proven'])
        self.assertEqual(self.h.h.meaning(2),old)
        self.public.drain();self.assertTrue(self.public.comp_plan()['execution_available']);self.public.compensate()
        self.assertEqual(self.h.h.meaning(4)['endpoints'],old['endpoints'])
        self.assertEqual(self.store.db.execute('SELECT accepted_revision FROM acceptances WHERE assertion_id=?',(self.aid,)).fetchone()[0],2)

    def test_missing_review_remains_blocked_and_extra_or_duplicate_review_is_rejected(self):
        self.assertFalse(self.plan([])['execution_available'])
        for refs in [self.refs*2,[{**self.refs[0],'assertion_revision':1}],[{**self.refs[0],'fields':['object_entity_id']}]]:
            with self.subTest(refs=refs),self.assertRaises(PlatformError):self.plan(refs)

    def test_review_source_revocation_before_apply_leaves_no_migration(self):
        plan=self.plan();ref=self.refs[0]
        from seraph_platform.trust import EvidenceTrust
        EvidenceTrust(self.store).source_attest(self.f.admin,self.f.scope,ref['source_id'],source_revision=1,expected_attestation_revision=1,status='disputed',
            origin_family='manual-merge-endpoint-review',origin_ref='synthetic://merge-endpoint-review',reason='Synthetic revoked review',operation_id='revoke-merge-endpoint')
        before=self.public.snapshot();anchors=self.h.h.anchors()
        with self.assertRaises(PlatformError):self.apply(plan_digest=plan['plan_digest'])
        self.assertEqual(self.public.snapshot(),before);self.assertEqual(self.h.h.anchors(),anchors)

    def test_late_public_failure_rolls_back_binding_copies_and_redirect(self):
        before=self.public.snapshot();anchors=self.h.h.anchors();original=self.store._event
        def event(*args,**kw):
            if args[1]=='entity_merge_command':raise RuntimeError('Synthetic reviewed merge failure')
            return original(*args,**kw)
        with patch.object(self.store,'_event',side_effect=event):
            with self.assertRaises(RuntimeError):self.apply()
        self.assertEqual(self.public.snapshot(),before);self.assertEqual(self.h.h.anchors(),anchors)

    def test_reviewed_plan_is_readable_with_admin_read_ceiling_but_not_executable(self):
        with request_authority([self.f.scope],{'read','admin'}):
            plan=self.plan();self.assertTrue(plan['execution_available'])
            with self.assertRaises(PlatformError):self.apply(plan_digest=plan['plan_digest'])

    def test_reviewed_key_collision_is_rejected_before_any_candidate_write(self):
        old=self.store.get_assertion(self.f.admin,self.f.scope,self.aid);ref=self.public.h.evidence
        self.store.create_assertion(self.f.admin,self.f.scope,body={**old['body'],'subject_id':self.public.h.ids[1]},source_id=ref['source_id'],source_revision=1,operation_id='reviewed-target-key-owner')
        plan=self.plan();self.assertFalse(plan['execution_available']);self.assertIn('ASSERTION_IDENTITY_COLLISION',plan['blockers'])
        before=self.public.snapshot()
        with self.assertRaises(PlatformError):self.apply(plan_digest=plan['plan_digest'])
        self.assertEqual(self.public.snapshot(),before)

    def test_reviewed_request_replay_keeps_exact_binding_and_history_readable(self):
        plan=self.plan();result=self.apply(plan_digest=plan['plan_digest']);before=self.public.snapshot();anchors=self.h.h.anchors()
        self.assertEqual(self.apply(plan_digest=plan['plan_digest']),result)
        self.assertEqual(self.public.snapshot(),before);self.assertEqual(self.h.h.anchors(),anchors)
        self.assertEqual(self.public.api.get(self.f.admin,self.f.scope,operation_id='public-merge')['record'],result)
        self.assertEqual(self.public.api.list(self.f.admin,self.f.scope)['items'],[result])

    def test_changed_source_attestation_requires_new_plan_even_when_still_verified(self):
        from seraph_platform.trust import EvidenceTrust
        plan=self.plan();ref=self.refs[0]
        EvidenceTrust(self.store).source_attest(self.f.admin,self.f.scope,ref['source_id'],source_revision=1,expected_attestation_revision=1,status='verified',
            origin_family='manual-merge-endpoint-review',origin_ref='synthetic://merge-endpoint-review',reason='Synthetic additional independent attestation',operation_id='reviewed-source-new-attestation')
        self.public.drain();before=self.public.snapshot()
        with self.assertRaises(PlatformError) as error:self.apply(plan_digest=plan['plan_digest'])
        self.assertEqual(error.exception.code,'REVISION_CONFLICT');self.assertEqual(self.public.snapshot(),before)

    def test_every_affected_current_version_requires_its_own_matching_review(self):
        from seraph_platform.trust import EvidenceTrust
        ref=self.public.h.evidence
        other=self.store.create_assertion(self.f.admin,self.f.scope,body=dict(text='Synthetic second fixed source',subject_id=self.public.h.ids[0],predicate='depends_on',object_entity_id=self.h.h.outside[0]),
            source_id=ref['source_id'],source_revision=1,operation_id='other-fixed-claim')['assertion_id']
        record=self.store.get_assertion(self.f.admin,self.f.scope,other)
        with self.store.transaction():self.h.h.api._capture_in_transaction(self.f.admin,self.f.scope,assertion_id=other,assertion_revision=1,
            expected_body_fingerprint=digest(record['body']),basis_digest='synthetic-other-fixed',operation_id='capture-other-fixed')
        plan=self.plan();self.assertFalse(plan['execution_available'])
        self.assertEqual(plan['reviewed_endpoint_migration']['missing_versions'],[dict(assertion_id=other,assertion_revision=1)])
        item=next(row for row in plan['knowledge_endpoint_reviews']['items'] if row['assertion_id']==other)
        source=self.store.record_source(self.f.admin,self.f.scope,system='manual.endpoint-review',external_id='other-reviewed-merge',content=encode(item['review_template']),operation_id='other-reviewed-source')
        EvidenceTrust(self.store).source_attest(self.f.admin,self.f.scope,source['source_id'],source_revision=1,expected_attestation_revision=0,status='verified',
            origin_family='manual-other-endpoint-review',origin_ref='synthetic://other-reviewed-merge',reason='Synthetic independent second endpoint review',operation_id='other-reviewed-attest')
        self.public.drain();refs=self.refs+[dict(assertion_id=other,assertion_revision=1,source_id=source['source_id'],source_revision=1,fields=item['fields'])]
        plan=self.plan(refs);self.assertTrue(plan['execution_available']);result=self.apply(endpoint_reviews=refs,plan_digest=plan['plan_digest'])
        self.assertEqual(self.store.get_assertion(self.f.admin,self.f.scope,other)['revision'],2)
        self.assertEqual(self.h.h.meaning(3)['endpoints']['subject_id']['interpreted_entity_id'],self.public.h.ids[1])
        before=self.public.snapshot();anchors=self.h.h.anchors()
        self.assertEqual(self.apply(endpoint_reviews=list(reversed(refs)),plan_digest=plan['plan_digest']),result)
        self.assertEqual(self.public.snapshot(),before);self.assertEqual(self.h.h.anchors(),anchors)

    def test_new_native_review_binding_governs_live_recall_after_later_manual_acceptance(self):
        from seraph_platform.review import KnowledgeReview
        from seraph_platform.retrieval import Retrieval
        from seraph_platform.trust import EvidenceTrust
        self.apply();review=KnowledgeReview(self.store);record=self.store.get_assertion(self.f.admin,self.f.scope,self.aid)
        review.assess(self.f.admin,self.f.scope,self.aid,assertion_revision=3,expected_review_revision=review.get(self.f.admin,self.f.scope,self.aid)['review_revision'],
            status='verified',confidence=.99,evidence=record['evidence'],reason='Synthetic later manual knowledge check',operation_id='manual-after-reviewed-merge')
        acceptance=self.store.db.execute('SELECT revision FROM acceptances WHERE assertion_id=?',(self.aid,)).fetchone()[0]
        self.store.accept(self.f.admin,self.f.scope,self.aid,assertion_revision=3,expected_assertion_revision=3,expected_acceptance_revision=acceptance,
            reason='Synthetic later manual acceptance',operation_id='accept-reviewed-v3')
        api=Retrieval(self.store)
        for layer in ('L2','L3'):self.assertIn(self.aid,[r['assertion_id'] for r in api.search(self.f.admin,self.f.scope,query='counterpart',layer=layer)['items']])
        EvidenceTrust(self.store).source_attest(self.f.admin,self.f.scope,self.refs[0]['source_id'],source_revision=1,expected_attestation_revision=1,status='disputed',
            origin_family='manual-merge-endpoint-review',origin_ref='synthetic://merge-endpoint-review',reason='Synthetic approval later revoked',operation_id='revoke-after-manual-acceptance')
        changes=self.store.db.total_changes
        for layer in ('L2','L3'):self.assertNotIn(self.aid,[r['assertion_id'] for r in api.search(self.f.admin,self.f.scope,query='counterpart',layer=layer)['items']])
        self.assertEqual(self.store.db.total_changes,changes)
        self.assertEqual(review.get(self.f.admin,self.f.scope,self.aid)['confidence'],.99)
        self.assertEqual(self.store.db.execute('SELECT status FROM acceptances WHERE assertion_id=?',(self.aid,)).fetchone()[0],'accepted')

    def test_reviewed_migration_uses_retained_meaning_when_original_literal_id_has_separated(self):
        from seraph_platform.entity_redirects import EntityRedirects
        from seraph_platform.trust import EvidenceTrust
        literal=self.store.create_entity(self.f.admin,self.f.scope,namespace='reviewed-separated',external_key='literal',type_key='host',name='Synthetic separated literal',operation_id='separated-literal')['entity_id']
        ref=self.public.h.evidence
        other=self.store.create_assertion(self.f.admin,self.f.scope,body=dict(text='Synthetic separated fixed subject',subject_id=literal,predicate='runs',object_entity_id=self.h.h.outside[1]),
            source_id=ref['source_id'],source_revision=1,operation_id='separated-fixed-claim')['assertion_id']
        with self.store.transaction():
            resolver=EntityRedirects(self.store)
            resolver._append_in_transaction(self.f.admin,self.f.scope,source_id=literal,target_id=self.public.h.ids[0],state='active',expected_redirect_revision=0,
                expected_source_revision=1,expected_target_revision=1,reason='Synthetic original alias meaning',operation_id='separated-original-alias')
            record=self.store.get_assertion(self.f.admin,self.f.scope,other)
            self.h.h.api._capture_in_transaction(self.f.admin,self.f.scope,assertion_id=other,assertion_revision=1,expected_body_fingerprint=digest(record['body']),
                basis_digest='synthetic-separated-meaning',operation_id='capture-separated')
            resolver._append_in_transaction(self.f.admin,self.f.scope,source_id=literal,target_id=None,state='released',expected_redirect_revision=1,
                expected_source_revision=1,expected_target_revision=None,reason='Synthetic later separated literal',operation_id='release-separated')
        plan=self.plan();item=next(row for row in plan['knowledge_endpoint_reviews']['items'] if row['assertion_id']==other)
        endpoint=item['review_template']['endpoints']['subject_id']
        self.assertEqual(endpoint['stored_entity_id'],literal);self.assertEqual(endpoint['retained_entity_id'],self.public.h.ids[0])
        source=self.store.record_source(self.f.admin,self.f.scope,system='manual.endpoint-review',external_id='separated-review',content=encode(item['review_template']),operation_id='separated-review-source')
        EvidenceTrust(self.store).source_attest(self.f.admin,self.f.scope,source['source_id'],source_revision=1,expected_attestation_revision=0,status='verified',
            origin_family='manual-separated-review',origin_ref='synthetic://separated-review',reason='Synthetic checked retained meaning',operation_id='separated-review-attest')
        self.public.drain();refs=self.refs+[dict(assertion_id=other,assertion_revision=1,source_id=source['source_id'],source_revision=1,fields=item['fields'])]
        plan=self.plan(refs);self.assertTrue(plan['execution_available']);self.apply(endpoint_reviews=refs,plan_digest=plan['plan_digest'])
        current=self.h.h.api.read(self.f.admin,self.f.scope,assertion_id=other,assertion_revision=2)
        self.assertEqual(current['endpoints']['subject_id']['interpreted_entity_id'],self.public.h.ids[1])
        self.public.drain();self.public.compensate()
        restored=self.h.h.api.read(self.f.admin,self.f.scope,assertion_id=other,assertion_revision=3)
        self.assertEqual(restored['endpoints']['subject_id'],dict(stored_entity_id=literal,interpreted_entity_id=self.public.h.ids[0],pinned=True))

    def test_review_does_not_authorize_normalizing_an_unrelated_unpinned_alias(self):
        from seraph_platform.entity_redirects import EntityRedirects
        from seraph_platform.trust import EvidenceTrust
        record=self.store.get_assertion(self.f.admin,self.f.scope,self.aid);ref=self.public.h.evidence
        self.store.revise_assertion(self.f.admin,self.f.scope,self.aid,body={**record['body'],'object_entity_id':self.h.h.outside[0]},
            source_id=ref['source_id'],source_revision=1,expected_revision=2,reason='Synthetic separate unpinned counterpart',operation_id='unpin-other-v3')
        with self.store.transaction():EntityRedirects(self.store)._append_in_transaction(self.f.admin,self.f.scope,source_id=self.h.h.outside[0],target_id=self.h.h.outside[1],state='active',
            expected_redirect_revision=0,expected_source_revision=1,expected_target_revision=1,reason='Synthetic unrelated alias',operation_id='unrelated-unpinned-alias')
        item=next(row for row in self.public.preview()['knowledge_endpoint_reviews']['items'] if row['assertion_id']==self.aid)
        source=self.store.record_source(self.f.admin,self.f.scope,system='manual.endpoint-review',external_id='only-reviewed-subject',content=encode(item['review_template']),operation_id='only-reviewed-subject-source')
        EvidenceTrust(self.store).source_attest(self.f.admin,self.f.scope,source['source_id'],source_revision=1,expected_attestation_revision=0,status='verified',
            origin_family='manual-subject-review',origin_ref='synthetic://only-subject',reason='Synthetic subject-only review',operation_id='only-subject-attest')
        self.public.drain();refs=[dict(assertion_id=self.aid,assertion_revision=3,source_id=source['source_id'],source_revision=1,fields=item['fields'])]
        plan=self.plan(refs);self.assertFalse(plan['execution_available']);self.assertIn('OTHER_ENDPOINT_NORMALIZATION_REVIEW_REQUIRED',plan['blockers'])
        before=self.public.snapshot()
        with self.assertRaises(PlatformError):self.apply(endpoint_reviews=refs,plan_digest=plan['plan_digest'])
        self.assertEqual(self.public.snapshot(),before)

    def independent_current(self):
        outside=self.store.create_entity(self.f.admin,self.f.scope,namespace='reviewed-independent',external_key='current-object',type_key='host',name='Synthetic current object',operation_id='independent-current-object')['entity_id']
        record=self.store.get_assertion(self.f.admin,self.f.scope,self.aid);ref=self.public.h.evidence
        self.store.revise_assertion(self.f.admin,self.f.scope,self.aid,body={**record['body'],'subject_id':self.h.h.outside[0],'object_entity_id':outside},
            source_id=ref['source_id'],source_revision=1,expected_revision=2,reason='Synthetic independent current knowledge',operation_id='independent-current-v3')
        self.public.drain()
        return self.store.get_assertion(self.f.admin,self.f.scope,self.aid)

    def test_historical_pin_only_preserves_independent_current_and_allows_compensation(self):
        import json
        current=self.independent_current();plan=self.plan([]);self.assertTrue(plan['execution_available'])
        result=self.apply(endpoint_reviews=[],plan_digest=plan['plan_digest'])
        native=self.store.db.execute('SELECT result_json FROM operations WHERE principal_id=? AND operation_id=?',(self.f.admin.principal_id,result['native_operation_id'])).fetchone()[0]
        self.assertIn(dict(assertion_id=self.aid,revision=3),json.loads(native)['protected_current_versions'])
        self.public.drain();self.assertTrue(self.public.comp_plan()['execution_available']);self.public.compensate()
        self.assertEqual(self.store.get_assertion(self.f.admin,self.f.scope,self.aid),current)

    def test_later_edit_of_independent_current_remains_protected_during_compensation(self):
        current=self.independent_current();plan=self.plan([]);self.apply(endpoint_reviews=[],plan_digest=plan['plan_digest']);self.public.drain()
        ref=self.public.h.evidence
        self.store.revise_assertion(self.f.admin,self.f.scope,self.aid,body={**current['body'],'text':'Synthetic later independent correction'},
            source_id=ref['source_id'],source_revision=1,expected_revision=3,reason='Synthetic subsequent correction',operation_id='later-independent-current-v4')
        before=self.public.snapshot();anchors=self.h.h.anchors();self.assertFalse(self.public.comp_plan()['execution_available'])
        with self.assertRaises(PlatformError):self.public.compensate()
        self.assertEqual(self.public.snapshot(),before);self.assertEqual(self.h.h.anchors(),anchors)

    def same_literal_setup(self,self_relation=False):
        from seraph_platform.entity_redirects import EntityRedirects
        from seraph_platform.trust import EvidenceTrust
        from seraph_platform.interpretation_decision import template
        from seraph_platform.identity_revision_batch import revise_candidates
        source_id,target_id=self.public.h.ids;ref=self.public.h.evidence
        aid=self.store.create_assertion(self.f.admin,self.f.scope,body=dict(text='Synthetic same literal endpoint meaning',subject_id=target_id,predicate='same_literal',
            object_entity_id=target_id if self_relation else self.h.h.outside[1]),source_id=ref['source_id'],source_revision=1,operation_id='same-literal-claim')['assertion_id']
        with self.store.transaction():
            resolver=EntityRedirects(self.store)
            resolver._append_in_transaction(self.f.admin,self.f.scope,source_id=target_id,target_id=source_id,state='active',expected_redirect_revision=0,
                expected_source_revision=1,expected_target_revision=1,reason='Synthetic earlier alias',operation_id='same-literal-alias')
            record=self.store.get_assertion(self.f.admin,self.f.scope,aid)
            self.h.h.api._capture_in_transaction(self.f.admin,self.f.scope,assertion_id=aid,assertion_revision=1,expected_body_fingerprint=digest(record['body']),basis_digest='synthetic-same-literal',operation_id='capture-same-literal')
            resolver._append_in_transaction(self.f.admin,self.f.scope,source_id=target_id,target_id=None,state='released',expected_redirect_revision=1,
                expected_source_revision=1,expected_target_revision=None,reason='Synthetic later release',operation_id='release-same-literal')
        def approve(document,name):
            source=self.store.record_source(self.f.admin,self.f.scope,system='manual.endpoint-review',external_id=name,content=encode(document),operation_id='source:'+name)
            EvidenceTrust(self.store).source_attest(self.f.admin,self.f.scope,source['source_id'],source_revision=1,expected_attestation_revision=0,status='verified',
                origin_family='manual-same-literal-review',origin_ref='synthetic://same-literal',reason='Synthetic exact independent endpoint review',operation_id='attest:'+name)
            return dict(source_id=source['source_id'],source_revision=1)
        if self_relation:
            with self.store.transaction(read_only=True):document=template(self.store,self.f.admin,self.f.scope,aid,1,record['body'],['object_entity_id'])
            review=dict(**approve(document,'same-literal-object'),fields=['object_entity_id'])
            with self.store.transaction():revise_candidates(self.store,self.f.admin,self.f.scope,[dict(assertion_id=aid,expected_revision=1,body=record['body'],endpoint_review=review,
                revision_operation_id='same-literal-object-v2',attachment_operation_prefix='same-object-evidence:',registration_operation_id='same-object-inheritance')],reason='Synthetic distinct meanings under equal literal IDs')
        refs=[]
        for item in self.public.preview()['knowledge_endpoint_reviews']['items']:
            review=approve(item['review_template'],'same-literal-reviewed:'+item['assertion_id'])
            refs.append(dict(assertion_id=item['assertion_id'],assertion_revision=item['assertion_revision'],fields=item['fields'],**review))
        self.public.drain();return aid,refs

    def test_equal_stored_body_still_creates_reviewed_semantic_revision_and_can_restore_it(self):
        aid,refs=self.same_literal_setup();old=self.h.h.api.read(self.f.admin,self.f.scope,assertion_id=aid,assertion_revision=1)
        body=self.store.get_assertion(self.f.admin,self.f.scope,aid)['body'];plan=self.plan(refs);self.assertTrue(plan['execution_available'])
        self.apply(endpoint_reviews=refs,plan_digest=plan['plan_digest'])
        current=self.store.get_assertion(self.f.admin,self.f.scope,aid);self.assertEqual(current['revision'],2);self.assertEqual(current['body'],body)
        audit=inspect(self.store,self.f.admin,self.f.scope,aid,2);self.assertTrue(audit['native_binding_verified'])
        self.assertFalse(self.h.h.api.read(self.f.admin,self.f.scope,assertion_id=aid,assertion_revision=2)['endpoints']['subject_id']['pinned'])
        self.public.drain();self.public.compensate()
        restored=self.h.h.api.read(self.f.admin,self.f.scope,assertion_id=aid,assertion_revision=3)
        self.assertEqual(restored['endpoints'],old['endpoints'])

    def test_equal_literal_ids_do_not_hide_new_semantic_self_relation(self):
        aid,refs=self.same_literal_setup(self_relation=True)
        record=self.store.get_assertion(self.f.admin,self.f.scope,aid);self.assertEqual(record['body']['subject_id'],record['body']['object_entity_id'])
        meaning=self.h.h.api.read(self.f.admin,self.f.scope,assertion_id=aid,assertion_revision=2)
        self.assertNotEqual(meaning['endpoints']['subject_id']['interpreted_entity_id'],meaning['endpoints']['object_entity_id']['interpreted_entity_id'])
        plan=self.plan(refs);self.assertFalse(plan['execution_available']);self.assertIn('SELF_RELATION_REVIEW_REQUIRED',plan['blockers'])
        before=self.public.snapshot();anchors=self.h.h.anchors()
        with self.assertRaises(PlatformError):self.apply(endpoint_reviews=refs,plan_digest=plan['plan_digest'])
        self.assertEqual(self.public.snapshot(),before);self.assertEqual(self.h.h.anchors(),anchors)
