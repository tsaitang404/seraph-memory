"""Real SQLite snapshot coverage for the unregistered split inventory."""
import json
import unittest
from seraph_platform import PlatformError
from seraph_platform.core import request_authority
from seraph_platform.entity_split_preview import EntitySplitPreview
import test_retrieval as fixtures


class SplitPreviewTests(unittest.TestCase):
    def setUp(self):
        self.f = f = fixtures.RetrievalTests()
        f.setUp()
        self.addCleanup(f.doCleanups)
        self.ids = [f.store.create_entity(f.admin, f.scope, namespace='split', external_key=key,
                    type_key='host', name=key, operation_id='entity-'+key)['entity_id']
                    for key in ('source', 'target', 'other')]
        self.claim, self.evidence = f.add('private original text', subject_id=self.ids[0],
                    predicate='uses', object_entity_id=self.ids[2])
        self.api = EntitySplitPreview(f.store)

    def preview(self, **kw):
        args = dict(source_entity_id=self.ids[0], expected_source_revision=1,
                    targets=[dict(entity_id=self.ids[1], expected_revision=1)])
        args.update(kw)
        return self.api.preview(self.f.admin, self.f.scope, **args)

    def routes(self):
        return [dict(assertion_id=self.claim['assertion_id'], expected_revision=1,
                     field='subject_id', target_entity_id=self.ids[1])]

    def rejected(self, code, **kw):
        before = self.f.store.db.total_changes
        with self.assertRaises(PlatformError) as error:
            self.preview(**kw)
        self.assertEqual(error.exception.code, code)
        self.assertEqual(before, self.f.store.db.total_changes)

    def test_discovery_readonly_complete_endpoints_and_no_original_text(self):
        before = self.f.store.db.total_changes
        plan = self.preview()
        self.assertEqual(before, self.f.store.db.total_changes)
        self.assertEqual(plan['current_assertions'][0]['source_fields'], ['subject_id'])
        self.assertEqual(plan['current_assertions'][0]['assertion_id'], self.claim['assertion_id'])
        self.assertNotIn('private original text', json.dumps(plan))
        self.assertIn('SPLIT_ASSIGNMENT_REQUIRED', plan['blockers'])
        self.assertFalse(plan['execution_available'])

    def test_validate_routes_fingerprints_without_bodies_and_stable_digest(self):
        plan = self.preview(routes=self.routes())
        self.assertEqual(plan, self.preview(routes=self.routes()))
        self.assertNotIn('SPLIT_ASSIGNMENT_REQUIRED', plan['blockers'])
        self.assertNotIn('body', plan['partition']['changes'][0])
        self.assertFalse(plan['coverage']['identity_evidence'])
        self.assertFalse(plan['authorization_granted'])

    def test_new_relation_changes_inventory_and_requires_assignment(self):
        old = self.preview()['plan_digest']
        self.f.add('new incoming relationship', subject_id=self.ids[2], predicate='connects', object_entity_id=self.ids[0])
        self.assertNotEqual(old, self.preview()['plan_digest'])
        self.rejected('SPLIT_ASSIGNMENT_REQUIRED', routes=self.routes())

    def test_stale_entity_and_assertion_versions_rejected(self):
        self.rejected('REVISION_CONFLICT', expected_source_revision=2)
        self.rejected('REVISION_CONFLICT', targets=[dict(entity_id=self.ids[1], expected_revision=2)])
        routes = self.routes()
        routes[0]['expected_revision'] = 2
        self.rejected('REVISION_CONFLICT', routes=routes)

    def test_existing_reserved_assertion_identity_collision_reported(self):
        other, _ = self.f.add('existing destination', subject_id=self.ids[1], predicate='uses', object_entity_id=self.ids[2])
        plan = self.preview(routes=self.routes())
        self.assertIn('SPLIT_ASSERTION_IDENTITY_COLLISION', plan['blockers'])
        self.assertEqual(plan['identity_collisions'][0]['other_assertion_ids'], [other['assertion_id']])

    def test_read_grant_does_not_replace_admin_or_delegated_scope(self):
        with self.assertRaises(PlatformError):
            self.api.preview(self.f.agent, self.f.scope, source_entity_id=self.ids[0],
                             expected_source_revision=1, targets=[dict(entity_id=self.ids[1], expected_revision=1)])
        with request_authority([], ['read', 'admin']):
            self.rejected('NOT_FOUND')

    def test_cross_scope_target_and_duplicate_targets_rejected(self):
        scope = self.f.store.create_scope(self.f.admin, 'other scope')
        target = self.f.store.create_entity(self.f.admin, scope, namespace='split', external_key='foreign',
                        type_key='host', name='foreign', operation_id='foreign')['entity_id']
        self.rejected('NOT_FOUND', targets=[dict(entity_id=target, expected_revision=1)])
        self.rejected('INPUT_INVALID', targets=[dict(entity_id=self.ids[1], expected_revision=1)] * 2)

    def test_alias_component_explicitly_remains_unsupported(self):
        from seraph_platform.entity_redirects import EntityRedirects
        with self.f.store.transaction():
            EntityRedirects(self.f.store)._append_in_transaction(self.f.admin, self.f.scope,
                source_id=self.ids[2], target_id=self.ids[0], state='active',
                expected_redirect_revision=0, expected_source_revision=1, expected_target_revision=1,
                reason='synthetic alias', operation_id='alias')
        plan = self.preview()
        self.assertIn('SPLIT_COMPONENT_ASSIGNMENT_REQUIRED', plan['blockers'])
        source = next(e for e in plan['entities'] if e['entity_id'] == self.ids[0])
        self.assertEqual(set(source['component_members']), {self.ids[0], self.ids[2]})
        self.assertFalse(plan['coverage']['alias_endpoint_assignment'])

    def test_complete_fk_census_reports_additional_reference(self):
        store = self.f.store
        before = self.preview()['plan_digest']
        store.db.execute('CREATE TABLE split_extra(id TEXT PRIMARY KEY, scope_id TEXT, entity_id TEXT REFERENCES entities(id))')
        store.db.execute('INSERT INTO split_extra VALUES (?,?,?)', ('x', self.f.scope, self.ids[0]))
        plan = self.preview()
        self.assertNotEqual(before, plan['plan_digest'])
        self.assertIn('split_extra', [t['table'] for t in plan['declared_dependencies']['tables']])
        self.assertIn('SPLIT_REFERENCE_HANDLING_INCOMPLETE', plan['blockers'])

    def test_protected_body_rejected_without_echoing_content(self):
        self.f.add('password=synthetic-protected-value', subject_id=self.ids[0],
                   predicate='state', object_value={'type': 'string', 'value': 'private'})
        self.rejected('CREDENTIAL_CONTENT')

    def test_input_routes_do_not_override_newly_read_current_revision(self):
        f = self.f
        body = f.store.get_assertion(f.admin, f.scope, self.claim['assertion_id'])['body']
        body['text'] = 'revised original text'
        f.store.revise_assertion(f.admin, f.scope, self.claim['assertion_id'], body=body,
            source_id=self.evidence['source_id'], source_revision=1, expected_revision=1,
            reason='synthetic revision', operation_id='revise')
        self.assertEqual(self.preview()['current_assertions'][0]['revision'], 2)
        self.rejected('REVISION_CONFLICT', routes=self.routes())

    def alias_fixture(self):
        from seraph_platform.entity_redirects import EntityRedirects
        alias_claim, _ = self.f.add('alias-only relation', subject_id=self.ids[2],
            predicate='state', object_value={'type': 'string', 'value': 'running'})
        with self.f.store.transaction():
            EntityRedirects(self.f.store)._append_in_transaction(self.f.admin, self.f.scope,
                source_id=self.ids[2], target_id=self.ids[0], state='active',
                expected_redirect_revision=0, expected_source_revision=1, expected_target_revision=1,
                reason='synthetic alias', operation_id='source-alias')
        return alias_claim

    def test_alias_only_relationships_are_inventoried_and_cannot_be_omitted(self):
        alias = self.alias_fixture()
        plan = self.preview()
        self.assertEqual({c['assertion_id'] for c in plan['current_assertions']},
                         {self.claim['assertion_id'], alias['assertion_id']})
        self.assertTrue(plan['coverage']['alias_endpoint_inventory'])
        row = next(c for c in plan['current_assertions'] if c['assertion_id'] == alias['assertion_id'])
        self.assertEqual(row['original_endpoint_ids'], {'subject_id': self.ids[2]})
        self.rejected('SPLIT_ASSIGNMENT_REQUIRED', routes=self.routes())

    def test_complete_alias_endpoint_partition_does_not_grant_identity_split(self):
        self.alias_fixture()
        plan = self.preview()
        routes = [dict(assertion_id=c['assertion_id'], expected_revision=c['revision'],
                       field=field, target_entity_id=self.ids[1])
                  for c in plan['current_assertions'] for field in c['source_fields']]
        before = self.f.store.db.total_changes
        plan = self.preview(routes=routes)
        self.assertTrue(plan['coverage']['alias_endpoint_assignment'])
        self.assertFalse(plan['coverage']['alias_identity_disposition'])
        self.assertIn('SPLIT_COMPONENT_ASSIGNMENT_REQUIRED', plan['blockers'])
        self.assertFalse(plan['execution_available'])
        self.assertEqual(before, self.f.store.db.total_changes)

    def test_member_version_is_guarded_even_when_requested_head_is_unchanged(self):
        self.alias_fixture()
        old = self.preview()['plan_digest']
        self.f.store.revise_entity(self.f.admin, self.f.scope, self.ids[2], name='Alias renamed',
            description='synthetic', expected_revision=1, reason='synthetic edit', operation_id='alias-edit')
        plan = self.preview()
        self.assertNotEqual(old, plan['plan_digest'])
        member = next(e for e in plan['component_entity_guards'] if e['entity_id'] == self.ids[2])
        self.assertEqual(member['revision'], 2)


if __name__ == '__main__':
    unittest.main()
