"""Single identity-state projection preserves canonical entity integrity errors."""
import unittest
from seraph_platform import PlatformError
from seraph_platform.core import request_authority
import test_promotion as fixtures


class IdentityStateJoinTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.PromotionTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.entity=self.f.entities[0]

    def reference(self,entity=None,scope=None,session=None):
        f=self.f;key=entity or self.entity;scope=scope or f.scope;session=session or f.agent
        obj=f.store.get_entity(session,scope,key)
        head=f.trust._head('entity',scope,key)
        return {'entity_id':key,'current_entity_revision':obj['current_revision'],
                'attestation_revision':head['revision'] if head else 0,
                'status':head['status'] if head and head['entity_revision']==obj['current_revision'] else 'unverified'}

    def compare(self):
        f=self.f
        with f.store.transaction(read_only=True):
            expected=self.reference()
            actual=f.trust._identity_state(f.agent,f.scope,self.entity)
            self.assertEqual(actual,expected)
            self.assertEqual(f.trust.identity_get(f.agent,f.scope,self.entity),
                {**expected,'keys':[{'namespace':'inventory','external_key':'service'}]})
        return actual

    def same_error(self,entity=None,scope=None,session=None):
        f=self.f;entity=entity or self.entity;scope=scope or f.scope;session=session or f.agent
        with self.assertRaises(PlatformError) as reference:self.reference(entity,scope,session)
        with self.assertRaises(PlatformError) as actual:f.trust._identity_state(session,scope,entity)
        self.assertEqual((actual.exception.code,str(actual.exception)),(reference.exception.code,str(reference.exception)))

    def test_unattested_verified_retracted_and_disputed_match_canonical_reads(self):
        f=self.f;self.assertEqual(self.compare()['status'],'unverified')
        f.ready();self.assertEqual(self.compare()['status'],'verified')
        for expected,status in ((1,'retracted'),(2,'disputed')):
            f.trust.identity_attest(f.admin,f.scope,self.entity,entity_revision=1,
                expected_attestation_revision=expected,status=status,namespace='inventory',external_key='service',
                reason='Synthetic identity state',operation_id='state-'+status)
            self.assertEqual(self.compare()['status'],status)

    def test_edit_and_retype_stale_old_attestation_until_exact_revision_reverified(self):
        f=self.f;f.ready()
        f.store.revise_entity(f.admin,f.scope,self.entity,name='Changed service',description='Retained description',
            expected_revision=1,reason='Synthetic edit',operation_id='state-edit')
        self.assertEqual(self.compare()['status'],'unverified')
        f.store.retype_entity(f.admin,f.scope,self.entity,type_key='resource',expected_revision=2,
            reason='Synthetic corrected type',operation_id='state-type')
        state=self.compare();self.assertEqual(state['current_entity_revision'],3);self.assertEqual(state['status'],'unverified')
        f.trust.identity_attest(f.admin,f.scope,self.entity,entity_revision=3,expected_attestation_revision=1,
            status='verified',namespace='inventory',external_key='service',reason='Synthetic revision proof',operation_id='state-verify')
        self.assertEqual(self.compare()['status'],'verified')

    def test_missing_entity_foreign_scope_and_live_delegation_keep_errors(self):
        f=self.f;private=f.store.create_scope(f.admin,'Synthetic private identity')
        self.same_error(entity='missing-entity')
        self.same_error(scope=private,session=f.admin)
        self.same_error(scope=private,session=f.agent)
        with f.store.transaction(read_only=True):
            self.compare()
            with request_authority([f.scope],[]):self.same_error()

    def test_missing_revision_still_fails_before_type_or_attestation(self):
        f=self.f
        with self.assertRaisesRegex(RuntimeError,'undo fixture'):
            with f.store.transaction():
                f.store.db.execute('UPDATE entities SET current_revision=999 WHERE id=?',(self.entity,))
                self.same_error()
                raise RuntimeError('undo fixture')
        self.compare()

    def test_missing_type_history_and_mismatched_head_still_fail_closed(self):
        f=self.f
        with self.assertRaisesRegex(RuntimeError,'undo fixture'):
            with f.store.transaction():
                f.store.db.execute('DROP TRIGGER immutable_entity_type_revisions_delete')
                f.store.db.execute('DELETE FROM entity_type_revisions WHERE entity_id=?',(self.entity,))
                self.same_error()
                raise RuntimeError('undo fixture')
        with self.assertRaisesRegex(RuntimeError,'undo fixture'):
            with f.store.transaction():
                f.store.db.execute("UPDATE entities SET type_key='resource' WHERE id=?",(self.entity,))
                self.same_error()
                raise RuntimeError('undo fixture')
        self.compare()

    def test_state_projection_uses_one_select_after_snapshot_authorization(self):
        f=self.f;f.ready();statements=[]
        with f.store.transaction(read_only=True):
            expected=self.reference();before=f.store.db.total_changes
            f.store.db.set_trace_callback(statements.append)
            try:actual=f.trust._identity_state(f.agent,f.scope,self.entity)
            finally:f.store.db.set_trace_callback(None)
            self.assertEqual(actual,expected);self.assertEqual(f.store.db.total_changes,before)
        self.assertEqual(len(statements),1)
        self.assertNotIn('description',statements[0])
