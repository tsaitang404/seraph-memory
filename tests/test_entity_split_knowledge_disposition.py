"""Historical knowledge actions are exact intents, not automatic approval."""
import copy
import unittest
from seraph_platform import PlatformError
from seraph_platform.entity_split_knowledge_disposition import knowledge_disposition
import test_entity_split_history as fixtures


class SplitKnowledgeDispositionTests(unittest.TestCase):
    def setUp(self):
        self.h=h=fixtures.SplitHistoryTests();h.setUp();self.addCleanup(h.doCleanups)
        self.f=h.f

    def plan(self, choices=None):
        return self.h.preview(knowledge_dispositions=choices)

    def choices(self, action='preserve_current_interpretation'):
        history=self.h.preview()['historical_impact']
        return [dict(assertion_id=r['assertion_id'],assertion_revision=r['revision'],
            expected_body_fingerprint=r['body_fingerprint'],expected_acceptance_revision=r['acceptance_head_revision'] or 0,
            action=action) for r in history['revisions'] if r['canonical_interpretation_changes']]

    def rejected(self, choices, code):
        before=self.f.store.db.total_changes
        with self.assertRaises(PlatformError) as error:self.plan(choices)
        self.assertEqual(error.exception.code,code)
        self.assertEqual(before,self.f.store.db.total_changes)

    def test_missing_choices_remain_explicit_pending_versions(self):
        result=self.plan()['knowledge_disposition']
        self.assertEqual(result['pending_revision_count'],2)
        self.assertFalse(result['decisions_complete'])
        self.assertIn('SPLIT_KNOWLEDGE_DISPOSITION_REQUIRED',result['blockers'])

    def test_preserve_old_interpretation_without_automatic_reapproval(self):
        before=self.f.store.db.total_changes
        result=self.plan(self.choices())['knowledge_disposition']
        self.assertTrue(result['decisions_complete']);self.assertEqual(result['pending_revision_count'],0)
        old=next(p for p in result['plans'] if p['assertion_id']==self.h.claim['assertion_id'])
        self.assertTrue(old['currently_accepted']);self.assertFalse(old['requires_acceptance_pause'])
        endpoint=old['preserved_endpoint_interpretations'][0]
        self.assertEqual(endpoint['retained_canonical_entity_id'],self.h.ids['root'])
        self.assertEqual(endpoint['projected_canonical_entity_id'],self.h.ids['b'])
        self.assertIn('SPLIT_HISTORICAL_INTERPRETATION_STORAGE_REQUIRED',result['blockers'])
        self.assertFalse(result['execution_available']);self.assertFalse(result['knowledge_semantics_reviewed'])
        self.assertEqual(before,self.f.store.db.total_changes)

    def test_reverification_distinguishes_current_l3_from_unaccepted_relation(self):
        result=self.plan(self.choices('require_reverification'))['knowledge_disposition']
        old=next(p for p in result['plans'] if p['assertion_id']==self.h.claim['assertion_id'])
        incoming=next(p for p in result['plans'] if p['assertion_id']==self.h.incoming['assertion_id'])
        self.assertTrue(old['requires_acceptance_pause']);self.assertFalse(incoming['requires_acceptance_pause'])
        self.assertTrue(all(p['requires_verification_task'] for p in result['plans']))
        self.assertFalse(result['verification_jobs_created']);self.assertFalse(result['acceptances_changed'])

    def test_partial_duplicate_and_unaffected_revision_are_rejected(self):
        choices=self.choices()
        self.rejected(choices[:-1],'SPLIT_KNOWLEDGE_DISPOSITION_REQUIRED')
        self.rejected(choices+[choices[0]],'INPUT_INVALID')
        changed=copy.deepcopy(choices)
        next(r for r in changed if r['assertion_id']==self.h.claim['assertion_id'])['assertion_revision']=2
        self.rejected(changed,'INPUT_INVALID')

    def test_stale_body_acceptance_and_boolean_revision_are_rejected(self):
        choices=self.choices()
        for field,value,code in (('expected_body_fingerprint','0'*64,'REVISION_CONFLICT'),
                                 ('expected_acceptance_revision',999,'REVISION_CONFLICT'),
                                 ('assertion_revision',True,'INPUT_INVALID')):
            changed=copy.deepcopy(choices);changed[0][field]=value
            self.rejected(changed,code)

    def test_unknown_actions_and_empty_choices_do_not_implicitly_reassign(self):
        self.rejected([],'SPLIT_KNOWLEDGE_DISPOSITION_REQUIRED')
        choices=self.choices();choices[0]['action']='approve_projected_identity'
        self.rejected(choices,'INPUT_INVALID')

    def test_unknown_projection_cannot_accept_knowledge_dispositions(self):
        unknown=self.h.api.preview(self.f.admin,self.f.scope,**self.h.args())['historical_impact']
        result=knowledge_disposition(unknown)
        self.assertIsNone(result['pending_revision_count'])
        with self.assertRaises(PlatformError) as error:knowledge_disposition(unknown,[])
        self.assertEqual(error.exception.code,'SPLIT_IDENTITY_DISPOSITION_REQUIRED')

    def test_returned_plans_are_detached_from_original_choice_dicts(self):
        choices=self.choices();plan=self.plan(choices)['knowledge_disposition'];before=copy.deepcopy(plan)
        choices[0]['action']='mutated'
        self.assertEqual(plan,before)

    def test_no_changed_versions_need_no_synthetic_disposition(self):
        identities=self.h.choices()
        for item in identities:item['action']='retain_redirect_edge'
        result=self.h.api.preview(self.f.admin,self.f.scope,**self.h.args(),decisions=identities)['knowledge_disposition']
        self.assertTrue(result['decisions_complete']);self.assertEqual(result['pending_revision_count'],0)
        self.assertEqual(result['plans'],[]);self.assertFalse(result['execution_available'])

    def test_public_tool_has_exact_nested_disposition_schema(self):
        from seraph_platform.service import ToolService,Credential
        service=ToolService(self.f.store,[])
        schema=next(t for t in service.descriptors() if t['name']=='entity_split_identity_preview')['inputSchema']['properties']['knowledge_dispositions']
        self.assertFalse(schema['items']['additionalProperties'])
        self.assertEqual(schema['items']['properties']['expected_acceptance_revision']['minimum'],0)
        credential=Credential('0'*64,self.f.admin.principal_id,frozenset({self.f.scope}),self.f.store.clock()+60,permissions=frozenset({'read','admin'}))
        before=self.f.store.db.total_changes
        result=service.call(credential,'entity_split_identity_preview',dict(scope_id=self.f.scope,
            **self.h.args(),decisions=self.h.choices(),knowledge_dispositions=self.choices()))
        self.assertTrue(result['knowledge_disposition']['decisions_complete'])
        self.assertFalse(result['execution_available']);self.assertEqual(before,self.f.store.db.total_changes)


if __name__=='__main__':unittest.main()
