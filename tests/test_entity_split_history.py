"""Alias partition previews must include old accepted versions, not only heads."""
import unittest
from unittest.mock import patch
from seraph_platform import PlatformError
from seraph_platform.core import encode
from seraph_platform.entity_split_identity import SplitIdentityPreview
from seraph_platform.entity_redirects import EntityRedirects
from seraph_platform.trust import EvidenceTrust
import test_retrieval as fixtures


class SplitHistoryTests(unittest.TestCase):
    def setUp(self):
        self.f=f=fixtures.RetrievalTests();f.setUp();self.addCleanup(f.doCleanups)
        self.ids={}
        for key in ('a','b','root','target'):
            self.ids[key]=f.store.create_entity(f.admin,f.scope,namespace='history-split',external_key=key,
                type_key='host',name=key,operation_id='entity-'+key)['entity_id']
            EvidenceTrust(f.store).identity_attest(f.admin,f.scope,self.ids[key],entity_revision=1,
                expected_attestation_revision=0,status='verified',namespace='history-split',external_key=key,
                reason='Synthetic identity',operation_id='identity-'+key)
        self.claim,self.evidence=f.add('private historical body must not be returned',subject_id=self.ids['a'],
            predicate='state',object_value={'type':'string','value':'ready'})
        f.store.accept(f.admin,f.scope,self.claim['assertion_id'],assertion_revision=1,expected_assertion_revision=1,
            expected_acceptance_revision=0,reason='Synthetic original L3',operation_id='accepted')
        self.incoming,_=f.add('private incoming relationship',subject_id=self.ids['target'],predicate='uses',object_entity_id=self.ids['a'])
        for left,right in (('a','b'),('b','root')):
            with f.store.transaction():
                EntityRedirects(f.store)._append_in_transaction(f.admin,f.scope,source_id=self.ids[left],target_id=self.ids[right],
                    state='active',expected_redirect_revision=0,expected_source_revision=1,expected_target_revision=1,
                    reason='Synthetic prior aliases',operation_id='redirect-'+left)
        body=dict(f.store.get_assertion(f.admin,f.scope,self.claim['assertion_id'])['body'],subject_id=self.ids['root'])
        f.store.revise_assertion(f.admin,f.scope,self.claim['assertion_id'],body=body,source_id=self.evidence['source_id'],source_revision=1,
            expected_revision=1,reason='Synthetic current canonical draft',operation_id='current-draft')
        self.api=SplitIdentityPreview(f.store)

    def args(self):return dict(source_entity_id=self.ids['root'],expected_source_revision=1,targets=[dict(entity_id=self.ids['target'],expected_revision=1)])
    def choices(self):
        return [dict(entity_id=r['entity_id'],expected_entity_revision=r['entity_revision'],
            expected_redirect_revision=r['redirect_revision'],expected_keys_fingerprint=r['key_inventory_fingerprint'],
            action='release_alias' if r['entity_id']==self.ids['b'] else 'retain_redirect_edge') for r in self.api.preview(self.f.admin,self.f.scope,**self.args())['members']]
    def preview(self,**kw):return self.api.preview(self.f.admin,self.f.scope,**self.args(),decisions=self.choices(),**kw)

    def test_old_l3_changes_even_when_current_draft_does_not(self):
        before=self.f.store.db.total_changes;result=self.preview();impact=result['historical_impact']
        rows=[r for r in impact['revisions'] if r['assertion_id']==self.claim['assertion_id']]
        old=next(r for r in rows if r['revision']==1);current=next(r for r in rows if r['revision']==2)
        self.assertFalse(old['current']);self.assertTrue(old['currently_accepted']);self.assertTrue(old['canonical_interpretation_changes'])
        self.assertTrue(current['current']);self.assertFalse(current['canonical_interpretation_changes'])
        self.assertEqual(impact['accepted_changed_revisions'],1)
        self.assertIn('SPLIT_ACCEPTED_IDENTITY_REVIEW_REQUIRED',result['blockers'])
        self.assertNotIn('private historical body',str(impact))
        self.assertEqual(before,self.f.store.db.total_changes)

    def test_incoming_object_endpoint_is_included_with_exact_before_after_groups(self):
        impact=self.preview()['historical_impact']
        row=next(r for r in impact['revisions'] if r['assertion_id']==self.incoming['assertion_id'])
        endpoint=next(r for r in row['endpoints'] if r['field']=='object_entity_id')
        self.assertEqual(endpoint['stored_entity_id'],self.ids['a'])
        self.assertEqual(endpoint['before_canonical_id'],self.ids['root'])
        self.assertEqual(endpoint['after_canonical_id'],self.ids['b'])
        self.assertTrue(endpoint['canonical_changes'])

    def test_no_projection_does_not_report_unknown_impact_as_zero(self):
        impact=self.api.preview(self.f.admin,self.f.scope,**self.args())['historical_impact']
        self.assertFalse(impact['projection_complete'])
        self.assertIsNone(impact['accepted_changed_revisions']);self.assertIsNone(impact['changed_revisions'])

    def test_previously_accepted_retracted_version_remains_in_audit(self):
        self.f.store.accept(self.f.admin,self.f.scope,self.claim['assertion_id'],assertion_revision=1,
            expected_assertion_revision=2,expected_acceptance_revision=1,status='retracted',reason='Synthetic later withdrawal',operation_id='retract')
        impact=self.preview()['historical_impact']
        row=next(r for r in impact['revisions'] if r['assertion_id']==self.claim['assertion_id'] and r['revision']==1)
        self.assertFalse(row['currently_accepted']);self.assertTrue(row['ever_accepted'])
        self.assertEqual(impact['accepted_changed_revisions'],0);self.assertEqual(impact['ever_accepted_changed_revisions'],1)
        self.assertIn('SPLIT_KNOWLEDGE_IDENTITY_REVIEW_REQUIRED',impact['blockers'])

    def test_independent_identity_review_does_not_approve_old_knowledge(self):
        plan=self.preview();source=self.f.store.record_source(self.f.admin,self.f.scope,system='manual.history-split',external_id='review',
            content=encode(plan['identity_review']['review_template']),operation_id='review-source')
        EvidenceTrust(self.f.store).source_attest(self.f.admin,self.f.scope,source['source_id'],source_revision=1,
            expected_attestation_revision=0,status='verified',origin_family='manual-review',origin_ref='synthetic://history-review',
            reason='Synthetic complete identity projection',operation_id='reviewed')
        plan=self.preview(decision_source_id=source['source_id'],decision_source_revision=1)
        self.assertTrue(plan['identity_review']['reviewed'])
        self.assertIn('SPLIT_ACCEPTED_IDENTITY_REVIEW_REQUIRED',plan['blockers'])
        self.assertFalse(plan['historical_impact']['knowledge_semantics_reviewed'])
        self.assertFalse(plan['execution_available'])

    def test_acceptance_change_invalidates_prior_identity_review(self):
        plan=self.preview();source=self.f.store.record_source(self.f.admin,self.f.scope,system='manual.history-split',external_id='review',
            content=encode(plan['identity_review']['review_template']),operation_id='review-source')
        EvidenceTrust(self.f.store).source_attest(self.f.admin,self.f.scope,source['source_id'],source_revision=1,
            expected_attestation_revision=0,status='verified',origin_family='manual-review',origin_ref='synthetic://history-review',
            reason='Synthetic review',operation_id='reviewed')
        self.f.store.accept(self.f.admin,self.f.scope,self.claim['assertion_id'],assertion_revision=1,
            expected_assertion_revision=2,expected_acceptance_revision=1,status='disputed',reason='Later dispute',operation_id='dispute')
        with self.assertRaises(PlatformError) as error:self.preview(decision_source_id=source['source_id'],decision_source_revision=1)
        self.assertEqual(error.exception.code,'SPLIT_IDENTITY_REVIEW_REQUIRED')

    def test_shared_revision_and_body_budgets_never_return_partial_history(self):
        before=self.f.store.db.total_changes
        for name in ('MAX_REVISIONS','MAX_BODY_BYTES'):
            with patch('seraph_platform.entity_split_history.'+name,1),self.assertRaises(PlatformError) as error:self.preview()
            self.assertEqual(error.exception.code,'SPLIT_PLAN_LIMIT')
        self.assertEqual(before,self.f.store.db.total_changes)

    def test_old_review_contract_without_historical_binding_cannot_approve(self):
        document=self.preview()['identity_review']['review_template']
        self.assertEqual(document['schema'],'seraph.entity-split-identity-review/2')
        document['schema']='seraph.entity-split-identity-review/1'
        document.pop('historical_impact_digest')
        source=self.f.store.record_source(self.f.admin,self.f.scope,system='manual.history-split',external_id='old-review',
            content=encode(document),operation_id='old-review-source')
        EvidenceTrust(self.f.store).source_attest(self.f.admin,self.f.scope,source['source_id'],source_revision=1,
            expected_attestation_revision=0,status='verified',origin_family='manual-review',origin_ref='synthetic://old-review',
            reason='Synthetic historical contract',operation_id='old-reviewed')
        with self.assertRaises(PlatformError) as error:self.preview(decision_source_id=source['source_id'],decision_source_revision=1)
        self.assertEqual(error.exception.code,'SPLIT_IDENTITY_REVIEW_REQUIRED')


if __name__=='__main__':unittest.main()
