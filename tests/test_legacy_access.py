"""Runtime lookup over synthetic imported data; no administrative bypass."""
import unittest
from test_decision_executor import ExecutorTests
from seraph_platform import Session, PlatformError
from seraph_platform.legacy_access import LegacyAccess
from seraph_platform.importer import OfflineImporter


class LegacyTests(ExecutorTests):
    def setUp(self):
        super().setUp()
        self.agent=Session(self.store.provision_principal(self.session,'Agent'))
        self.store.set_grants(self.session,self.agent.principal_id,self.scope,['read'])
        self.access=LegacyAccess(self.store)

    def resolve(self, **kwargs):
        return self.access.resolve(self.agent,self.scope,instance_id='fixture',kind='entity',legacy_id='1',**kwargs)

    def test_read_grant_resolves_exact_identity_and_rechecks_revocation(self):
        result=self.resolve()
        self.assertEqual(result['targets'][0]['kind'],'entity')
        self.assertFalse(result['retrieval_approved'])
        self.store.set_grants(self.session,self.agent.principal_id,self.scope,[])
        self.code('NOT_FOUND',self.resolve)

    def test_same_number_in_other_scope_is_a_different_entity(self):
        other=self.store.create_scope(self.session,'Other import')
        OfflineImporter(self.store).import_data(self.session,other,instance_id='other',data={
            'entities':[{'entity_id':1,'name':'Different','entity_type':'host'}],'facts':[]})
        self.store.set_grants(self.session,self.agent.principal_id,other,['read'])
        a=self.resolve()['targets'][0]['id']
        b=self.access.resolve(self.agent,other,instance_id='other',kind='entity',legacy_id='1')['targets'][0]['id']
        self.assertNotEqual(a,b)
        self.code('NOT_FOUND',lambda:self.access.resolve(self.agent,other,instance_id='fixture',kind='entity',legacy_id='1'))

    def test_names_and_missing_ids_are_not_implicit_aliases(self):
        for key in ('Service','01','missing'):
            self.code('NOT_FOUND',lambda:self.access.resolve(self.agent,self.scope,instance_id='fixture',kind='entity',legacy_id=key))

    def test_note_uses_decision_overlay_and_compensation(self):
        result=self.access.note_targets(self.agent,self.scope,instance_id='fixture',note_id='unbound')
        self.assertEqual(result['entity_ids'],[])
        event=self.apply()['events']['note:unbound']
        result=self.access.note_targets(self.agent,self.scope,instance_id='fixture',note_id='unbound')
        self.assertEqual(len(result['entity_ids']),1)
        self.assertEqual(result['event_id'],event)
        self.executor.compensate(self.session,self.batch,'note:unbound',expected_head=event,reason='Undo',operation_id='undo')
        self.assertEqual(self.access.note_targets(self.agent,self.scope,instance_id='fixture',note_id='unbound')['entity_ids'],[])

    def test_withdrawn_scope_and_missing_note_fail(self):
        self.code('NOT_FOUND',lambda:self.access.note_targets(self.agent,self.scope,instance_id='fixture',note_id='missing'))
        OfflineImporter(self.store).rollback(self.session,self.batch)
        self.code('SCOPE_ROLLED_BACK',self.resolve)

    def test_long_fact_keeps_all_native_chunks_in_order(self):
        other=self.store.create_scope(self.session,'Chunked import')
        OfflineImporter(self.store).import_data(self.session,other,instance_id='chunked',data={
            'entities':[], 'facts':[{'fact_id':7,'content':'x'*33000}]})
        self.store.set_grants(self.session,self.agent.principal_id,other,['read'])
        result=self.access.resolve(self.agent,other,instance_id='chunked',kind='fact',legacy_id='7')
        self.assertEqual([r['part'] for r in result['targets']],[0,1,2])
        reconstructed=''.join(self.store.get_assertion(self.agent,other,r['id'])['body']['text'] for r in result['targets'])
        self.assertEqual(reconstructed,'x'*33000)
        self.assertTrue(all(r['acceptance_status']=='candidate' for r in result['targets']))


def load_tests(loader, tests, pattern):
    return unittest.TestSuite(LegacyTests(name) for name in (
        'test_read_grant_resolves_exact_identity_and_rechecks_revocation',
        'test_same_number_in_other_scope_is_a_different_entity',
        'test_names_and_missing_ids_are_not_implicit_aliases',
        'test_note_uses_decision_overlay_and_compensation',
        'test_withdrawn_scope_and_missing_note_fail',
        'test_long_fact_keeps_all_native_chunks_in_order'))
