"""Ingestion and reserved identities must agree with revision-bound meaning."""
import unittest
from unittest.mock import patch
from seraph_platform import PlatformError
from seraph_platform.core import digest
from seraph_platform.assertion_interpretation import AssertionInterpretation
import test_interpretation_readers as fixtures


class InterpretationIdentityTests(unittest.TestCase):
    def setUp(self):
        self.h=fixtures.InterpretationReaderTests();self.h.setUp();self.addCleanup(self.h.doCleanups)
        self.f=self.h.f;self.aid=self.h.h.incoming['assertion_id']
        self.h.capture(self.aid);self.h.release()
        self.original=self.f.store.get_assertion(self.f.admin,self.f.scope,self.aid)
        self.body=dict(self.original['body'],object_entity_id=self.h.ids['root'])
        self.source=self.f.store.record_source(self.f.admin,self.f.scope,system='repeat',external_id='source',
            content='Synthetic independent observation',operation_id='repeat-source')['source_id']

    def create(self, body=None, operation='repeat'):
        return self.f.store.create_assertion(self.f.admin,self.f.scope,body=body or self.body,
            source_id=self.source,source_revision=1,operation_id=operation)

    def test_repeat_reuses_pinned_current_identity_without_rewriting_history(self):
        before=self.f.store.db.execute('SELECT count(*) FROM assertions').fetchone()[0]
        repeated=self.create()
        self.assertEqual(repeated,dict(assertion_id=self.aid,revision=1))
        self.assertEqual(self.create(),repeated)
        self.assertEqual(self.f.store.db.execute('SELECT count(*) FROM assertions').fetchone()[0],before)
        now=self.f.store.get_assertion(self.f.admin,self.f.scope,self.aid)
        self.assertEqual(now['body'],self.original['body']);self.assertEqual(now['current_revision'],1)
        self.assertEqual(len(now['evidence']),len(self.original['evidence'])+1)
        self.assertFalse(self.f.store.db.execute('SELECT 1 FROM acceptances WHERE assertion_id=?',(self.aid,)).fetchone())

    def test_historical_pinned_identity_is_reserved_but_not_current_evidence(self):
        self.f.store.revise_assertion(self.f.admin,self.f.scope,self.aid,body=dict(self.body,predicate='another'),
            source_id=self.source,source_revision=1,expected_revision=1,reason='Synthetic new claim',operation_id='different-head')
        before=self.f.store.db.total_changes
        with self.assertRaises(PlatformError) as error:self.create()
        self.assertEqual(error.exception.code,'IDENTITY_AMBIGUOUS');self.assertEqual(before,self.f.store.db.total_changes)

    def test_revising_other_identity_cannot_take_pinned_key(self):
        other=self.create(dict(self.body,predicate='other'),'other')
        before=self.f.store.db.total_changes
        with self.assertRaises(PlatformError) as error:
            self.f.store.revise_assertion(self.f.admin,self.f.scope,other['assertion_id'],body=self.body,
                source_id=self.source,source_revision=1,expected_revision=1,reason='Synthetic collision',operation_id='collision')
        self.assertEqual(error.exception.code,'IDENTITY_AMBIGUOUS');self.assertEqual(before,self.f.store.db.total_changes)

    def test_different_polarity_qualifier_and_episode_remain_distinct(self):
        for n,extra in enumerate((dict(polarity='negative'),dict(qualifiers={'region':'other'}),dict(episode_id='other'))):
            self.assertNotEqual(self.create(dict(self.body,**extra),'distinct-'+str(n))['assertion_id'],self.aid)

    def test_kind_and_validity_changes_cannot_attach_to_current_pinned_version(self):
        for n,extra in enumerate((dict(kind='decision'),dict(valid_until='2099-01-01T00:00:00Z'))):
            before=self.f.store.db.total_changes
            with self.assertRaises(PlatformError) as error:self.create(dict(self.body,**extra),'changed-'+str(n))
            self.assertEqual(error.exception.code,'IDENTITY_AMBIGUOUS');self.assertEqual(before,self.f.store.db.total_changes)

    def test_corrupt_anchor_aborts_ingestion_before_any_write(self):
        with self.f.store.transaction():
            self.f.store.db.execute('DROP TRIGGER assertion_interpretation_no_update')
            self.f.store.db.execute("UPDATE assertion_interpretations SET body_fingerprint='corrupt'")
        before=self.f.store.db.total_changes
        with self.assertRaises(PlatformError) as error:self.create()
        self.assertEqual(error.exception.code,'MAPPING_INTEGRITY');self.assertEqual(before,self.f.store.db.total_changes)

    def test_complete_check_limits_never_return_partial_owners(self):
        before=self.f.store.db.total_changes
        with patch('seraph_platform.assertion_identity.KEY_LIMIT',0),self.assertRaises(PlatformError) as error:self.create()
        self.assertEqual(error.exception.code,'ASSERTION_IDENTITY_LIMIT');self.assertEqual(before,self.f.store.db.total_changes)
        with patch('seraph_platform.assertion_interpretation_identity.MAX_BODY_BYTES',1),self.assertRaises(PlatformError) as error:self.create()
        self.assertEqual(error.exception.code,'ASSERTION_IDENTITY_LIMIT');self.assertEqual(before,self.f.store.db.total_changes)

    def test_write_only_client_keeps_existing_ingestion_permission(self):
        from seraph_platform import Session
        principal=self.f.store.provision_principal(self.f.admin,'Write-only ingester')
        self.f.store.set_grants(self.f.admin,principal,self.f.scope,['write'])
        result=self.f.store.create_assertion(Session(principal),self.f.scope,body=self.body,
            source_id=self.source,source_revision=1,operation_id='write-only-repeat')
        self.assertEqual(result,dict(assertion_id=self.aid,revision=1))

    def test_released_identity_does_not_transfer_old_accepted_revision(self):
        self.f.store.accept(self.f.admin,self.f.scope,self.aid,assertion_revision=1,expected_assertion_revision=1,
            expected_acceptance_revision=0,reason='Synthetic existing acceptance',operation_id='accept-preserved')
        acceptance=dict(self.f.store.db.execute('SELECT * FROM acceptances WHERE assertion_id=?',(self.aid,)).fetchone())
        self.assertEqual(self.create()['assertion_id'],self.aid)
        self.assertEqual(dict(self.f.store.db.execute('SELECT * FROM acceptances WHERE assertion_id=?',(self.aid,)).fetchone()),acceptance)

    def test_subject_binding_matches_even_after_stored_subject_leaves_component(self):
        from test_extraction_review_identity import ReviewIdentityTests
        h=ReviewIdentityTests();h.setUp();self.addCleanup(h.doCleanups);f=h.f
        h.make_target(h.body());h.transition(h.ids[1],0)
        body=f.store.get_assertion(f.admin,f.scope,h.target['assertion_id'])['body']
        with f.store.transaction():
            AssertionInterpretation(f.store)._capture_in_transaction(f.admin,f.scope,assertion_id=h.target['assertion_id'],assertion_revision=1,
                expected_body_fingerprint=digest(body),basis_digest='subject-capture',operation_id='capture-subject')
        h.transition(None,1,'released')
        repeated=f.store.create_assertion(f.admin,f.scope,body=h.body(h.ids[1]),source_id=h.target_source['source_id'],source_revision=1,operation_id='repeat-subject')
        self.assertEqual(repeated,h.target)

    def test_json_boolean_and_number_do_not_merge_after_projection(self):
        for n,value in enumerate((True,1)):
            body=dict(self.body);body.pop('object_entity_id');body['object_value']=dict(type='json',value=value)
            result=self.create(body,'typed-'+str(n))
            self.assertNotEqual(result['assertion_id'],self.aid)
            self.assertEqual(self.create(body,'typed-repeat-'+str(n)),result)

    def test_concurrent_ingestion_serializes_against_the_same_pinned_identity(self):
        from concurrent.futures import ThreadPoolExecutor
        from contextlib import closing
        from seraph_platform import PlatformStore
        def submit(n):
            with closing(PlatformStore(self.f.store.path)) as store:
                return store.create_assertion(self.f.admin,self.f.scope,body=self.body,
                    source_id=self.source,source_revision=1,operation_id='concurrent-'+str(n))
        before=self.f.store.db.execute('SELECT count(*) FROM assertions').fetchone()[0]
        with ThreadPoolExecutor(max_workers=2) as pool:results=list(pool.map(submit,(1,2)))
        self.assertEqual(results,[dict(assertion_id=self.aid,revision=1)]*2)
        self.assertEqual(self.f.store.db.execute('SELECT count(*) FROM assertions').fetchone()[0],before)
        self.assertEqual(len(self.f.store.get_assertion(self.f.admin,self.f.scope,self.aid)['evidence']),2)

    def test_late_contribution_failure_rolls_back_then_exact_operation_can_retry(self):
        snapshot=lambda:{table:[tuple(r) for r in self.f.store.db.execute('SELECT * FROM '+table)]
            for table in ('assertions','assertion_revisions','assertion_keys','assertion_evidence','operations','outbox')}
        before=snapshot()
        with patch('seraph_platform.evidence_contributions.EvidenceContributions._record',side_effect=RuntimeError('synthetic late failure')):
            with self.assertRaises(RuntimeError):self.create()
        self.assertEqual(snapshot(),before)
        self.assertEqual(self.create(),dict(assertion_id=self.aid,revision=1))

    def test_direct_and_interpreted_owners_never_merge_implicitly(self):
        from test_extraction_review_identity import ReviewIdentityTests
        h=ReviewIdentityTests();h.setUp();self.addCleanup(h.doCleanups);f=h.f
        h.make_target(h.body())
        f.store.create_assertion(f.admin,f.scope,body=h.body(h.ids[1]),source_id=h.target_source['source_id'],source_revision=1,operation_id='other-physical-owner')
        h.transition(h.ids[1],0)
        body=f.store.get_assertion(f.admin,f.scope,h.target['assertion_id'])['body']
        with f.store.transaction():
            AssertionInterpretation(f.store)._capture_in_transaction(f.admin,f.scope,assertion_id=h.target['assertion_id'],assertion_revision=1,
                expected_body_fingerprint=digest(body),basis_digest='ambiguous-capture',operation_id='capture-ambiguous')
        h.transition(None,1,'released');before=f.store.db.total_changes
        with self.assertRaises(PlatformError) as error:
            f.store.create_assertion(f.admin,f.scope,body=h.body(h.ids[1]),source_id=h.target_source['source_id'],source_revision=1,operation_id='ambiguous-repeat')
        self.assertEqual(error.exception.code,'IDENTITY_AMBIGUOUS');self.assertEqual(f.store.db.total_changes,before)


class InterpretationExtractionTests(unittest.TestCase):
    def setUp(self):
        from test_extraction_review_identity import ReviewIdentityTests
        self.h=h=ReviewIdentityTests();h.setUp();self.addCleanup(h.doCleanups);self.f=h.f
        h.held(h.body(h.ids[1]));h.make_target(h.body());h.transition(h.ids[1],0)
        body=self.f.store.get_assertion(self.f.admin,self.f.scope,h.target['assertion_id'])['body']
        with self.f.store.transaction():
            AssertionInterpretation(self.f.store)._capture_in_transaction(self.f.admin,self.f.scope,assertion_id=h.target['assertion_id'],assertion_revision=1,
                expected_body_fingerprint=digest(body),basis_digest='extraction-capture',operation_id='capture-target')

    def test_explicit_review_links_to_pinned_target_without_duplicate_or_promotion(self):
        h=self.h;h.transition(None,1,'released');plan=h.plan()
        self.assertEqual(plan['blockers'],[])
        self.assertEqual(plan['endpoint_identity']['target_interpretation']['endpoints']['subject_id']['interpreted_entity_id'],h.ids[1])
        count=self.f.store.db.execute('SELECT count(*) FROM assertions').fetchone()[0]
        result=h.link(plan)
        self.assertEqual(result['linked_assertion'],h.target);self.assertFalse(result['promoted'])
        self.assertFalse(result['assessment_applied'])
        self.assertEqual(self.f.store.db.execute('SELECT count(*) FROM assertions').fetchone()[0],count)
        self.assertEqual(len(self.f.store.get_assertion(self.f.admin,self.f.scope,h.target['assertion_id'])['evidence']),2)

    def test_same_preserved_meaning_with_changed_live_path_requires_fresh_preview(self):
        h=self.h;old=h.plan();h.transition(None,1,'released');fresh=h.plan()
        self.assertEqual(fresh['blockers'],[]);self.assertNotEqual(old['preview_digest'],fresh['preview_digest'])
        with self.assertRaises(PlatformError) as error:h.link(old)
        self.assertEqual(error.exception.code,'REVISION_CONFLICT')
