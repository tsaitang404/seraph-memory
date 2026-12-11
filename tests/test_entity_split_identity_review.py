"""Independent identity review binds all members, keys and induced changes."""
import copy
import unittest
from seraph_platform import PlatformError
from seraph_platform.core import encode
from seraph_platform.trust import EvidenceTrust
import test_entity_split_identity as fixtures


class SplitIdentityReviewTests(unittest.TestCase):
    def setUp(self):
        self.h=h=fixtures.SplitIdentityTests();h.setUp();self.addCleanup(h.doCleanups)
        self.f=h.f;self.choices=h.decisions(['b'])

    def preview(self, **kw):
        return self.h.api.preview(self.f.admin,self.f.scope,**self.h.args(),decisions=self.choices,**kw)

    def decision(self, *, verified=True, change=None, raw=None):
        template=self.preview()['identity_review']['review_template']
        if change:template.update(change)
        source=self.f.store.record_source(self.f.admin,self.f.scope,system='manual.identity-split',external_id='decision',
            content=encode(template) if raw is None else raw,operation_id='identity-decision')
        if verified:
            EvidenceTrust(self.f.store).source_attest(self.f.admin,self.f.scope,source['source_id'],source_revision=1,
                expected_attestation_revision=0,status='verified',origin_family='manual-review',origin_ref='synthetic://identity-review',
                reason='Synthetic independent full partition review',operation_id='identity-review')
        return dict(decision_source_id=source['source_id'],decision_source_revision=1)

    def rejected(self, references, code='SPLIT_IDENTITY_REVIEW_REQUIRED'):
        before=self.f.store.db.total_changes
        with self.assertRaises(PlatformError) as error:self.preview(**references)
        self.assertEqual(error.exception.code,code)
        self.assertEqual(before,self.f.store.db.total_changes)

    def test_template_and_copy_do_not_approve_or_execute(self):
        result=self.preview()
        self.assertFalse(result['identity_review']['reviewed'])
        self.assertIn('SPLIT_IDENTITY_DECISION_REVIEW_REQUIRED',result['blockers'])
        self.assertIn('SPLIT_IDENTITY_EXECUTION_NOT_IMPLEMENTED',result['blockers'])
        self.assertIsNotNone(result['identity_review']['review_template'])
        self.assertFalse(result['execution_available'])

    def test_exact_verified_review_resolves_only_review_obligation_without_writes(self):
        references=self.decision();before=self.f.store.db.total_changes
        result=self.preview(**references)
        self.assertTrue(result['identity_review']['reviewed'])
        self.assertNotIn('SPLIT_IDENTITY_DECISION_REVIEW_REQUIRED',result['blockers'])
        self.assertIn('SPLIT_IDENTITY_EXECUTION_NOT_IMPLEMENTED',result['blockers'])
        for field in ('execution_available','aliases_changed','registration_keys_changed','authorization_granted'):
            self.assertFalse(result[field])
        self.assertFalse(result['identity_review']['identity_attestations_transferred'])
        self.assertEqual(before,self.f.store.db.total_changes)

    def test_unverified_template_source_is_not_independent_approval(self):
        self.rejected(self.decision(verified=False))

    def test_review_cannot_hide_induced_child_or_move_registration_ownership(self):
        self.rejected(self.decision(change={'canonical_changes_digest':'0'*64}))

    def test_different_partition_invalidates_existing_review(self):
        references=self.decision()
        self.choices=self.h.decisions(['a'])
        self.rejected(references)

    def test_member_version_change_invalidates_review_even_with_refreshed_choices(self):
        references=self.decision()
        self.f.store.revise_entity(self.f.admin,self.f.scope,self.h.ids['a'],name='Later alias name',description='Synthetic',
            expected_revision=1,reason='Later identity edit',operation_id='later')
        self.choices=self.h.decisions(['b'])
        self.rejected(references)

    def test_source_revision_change_and_boolean_revision_are_rejected(self):
        references=self.decision()
        self.rejected(dict(references,decision_source_revision=True),'INPUT_INVALID')
        self.f.store.record_source(self.f.admin,self.f.scope,system='manual.identity-split',external_id='decision',
            content='Later review correction',expected_revision=1,operation_id='later-source')
        self.rejected(references)

    def test_duplicate_json_fields_do_not_hide_identity_decisions(self):
        template=self.preview()['identity_review']['review_template']
        raw=encode(template)[:-1]+',"decision":"confirmed_identity_partition"}'
        self.rejected(self.decision(raw=raw))

    def test_partial_reference_and_review_without_explicit_choices_rejected(self):
        self.rejected(dict(decision_source_revision=1),'INPUT_INVALID')
        references=self.decision()
        with self.assertRaises(PlatformError) as error:
            self.h.api.preview(self.f.admin,self.f.scope,**self.h.args(),**references)
        self.assertEqual(error.exception.code,'SPLIT_IDENTITY_DISPOSITION_REQUIRED')

    def test_returned_choices_are_detached_from_caller_owned_objects(self):
        choices=self.h.decisions(['b'])
        result=self.h.api.preview(self.f.admin,self.f.scope,**self.h.args(),decisions=choices)
        before=copy.deepcopy(result['decisions'])
        choices[0]['action']='invalid-after-return'
        self.assertEqual(result['decisions'],before)

    def test_decision_byte_budget_rejects_before_any_review_is_accepted(self):
        self.rejected(self.decision(raw='x'*65537),'SPLIT_PLAN_LIMIT')

    def test_public_readonly_tool_accepts_exact_existing_review_without_leaking_source_metadata(self):
        from seraph_platform.service import ToolService,Credential
        references=self.decision()
        service=ToolService(self.f.store,[])
        descriptor=next(d for d in service.descriptors() if d['name']=='entity_split_identity_preview')
        prop=descriptor['inputSchema']['properties']['decision_source_revision']
        self.assertEqual(prop['type'],['integer','null']);self.assertEqual(prop['minimum'],1)
        credential=Credential('0'*64,self.f.admin.principal_id,frozenset({self.f.scope}),self.f.store.clock()+60,
            permissions=frozenset({'read','admin'}))
        before=self.f.store.db.total_changes
        result=service.call(credential,'entity_split_identity_preview',dict(scope_id=self.f.scope,
            **self.h.args(),decisions=self.choices,**references))
        self.assertTrue(result['identity_review']['reviewed']);self.assertFalse(result['execution_available'])
        self.assertNotIn('synthetic://identity-review',str(result))
        self.assertEqual(before,self.f.store.db.total_changes)


if __name__=='__main__':unittest.main()
