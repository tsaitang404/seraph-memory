"""Public alias tools project the one durable native command and checkpoint."""
import unittest
from unittest.mock import patch
from seraph_platform import PlatformError
from seraph_platform.core import request_authority
from seraph_platform.entity_split_alias_commands import EntitySplitAliasCommands, APPLY, UNDO
import test_alias_partition_release as fixtures


class AliasCommandTests(unittest.TestCase):
    def setUp(self):
        self.h = fixtures.AliasPartitionReleaseTests(); self.addCleanup(self.h.doCleanups); self.h.setUp()
        self.f = self.h.f; self.store = self.f.store; self.api = EntitySplitAliasCommands(self.store)
        self.args = self.h.arguments(); self.plan = self.api.preview(self.f.admin, self.f.scope, **self.args)

    def apply(self, **kw):
        args = dict(self.args, plan_digest=self.plan['plan_digest'], reason='Synthetic public alias partition',
            operation_id='public-alias', confirm_release=True); args.update(kw)
        return self.api.apply(self.f.admin, self.f.scope, **args)

    def undo_plan(self):
        return self.api.compensation_preview(self.f.admin, self.f.scope, original_operation_id='public-alias')

    def undo(self, plan, **kw):
        args = dict(original_operation_id='public-alias', plan_digest=plan['plan_digest'],
            reason='Synthetic public original topology', operation_id='public-alias-undo', confirm_compensation=True)
        args.update(kw); return self.api.compensate(self.f.admin, self.f.scope, **args)

    def test_readonly_public_plan_is_distinct_from_native_plan_and_core_digest_cannot_apply(self):
        before = self.h.snapshot(); changes = self.store.db.total_changes
        self.assertTrue(self.plan['execution_available'])
        self.assertFalse(self.plan['authorization_granted'])
        self.assertNotEqual(self.plan['plan_digest'], self.plan['core_plan_digest'])
        self.assertEqual(self.api.preview(self.f.admin, self.f.scope, **self.args), self.plan)
        self.assertEqual(before, self.h.snapshot()); self.assertEqual(changes, self.store.db.total_changes)
        with self.assertRaises(PlatformError): self.apply(plan_digest=self.plan['core_plan_digest'])
        self.assertEqual(before, self.h.snapshot())

    def test_auto_discovery_uses_only_existing_component_members_and_returns_exact_versions(self):
        before = self.h.snapshot()
        plan = self.api.preview(self.f.admin, self.f.scope, **self.h.h.args() | {'targets': None})
        self.assertEqual(len(plan['normalized_targets']), 1)
        member = plan['normalized_targets'][0]
        self.assertIn(member['entity_id'], [self.h.h.ids['a'], self.h.h.ids['b']])
        self.assertEqual(member['expected_revision'], 1)
        self.assertFalse(plan['execution_available'])
        self.assertEqual(before, self.h.snapshot())

    def test_public_apply_history_undo_and_exact_retries_use_only_native_receipts(self):
        before = len(self.h.snapshot()['operations']); result = self.apply()
        self.assertEqual(result['schema'], APPLY)
        self.assertEqual(len(self.h.snapshot()['operations']) - before, 2)  # Native preparation and release only.
        snap = self.h.snapshot(); changes = self.store.db.total_changes
        self.assertEqual(self.apply(), result)
        self.assertEqual(self.api.get(self.f.admin, self.f.scope, operation_id='public-alias')['record'], result)
        self.assertEqual(snap, self.h.snapshot()); self.assertEqual(changes, self.store.db.total_changes)
        plan = self.undo_plan(); self.assertTrue(plan['execution_available'])
        undone = self.undo(plan); self.assertEqual(undone['schema'], UNDO)
        snap = self.h.snapshot(); self.assertEqual(self.undo(plan), undone)
        page = self.api.list(self.f.admin, self.f.scope, limit=1)
        self.assertEqual(page['items'], [result]); self.assertTrue(page['has_more'])
        self.assertEqual(self.api.list(self.f.admin, self.f.scope, after=page['next_after'])['items'], [undone])
        self.assertEqual(snap, self.h.snapshot())

    def test_lost_public_response_is_resolved_readonly_without_a_second_native_release(self):
        with patch.object(self.api, 'get', side_effect=RuntimeError('Synthetic response lost after native commit')):
            with self.assertRaises(RuntimeError): self.apply()
        before = self.h.snapshot(); changes = self.store.db.total_changes
        record = self.api.get(self.f.admin, self.f.scope, operation_id='public-alias')['record']
        self.assertEqual(self.apply(), record)
        self.assertEqual(before, self.h.snapshot()); self.assertEqual(changes, self.store.db.total_changes)
        self.assertTrue(self.undo_plan()['execution_available'])

    def test_late_native_failure_rolls_back_public_work_as_one_transaction(self):
        before = self.h.snapshot()
        with patch.object(self.api.core, '_verify_partition', side_effect=RuntimeError('Synthetic late native failure')):
            with self.assertRaises(RuntimeError): self.apply()
        self.assertEqual(before, self.h.snapshot())

    def test_history_stays_readable_after_later_work_while_undo_is_blocked(self):
        record = self.apply(); plan = self.undo_plan()
        self.f.add('Synthetic later candidate', subject_id=self.h.h.ids['b'], predicate='state', object_value=dict(type='string', value='later'))
        self.assertEqual(self.api.get(self.f.admin, self.f.scope, operation_id='public-alias')['record'], record)
        self.assertFalse(self.undo_plan()['execution_available'])
        before = self.h.snapshot()
        with self.assertRaises(PlatformError): self.undo(plan)
        self.assertEqual(before, self.h.snapshot())

    def test_different_input_cannot_reuse_committed_public_operation(self):
        self.apply(); before = self.h.snapshot()
        with self.assertRaises(PlatformError) as error: self.apply(reason='Different public request')
        self.assertEqual(error.exception.code, 'OPERATION_REUSED'); self.assertEqual(before, self.h.snapshot())

    def test_boolean_versions_are_not_equal_to_integer_versions_during_exact_retry(self):
        self.apply(); before = self.h.snapshot()
        changed = [dict(d, expected_acceptance_revision=bool(d['expected_acceptance_revision'])) for d in self.args['knowledge_dispositions']]
        for extra in ({'expected_source_revision': True}, {'knowledge_dispositions': changed}):
            with self.assertRaises(PlatformError) as error: self.apply(**extra)
            self.assertEqual(error.exception.code, 'OPERATION_REUSED')
        self.assertEqual(before, self.h.snapshot())

    def test_undo_digest_confirmation_and_raw_parent_transaction_are_not_waived(self):
        self.apply(); plan = self.undo_plan(); before = self.h.snapshot()
        for kw in ({'plan_digest': plan['core_plan_digest']}, {'confirm_compensation': False}):
            with self.assertRaises(PlatformError): self.undo(plan, **kw)
        with self.store.transaction(), self.assertRaises(PlatformError): self.undo(plan)
        self.assertEqual(before, self.h.snapshot())

    def test_read_admin_tools_never_grant_write_accept_or_ordinary_agent_privilege(self):
        before = self.h.snapshot()
        with request_authority([self.f.scope], {'admin', 'read'}):
            self.assertTrue(self.api.preview(self.f.admin, self.f.scope, **self.args)['execution_available'])
            with self.assertRaises(PlatformError): self.apply()
        with self.assertRaises(PlatformError): self.api.preview(self.f.agent, self.f.scope, **self.args)
        self.assertEqual(before, self.h.snapshot())

    def test_tools_have_exact_schemas_capabilities_and_real_native_dispatch(self):
        from seraph_platform.service import ToolService, Credential
        service = ToolService(self.store, [])
        descriptors = {d['name']: d for d in service.descriptors()}
        name = 'entity_split_alias_apply'; schema = descriptors[name]['inputSchema']['properties']
        self.assertEqual(schema['confirm_release']['type'], 'boolean')
        self.assertEqual(schema['decisions']['type'], 'array')
        self.assertEqual(schema['knowledge_dispositions']['items']['properties']['action']['enum'], ['preserve_current_interpretation'])
        self.assertEqual(schema['targets']['items']['additionalProperties'], False)
        credential = Credential('0'*64, self.f.admin.principal_id, frozenset({self.f.scope}), self.store.clock()+60,
            permissions=frozenset({'admin', 'read', 'write', 'accept'}))
        args = dict(scope_id=self.f.scope, **self.args, plan_digest=self.plan['plan_digest'], reason='Synthetic dispatch',
            operation_id='tool-alias', confirm_release=True)
        result = service.call(credential, name, args)
        self.assertEqual(result['schema'], APPLY)
        self.assertTrue(service.call(credential, 'entity_split_alias_compensation_preview',
            dict(scope_id=self.f.scope, original_operation_id='tool-alias'))['execution_available'])

    def test_unknown_or_foreign_history_cursor_does_not_select_another_scope(self):
        self.apply(); other = self.store.create_scope(self.f.admin, 'Synthetic other alias scope')
        with self.assertRaises(PlatformError): self.api.get(self.f.admin, other, operation_id='public-alias')
        page = self.api.list(self.f.admin, self.f.scope, limit=1)
        cursor = str(self.store.db.execute("SELECT sequence FROM outbox WHERE aggregate_type='alias_partition_release'").fetchone()[0])
        for after in ('-1', '1x', cursor):
            with self.assertRaises(PlatformError): self.api.list(self.f.admin, other, after=after)
        self.assertFalse(page['has_more'])

    def test_corrupt_native_history_cannot_be_projected_as_a_successful_public_receipt(self):
        self.apply(); self.store.db.execute('DROP TRIGGER immutable_operations_update')
        with self.assertRaises(PlatformError): self.api.get(self.f.admin, self.f.scope, operation_id='public-alias')
        with self.assertRaises(PlatformError): self.api.list(self.f.admin, self.f.scope)


if __name__ == '__main__': unittest.main()
