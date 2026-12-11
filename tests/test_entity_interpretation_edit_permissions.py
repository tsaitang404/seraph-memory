"""Entity edit authorization follows exact accepted interpretations, not only literal IDs."""
import unittest
from seraph_platform import PlatformError
from seraph_platform.core import digest
from seraph_platform.entity_redirects import EntityRedirects
from seraph_platform.assertion_interpretation import AssertionInterpretation
from seraph_platform.knowledge_views import KnowledgeViews
from unittest.mock import patch
import test_platform_core as fixtures


class EntityInterpretationEditPermissionTests(unittest.TestCase):
    def setUp(self):
        self.prepare()

    def prepare(self,pinned=True):
        self.f=fixtures.PlatformCase();self.addCleanup(self.f.doCleanups);self.f.setUp()
        self.store=self.f.store;self.owner=self.f.admin;self.scope=self.f.scope
        self.ids={key:self.f.entity(external_key=key)['entity_id'] for key in ('literal','retained','target')}
        self.claim=self.f.assertion(body=dict(text='Synthetic retained accepted relation',subject_id=self.ids['literal'],
            predicate='uses',object_entity_id=self.ids['target']))['assertion_id']
        self.redirect(self.ids['retained'],0,'bind')
        self.api=AssertionInterpretation(self.store)
        if pinned:
            with self.store.transaction():self.api._capture_in_transaction(self.owner,self.scope,assertion_id=self.claim,assertion_revision=1,
                expected_body_fingerprint=digest(self.store.get_assertion(self.owner,self.scope,self.claim)['body']),basis_digest='synthetic-retention',operation_id='capture')
            self.redirect(None,1,'release')
        self.store.accept(self.owner,self.scope,self.claim,assertion_revision=1,expected_assertion_revision=1,
            expected_acceptance_revision=0,reason='Synthetic explicit acceptance',operation_id='accept')

    def redirect(self,target,revision,operation):
        with self.store.transaction():EntityRedirects(self.store)._append_in_transaction(self.owner,self.scope,source_id=self.ids['literal'],
            target_id=target,state='active' if target else 'released',expected_redirect_revision=revision,expected_source_revision=1,
            expected_target_revision=1 if target else None,reason='Synthetic interpretation fixture',operation_id=operation)

    def rename(self,actor=None):
        return self.store.revise_entity(actor or self.f.agent,self.scope,self.ids['retained'],name='Corrected retained host',description='Synthetic correction',
            expected_revision=1,reason='Synthetic metadata edit',operation_id='rename-retained')

    def test_write_only_cannot_rename_the_retained_endpoint_of_accepted_knowledge(self):
        before=self.f.counts()
        with self.assertRaises(PlatformError):self.rename()
        self.assertEqual(self.f.counts(),before)

    def test_write_only_cannot_retype_the_retained_endpoint_of_accepted_knowledge(self):
        before=self.f.counts()
        with self.assertRaises(PlatformError):self.store.retype_entity(self.f.agent,self.scope,self.ids['retained'],type_key='service',expected_revision=1,
            reason='Synthetic type correction',operation_id='retype-retained')
        self.assertEqual(self.f.counts(),before)

    def test_authorized_edit_keeps_literal_ids_and_retained_interpretation(self):
        before=self.store.get_assertion(self.owner,self.scope,self.claim)['body']
        self.assertEqual(self.rename(self.owner)['revision'],2)
        self.assertEqual(self.store.get_assertion(self.owner,self.scope,self.claim)['body'],before)
        value=self.api.read(self.owner,self.scope,assertion_id=self.claim,assertion_revision=1)
        self.assertEqual(value['endpoints']['subject_id']['interpreted_entity_id'],self.ids['retained'])

    def test_unpinned_canonical_reference_also_requires_accept_permission(self):
        h=EntityInterpretationEditPermissionTests();self.addCleanup(h.doCleanups);h.prepare(pinned=False)
        before=h.f.counts()
        with self.assertRaises(PlatformError):h.rename()
        self.assertEqual(h.f.counts(),before)

    def test_original_literal_endpoint_remains_protected_after_separation(self):
        with self.assertRaises(PlatformError):self.store.revise_entity(self.f.agent,self.scope,self.ids['literal'],name='Renamed literal',description='',
            expected_revision=1,reason='Synthetic edit',operation_id='literal-edit')

    def test_old_accepted_interpretation_remains_protected_when_current_candidate_changes(self):
        original=self.store.get_assertion(self.owner,self.scope,self.claim)
        other=self.f.entity(external_key='new-candidate-subject')['entity_id']
        ref=original['evidence'][0]
        self.store.revise_assertion(self.owner,self.scope,self.claim,body={**original['body'],'subject_id':other},
            source_id=ref['source_id'],source_revision=ref['source_revision'],expected_revision=1,reason='Synthetic independent candidate',operation_id='new-candidate')
        before=self.f.counts()
        with self.assertRaises(PlatformError):self.rename()
        self.assertEqual(self.f.counts(),before)

    def test_candidate_interpretation_alone_does_not_add_accept_permission_requirement(self):
        h=EntityInterpretationEditPermissionTests();self.addCleanup(h.doCleanups);h.prepare()
        from seraph_platform.knowledge_lifecycle import KnowledgeLifecycle
        api=KnowledgeLifecycle(h.store);plan=api.preview(h.owner,h.scope,assertion_id=h.claim)
        api.apply(h.owner,h.scope,assertion_id=h.claim,expected_assertion_revision=1,
            expected_acceptance_revision=1,plan_digest=plan['plan_digest'],reason='Synthetic withdrawal',operation_id='withdraw')
        self.assertEqual(h.rename()['revision'],2)

    def test_unrelated_entity_remains_editable_without_accept_permission(self):
        other=self.f.entity(external_key='unrelated')['entity_id']
        result=self.store.revise_entity(self.f.agent,self.scope,other,name='Unrelated corrected',description='',expected_revision=1,
            reason='Synthetic unrelated correction',operation_id='unrelated-edit')
        self.assertEqual(result['revision'],2)

    def test_graph_entity_edit_cannot_bypass_retained_reference_gate(self):
        entity=self.store.get_entity(self.owner,self.scope,self.ids['retained']);before=self.f.counts()
        with self.assertRaises(PlatformError):KnowledgeViews(self.store).entity_edit(self.f.agent,self.scope,entity_id=self.ids['retained'],
            name='Changed through graph',description='',type_key=entity['type_key'],tags=['edited'],expected_revision=1,expected_tags_revision=0,
            reason='Synthetic graph correction',operation_id='graph-retained')
        self.assertEqual(self.f.counts(),before)
        self.assertEqual(KnowledgeViews(self.store).tags_get(self.owner,self.scope,entity_id=self.ids['retained'])['revision'],0)

    def test_interpretation_integrity_failure_does_not_allow_an_unchecked_edit(self):
        with self.store.transaction():
            self.store.db.execute('DROP TRIGGER assertion_interpretation_no_update')
            self.store.db.execute('UPDATE assertion_interpretations SET body_fingerprint=? WHERE assertion_id=?',('0'*64,self.claim))
        before=self.f.counts()
        with self.assertRaises(PlatformError) as error:self.rename()
        self.assertEqual(error.exception.code,'MAPPING_INTEGRITY');self.assertEqual(self.f.counts(),before)

    def test_failure_after_authorized_revision_rolls_back_atomically(self):
        before=self.f.counts()
        with patch.object(self.store,'_event',side_effect=RuntimeError('Synthetic event failure')):
            with self.assertRaises(RuntimeError):self.rename(self.owner)
        self.assertEqual(self.f.counts(),before)
        self.assertEqual(self.store.get_entity(self.owner,self.scope,self.ids['retained'])['current_revision'],1)
