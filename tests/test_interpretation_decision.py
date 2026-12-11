"""An explicit independent review can reinterpret a fixed current endpoint."""
import copy,unittest
from contextlib import closing
from unittest.mock import patch
from seraph_platform import PlatformError,PlatformStore
from seraph_platform.core import encode
from seraph_platform.interpretation_decision import template,inspect
from seraph_platform.identity_revision_batch import revise_candidates
from seraph_platform.evidence_inheritance import EvidenceInheritance
from seraph_platform.entity_redirects import EntityRedirects
from seraph_platform.trust import EvidenceTrust
import test_interpretation_retention as fixtures


class InterpretationDecisionTests(unittest.TestCase):
    def setUp(self):
        self.h=fixtures.InterpretationRetentionTests();self.addCleanup(self.h.doCleanups);self.h.setUp()
        self.f=self.h.f;self.store=self.h.store;self.ids=self.h.h.ids;self.aid=self.h.h.incoming['assertion_id']
        self.h.capture(self.aid);self.h.release()
        with self.store.transaction():EntityRedirects(self.store)._append_in_transaction(self.f.admin,self.f.scope,source_id=self.ids['a'],target_id=None,
            state='released',expected_redirect_revision=1,expected_source_revision=1,expected_target_revision=None,
            reason='Synthetic independently released stored endpoint',operation_id='decision-release-stored')
        self.old=self.store.get_assertion(self.f.admin,self.f.scope,self.aid);self.counter=0

    def document(self,body=None,fields=None):
        with self.store.transaction(read_only=True):return template(self.store,self.f.admin,self.f.scope,self.aid,1,
            self.old['body'] if body is None else body,['object_entity_id'] if fields is None else fields)
    def source(self,document=None,verified=True):
        self.counter+=1
        source=self.store.record_source(self.f.admin,self.f.scope,system='manual.endpoint-review',external_id='review:'+str(self.counter),
            content=encode(self.document() if document is None else document),operation_id='record-endpoint-review:'+str(self.counter))
        if verified:EvidenceTrust(self.store).source_attest(self.f.admin,self.f.scope,source['source_id'],source_revision=1,expected_attestation_revision=0,
            status='verified',origin_family='manual-endpoint-review',origin_ref='synthetic://endpoint-review',reason='Synthetic independent endpoint review',operation_id='verify-endpoint-review:'+str(self.counter))
        return dict(source_id=source['source_id'],source_revision=1,fields=['object_entity_id'])
    def changes(self,review):
        return [dict(assertion_id=self.aid,expected_revision=1,body=self.old['body'],endpoint_review=review,
            revision_operation_id='approved-endpoint-revision',attachment_operation_prefix='approved-endpoint-evidence:',registration_operation_id='approved-endpoint-inheritance')]
    def apply(self,review):
        with self.store.transaction():return revise_candidates(self.store,self.f.admin,self.f.scope,self.changes(review),reason='Synthetic checked endpoint reinterpretation')
    def snapshot(self):
        return {table:[tuple(r) for r in self.store.db.execute('SELECT * FROM '+table+' ORDER BY rowid')] for table in
            ('assertions','assertion_revisions','assertion_keys','assertion_interpretations','assertion_evidence','evidence_contributions',
             'evidence_identity_derivations','evidence_identity_roots','evidence_identity_seals','operations','outbox','jobs','review_revisions','review_heads','acceptances',
             'source_attestations','source_attestation_heads')}

    def test_approved_same_stored_id_can_change_meaning_without_rewriting_history(self):
        review=self.source();before=self.snapshot();parents=EvidenceInheritance(self.store).plan(self.f.admin,self.f.scope,assertion_id=self.aid,from_revision=1)
        self.apply(review);current=self.h.api.read(self.f.admin,self.f.scope,assertion_id=self.aid,assertion_revision=2)
        self.assertEqual(self.store.get_assertion(self.f.admin,self.f.scope,self.aid)['body'],self.old['body'])
        self.assertFalse(current['endpoints']['object_entity_id']['pinned']);self.assertEqual(current['endpoints']['object_entity_id']['interpreted_entity_id'],self.ids['a'])
        self.assertTrue(current['endpoints']['subject_id']['pinned']);self.assertEqual(current['endpoints']['subject_id']['interpreted_entity_id'],self.ids['target'])
        previous=self.h.api.read(self.f.admin,self.f.scope,assertion_id=self.aid,assertion_revision=1)
        self.assertEqual(previous['endpoints']['object_entity_id']['interpreted_entity_id'],self.ids['root'])
        child=self.store.db.execute('SELECT id FROM evidence_contributions WHERE assertion_id=? AND assertion_revision=2',(self.aid,)).fetchone()[0]
        state=EvidenceInheritance(self.store).inspect(self.f.admin,self.f.scope,contribution_id=child)
        self.assertTrue(state['derived']);self.assertEqual(state['roots'],parents['edges'][0]['roots'])
        self.assertEqual(self.store.get_assertion(self.f.admin,self.f.scope,self.aid)['evidence'],self.old['evidence'])
        for table in ('assertion_revisions','assertion_keys','assertion_interpretations'):self.assertEqual(before[table],self.snapshot()[table][:len(before[table])])
        self.assertEqual(before['review_revisions'],self.snapshot()['review_revisions']);self.assertEqual(before['acceptances'],self.snapshot()['acceptances'])
        self.assertFalse(self.store.db.execute('PRAGMA foreign_key_check').fetchall())

    def test_without_explicit_review_same_body_keeps_fixed_meaning(self):
        change=self.changes(None)[0];change.pop('endpoint_review')
        with self.store.transaction():revise_candidates(self.store,self.f.admin,self.f.scope,[change],reason='Synthetic ordinary identity candidate')
        meaning=self.h.api.read(self.f.admin,self.f.scope,assertion_id=self.aid,assertion_revision=2)
        self.assertTrue(meaning['endpoints']['object_entity_id']['pinned']);self.assertEqual(meaning['endpoints']['object_entity_id']['interpreted_entity_id'],self.ids['root'])

    def test_unverified_or_mismatched_review_is_rejected_before_any_write(self):
        documents=[None]
        for field,value in (('assertion_revision',2),('before_meaning_digest','0'*64),('proposed_body_fingerprint','0'*64),('knowledge_accepted',True)):
            document=copy.deepcopy(self.document());document[field]=value;documents.append(document)
        for index,document in enumerate(documents):
            review=self.source(document,verified=index!=0);before=self.snapshot();writes=self.store.db.total_changes
            with self.assertRaises(PlatformError) as error:self.apply(review)
            self.assertEqual(error.exception.code,'INTERPRETATION_REVIEW_REQUIRED');self.assertEqual(before,self.snapshot());self.assertEqual(writes,self.store.db.total_changes)

    def test_changed_target_alias_invalidates_review_without_mutating_knowledge(self):
        review=self.source()
        with self.store.transaction():EntityRedirects(self.store)._append_in_transaction(self.f.admin,self.f.scope,source_id=self.ids['a'],target_id=self.ids['root'],
            state='active',expected_redirect_revision=2,expected_source_revision=1,expected_target_revision=1,
            reason='Synthetic later target resolution',operation_id='decision-reactivate-stored')
        before=self.snapshot()
        with self.assertRaises(PlatformError) as error:self.apply(review)
        self.assertEqual(error.exception.code,'INTERPRETATION_REVIEW_REQUIRED');self.assertEqual(before,self.snapshot())

    def test_revoked_source_attestation_cannot_authorize_reinterpretation(self):
        review=self.source();EvidenceTrust(self.store).source_attest(self.f.admin,self.f.scope,review['source_id'],source_revision=1,expected_attestation_revision=1,
            status='disputed',origin_family='manual-endpoint-review',origin_ref='synthetic://endpoint-review',reason='Synthetic review withdrawn',operation_id='dispute-endpoint-review')
        before=self.snapshot()
        with self.assertRaises(PlatformError) as error:self.apply(review)
        self.assertEqual(error.exception.code,'INTERPRETATION_REVIEW_REQUIRED');self.assertEqual(before,self.snapshot())

    def test_fact_changes_and_unfixed_fields_cannot_use_endpoint_review(self):
        before=self.snapshot()
        with self.assertRaises(PlatformError) as error:self.document(dict(self.old['body'],text='Different fact'))
        self.assertEqual(error.exception.code,'EVIDENCE_INHERITANCE_NOT_IDENTITY_ONLY')
        for fields in ([],['predicate'],['object_entity_id','object_entity_id']):
            with self.assertRaises(PlatformError):self.document(fields=fields)
        self.assertEqual(before,self.snapshot())

    def test_historical_restore_and_current_review_cannot_be_combined(self):
        review=self.source();changes=self.changes(review);changes[0]['interpretation_from_revision']=1;before=self.snapshot()
        with self.assertRaises(PlatformError) as error:
            with self.store.transaction():revise_candidates(self.store,self.f.admin,self.f.scope,changes,reason='Synthetic contradictory modes')
        self.assertEqual(error.exception.code,'INPUT_INVALID');self.assertEqual(before,self.snapshot())

    def test_failure_after_reviewed_revision_rolls_back_meaning_keys_and_evidence(self):
        import seraph_platform.identity_revision_batch as module
        review=self.source();before=self.snapshot();original=module.revise_candidate
        def late(*args,**kwargs):original(*args,**kwargs);raise RuntimeError('Synthetic post-reinterpretation failure')
        with patch.object(module,'revise_candidate',side_effect=late),self.assertRaises(RuntimeError):self.apply(review)
        self.assertEqual(before,self.snapshot())

    def test_nonadmin_cannot_use_approved_source_even_with_scope_permissions(self):
        review=self.source();self.store.set_grants(self.f.admin,self.f.agent.principal_id,self.f.scope,['read','write','accept'])
        before=self.snapshot();ref=self.old['evidence'][0]
        with self.assertRaises(PlatformError):self.store._revise_assertion(self.f.agent,self.f.scope,self.aid,body=self.old['body'],
            source_id=ref['source_id'],source_revision=ref['source_revision'],expected_revision=1,reason='Unprivileged synthetic review',
            operation_id='denied-reviewed-endpoint',_endpoint_review=review)
        self.assertEqual(before,self.snapshot())

    def test_review_selection_is_bound_to_native_receipt_and_retry_is_read_only(self):
        review=self.source();self.apply(review);ref=self.old['evidence'][0];before=self.snapshot()
        kwargs=dict(body=self.old['body'],source_id=ref['source_id'],source_revision=ref['source_revision'],expected_revision=1,
            reason='Synthetic checked endpoint reinterpretation',operation_id='approved-endpoint-revision')
        result=self.store._revise_assertion(self.f.admin,self.f.scope,self.aid,**kwargs,_endpoint_review=review)
        self.assertEqual(result,dict(assertion_id=self.aid,revision=2));self.assertEqual(before,self.snapshot())
        with self.assertRaises(PlatformError) as error:self.store.revise_assertion(self.f.admin,self.f.scope,self.aid,**kwargs)
        self.assertEqual(error.exception.code,'OPERATION_REUSED');self.assertEqual(before,self.snapshot())

    def test_review_revoked_after_pin_copy_rolls_back_all_changes_including_revocation(self):
        import seraph_platform.interpretation_revision as module
        review=self.source();before=self.snapshot();original=module.carry
        def revoke(*args,**kwargs):
            result=original(*args,**kwargs)
            EvidenceTrust(self.store).source_attest(self.f.admin,self.f.scope,review['source_id'],source_revision=1,expected_attestation_revision=1,
                status='disputed',origin_family='manual-endpoint-review',origin_ref='synthetic://endpoint-review',reason='Synthetic in-command revocation',operation_id='revoke-inside-reviewed-write')
            return result
        with patch.object(module,'carry',side_effect=revoke),self.assertRaises(PlatformError) as error:self.apply(review)
        self.assertEqual(error.exception.code,'INTERPRETATION_REVIEW_REQUIRED');self.assertEqual(before,self.snapshot())
        self.assertEqual(EvidenceTrust(self.store).source_get(self.f.admin,self.f.scope,review['source_id'])['status'],'verified')

    def test_read_only_agent_can_audit_persisted_binding_without_write_permission(self):
        review=self.source();self.apply(review);before=self.store.db.total_changes
        audit=inspect(self.store,self.f.agent,self.f.scope,self.aid,2)
        self.assertTrue(audit['recorded']);self.assertTrue(audit['native_binding_verified']);self.assertTrue(audit['current_applicability_proven'])
        self.assertEqual(audit['source_id'],review['source_id']);self.assertEqual(audit['fields'],['object_entity_id'])
        self.assertFalse(audit['knowledge_accepted']);self.assertFalse(audit['identity_merge_authorized'])
        self.assertNotIn('private incoming relationship',str(audit));self.assertEqual(before,self.store.db.total_changes)
        with closing(PlatformStore(self.store.path)) as reopened:
            self.assertEqual(inspect(reopened,self.f.agent,self.f.scope,self.aid,2),audit)
        from seraph_platform.knowledge_views import KnowledgeViews
        self.assertEqual(KnowledgeViews(self.store).detail(self.f.agent,self.f.scope,assertion_id=self.aid)['endpoint_review'],audit)

    def test_later_source_revocation_preserves_binding_but_invalidates_current_applicability(self):
        review=self.source();self.apply(review)
        EvidenceTrust(self.store).source_attest(self.f.admin,self.f.scope,review['source_id'],source_revision=1,expected_attestation_revision=1,
            status='disputed',origin_family='manual-endpoint-review',origin_ref='synthetic://endpoint-review',reason='Synthetic later approval revocation',operation_id='revoke-persisted-endpoint-review')
        audit=inspect(self.store,self.f.agent,self.f.scope,self.aid,2)
        self.assertTrue(audit['native_binding_verified']);self.assertFalse(audit['source_currently_matches'])
        self.assertTrue(audit['meaning_currently_matches']);self.assertFalse(audit['current_applicability_proven'])

    def test_later_alias_change_preserves_binding_but_invalidates_target_context(self):
        review=self.source();self.apply(review)
        with self.store.transaction():EntityRedirects(self.store)._append_in_transaction(self.f.admin,self.f.scope,source_id=self.ids['a'],target_id=self.ids['root'],
            state='active',expected_redirect_revision=2,expected_source_revision=1,expected_target_revision=1,
            reason='Synthetic post-approval alias change',operation_id='change-persisted-review-target')
        audit=inspect(self.store,self.f.agent,self.f.scope,self.aid,2)
        self.assertTrue(audit['native_binding_verified']);self.assertTrue(audit['source_currently_matches'])
        self.assertFalse(audit['target_context_currently_matches']);self.assertFalse(audit['meaning_currently_matches']);self.assertFalse(audit['current_applicability_proven'])

    def test_late_binding_receipt_failure_rolls_back_candidate_and_review_ledger(self):
        review=self.source();before=self.snapshot();original=self.store._command
        def fail_late(*args,**kwargs):
            result=original(*args,**kwargs)
            if args[4]=='assertion.endpoint_review_bind':raise RuntimeError('Synthetic failure after durable binding')
            return result
        with patch.object(self.store,'_command',side_effect=fail_late),self.assertRaises(RuntimeError):self.apply(review)
        self.assertEqual(before,self.snapshot())


if __name__=='__main__':unittest.main()
