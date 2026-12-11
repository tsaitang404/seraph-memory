"""Alias projections are complete, explicit, versioned and never mutate keys."""
import copy
import unittest
from unittest.mock import patch
from seraph_platform import PlatformError
from seraph_platform.entity_split_identity import SplitIdentityPreview
from seraph_platform.entity_redirects import EntityRedirects
from seraph_platform.trust import EvidenceTrust
import test_retrieval as fixtures


class SplitIdentityTests(unittest.TestCase):
    def setUp(self):
        self.f = f = fixtures.RetrievalTests()
        f.setUp()
        self.addCleanup(f.doCleanups)
        self.ids = {}
        for key in ('a', 'b', 'root', 'target'):
            entity = f.store.create_entity(f.admin, f.scope, namespace='alias-split', external_key='registration-key-'+key,
                type_key='host', name=key, operation_id='entity-'+key)['entity_id']
            self.ids[key] = entity
            EvidenceTrust(f.store).identity_attest(f.admin, f.scope, entity, entity_revision=1,
                expected_attestation_revision=0, status='verified', namespace='alias-split', external_key='registration-key-'+key,
                reason='Synthetic identity proof', operation_id='proof-'+key)
        self.redirect('a', 'b')
        self.redirect('b', 'root')
        f.add('unchanged relationship evidence', subject_id=self.ids['root'], predicate='state', object_value={'type':'string','value':'ready'})
        self.api = SplitIdentityPreview(f.store)

    def redirect(self, source, target):
        with self.f.store.transaction():
            EntityRedirects(self.f.store)._append_in_transaction(self.f.admin, self.f.scope,
                source_id=self.ids[source], target_id=self.ids[target], state='active', expected_redirect_revision=0,
                expected_source_revision=1, expected_target_revision=1, reason='Synthetic existing alias', operation_id='redirect-'+source)

    def args(self):
        return dict(source_entity_id=self.ids['root'], expected_source_revision=1,
                    targets=[dict(entity_id=self.ids['target'], expected_revision=1)])

    def preview(self, decisions=None):
        return self.api.preview(self.f.admin, self.f.scope, **self.args(), decisions=decisions)

    def decisions(self, release=()):
        releases={self.ids[key] for key in release}
        return [dict(entity_id=r['entity_id'], expected_entity_revision=r['entity_revision'],
                     expected_redirect_revision=r['redirect_revision'], expected_keys_fingerprint=r['key_inventory_fingerprint'],
                     action='release_alias' if r['entity_id'] in releases else 'retain_redirect_edge') for r in self.preview()['members']]

    def rejected(self, decisions, code):
        before=self.f.store.db.total_changes
        with self.assertRaises(PlatformError) as error:
            self.preview(decisions)
        self.assertEqual(error.exception.code, code)
        self.assertEqual(before, self.f.store.db.total_changes)

    def test_complete_inventory_contains_hashes_not_raw_registration_keys(self):
        before=self.f.store.db.total_changes
        plan=self.preview()
        self.assertEqual({r['entity_id'] for r in plan['members']},set(self.ids.values()))
        self.assertEqual(len(plan['current_groups']),2)
        self.assertIsNone(plan['projected_groups'])
        self.assertIn('SPLIT_IDENTITY_DISPOSITION_REQUIRED',plan['blockers'])
        self.assertNotIn('registration-key-',str(plan))
        self.assertNotIn('unchanged relationship evidence',str(plan))
        for row in plan['members']:
            self.assertEqual(row['registration_keys'][0]['registered_entity_id'],row['entity_id'])
        self.assertEqual(before,self.f.store.db.total_changes)

    def test_releasing_parent_reveals_retained_child_canonical_change(self):
        store=self.f.store
        before={table:[tuple(r) for r in store.db.execute('SELECT * FROM '+table)] for table in
                ('entity_keys','entity_redirect_heads','entity_redirect_revisions','assertion_revisions','operations','outbox')}
        plan=self.preview(self.decisions(['b']))
        group=next(g for g in plan['projected_groups'] if g['canonical_entity_id']==self.ids['b'])
        self.assertEqual(set(group['member_ids']),{self.ids['a'],self.ids['b']})
        child=next(c for c in plan['canonical_changes'] if c['entity_id']==self.ids['a'])
        self.assertTrue(child['retained_edge_changes_canonical'])
        self.assertIn('SPLIT_IDENTITY_DECISION_REVIEW_REQUIRED',plan['blockers'])
        self.assertFalse(plan['execution_available']);self.assertFalse(plan['aliases_changed']);self.assertFalse(plan['registration_keys_changed'])
        self.assertEqual(before,{table:[tuple(r) for r in store.db.execute('SELECT * FROM '+table)] for table in before})

    def test_retain_all_preserves_groups_without_authorizing_execution(self):
        plan=self.preview(self.decisions())
        self.assertEqual(plan['current_groups'],plan['projected_groups'])
        self.assertEqual(plan['canonical_changes'],[])
        self.assertFalse(plan['execution_available'])

    def test_partial_duplicate_and_unknown_actions_are_not_implicit_retention(self):
        choices=self.decisions()
        self.rejected(choices[:-1],'SPLIT_IDENTITY_DISPOSITION_REQUIRED')
        self.rejected([choices[0]]+choices[:-1],'INPUT_INVALID')
        changed=copy.deepcopy(choices);changed[0]['action']='move_key'
        self.rejected(changed,'INPUT_INVALID')

    def test_stale_entity_redirect_or_key_guards_are_rejected(self):
        choices=self.decisions()
        for field,value in (('expected_entity_revision',2),('expected_redirect_revision',999),('expected_keys_fingerprint','0'*64)):
            changed=copy.deepcopy(choices);changed[0][field]=value
            self.rejected(changed,'REVISION_CONFLICT')
        changed=copy.deepcopy(choices);changed[0]['expected_entity_revision']=True
        self.rejected(changed,'INPUT_INVALID')

    def test_roots_cannot_be_released_and_keys_cannot_be_transferred(self):
        choices=self.decisions()
        next(r for r in choices if r['entity_id']==self.ids['root'])['action']='release_alias'
        self.rejected(choices,'INPUT_INVALID')
        choices=self.decisions();choices[0]['target_entity_id']=self.ids['target']
        self.rejected(choices,'INPUT_INVALID')

    def test_member_change_requires_new_complete_proposal(self):
        choices=self.decisions(['b'])
        self.f.store.revise_entity(self.f.admin,self.f.scope,self.ids['a'],name='Updated alias',description='Synthetic',
            expected_revision=1,reason='Later edit',operation_id='later')
        self.rejected(choices,'REVISION_CONFLICT')

    def test_shared_member_and_key_budgets_return_no_partial_plan(self):
        before=self.f.store.db.total_changes
        for constant in ('MAX_MEMBERS','MAX_KEYS'):
            with patch('seraph_platform.entity_split_identity.'+constant,2),self.assertRaises(PlatformError) as error:
                self.preview()
            self.assertEqual(error.exception.code,'SPLIT_PLAN_LIMIT')
        self.assertEqual(before,self.f.store.db.total_changes)

    def test_partial_component_cannot_masquerade_as_complete_inventory(self):
        from seraph_platform.entity_split_identity import identity_inventory
        with self.f.store.transaction(read_only=True),self.assertRaises(PlatformError) as error:
            identity_inventory(self.f.store,self.f.admin,self.f.scope,
                [dict(component_members=[self.ids['root']])])
        self.assertEqual(error.exception.code,'MAPPING_INTEGRITY')

    def test_distinct_domain_keys_require_review_and_remain_with_original_ids(self):
        f=self.f
        for key,domain in (('d1','one.example'),('d2','two.example')):
            self.ids[key]=f.store.create_entity(f.admin,f.scope,namespace='domain',external_key=domain,
                type_key='host',name=domain,operation_id='domain-'+key)['entity_id']
            EvidenceTrust(f.store).identity_attest(f.admin,f.scope,self.ids[key],entity_revision=1,
                expected_attestation_revision=0,status='verified',namespace='domain',external_key=domain,
                reason='Synthetic domain proof',operation_id='domain-proof-'+key)
            self.redirect(key,'root')
        retained=self.preview(self.decisions())
        self.assertIn('SPLIT_DOMAIN_IDENTITY_REVIEW_REQUIRED',retained['blockers'])
        projected=self.preview(self.decisions(['d1','d2']))
        self.assertNotIn('SPLIT_DOMAIN_IDENTITY_REVIEW_REQUIRED',projected['blockers'])
        self.assertIn('SPLIT_IDENTITY_DECISION_REVIEW_REQUIRED',projected['blockers'])
        for key,domain in (('d1','one.example'),('d2','two.example')):
            owner=f.store.db.execute('SELECT entity_id FROM entity_keys WHERE scope_id=? AND namespace=? AND external_key=?',
                (f.scope,'domain',domain)).fetchone()[0]
            self.assertEqual(owner,self.ids[key])

    def test_public_readonly_tool_schema_and_permission_ceiling(self):
        from seraph_platform.service import ToolService,Credential
        service=ToolService(self.f.store,[])
        descriptor=next(d for d in service.descriptors() if d['name']=='entity_split_identity_preview')
        schema=descriptor['inputSchema']['properties']['decisions']['items']
        self.assertFalse(schema['additionalProperties'])
        self.assertEqual(schema['properties']['expected_redirect_revision']['minimum'],0)
        credential=Credential('0'*64,self.f.admin.principal_id,frozenset({self.f.scope}),self.f.store.clock()+60,permissions=frozenset({'read','admin'}))
        before=self.f.store.db.total_changes
        result=service.call(credential,'entity_split_identity_preview',dict(scope_id=self.f.scope,**self.args()))
        self.assertFalse(result['execution_available'])
        self.assertEqual(before,self.f.store.db.total_changes)
        credential=Credential('0'*64,self.f.admin.principal_id,frozenset({self.f.scope}),self.f.store.clock()+60,permissions=frozenset({'read'}))
        with self.assertRaises(PlatformError) as error:
            service.call(credential,'entity_split_identity_preview',dict(scope_id=self.f.scope,**self.args()))
        self.assertEqual(error.exception.code,'INSUFFICIENT_SCOPE')


if __name__=='__main__':unittest.main()
