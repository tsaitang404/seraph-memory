"""Native readback and guarded restoration of complete old alias topology."""
import copy
import json
import unittest
from unittest.mock import patch
from seraph_platform import PlatformError
from seraph_platform.core import digest, encode, request_authority
from seraph_platform.alias_partition_compensation import AliasPartitionCompensation
from seraph_platform.entity_redirects import EntityRedirects
from seraph_platform.trust import EvidenceTrust
from seraph_platform.review import KnowledgeReview
import test_alias_partition_release as fixtures


class AliasPartitionCompensationTests(unittest.TestCase):
    def setUp(self):
        self.h = fixtures.AliasPartitionReleaseTests()
        self.addCleanup(self.h.doCleanups)
        self.h.setUp()
        self.f = self.h.f
        self.api = AliasPartitionCompensation(self.f.store)

    def release(self, releases=('b',)):
        self.args = self.h.arguments(releases=releases)
        self.original = self.h.release(self.args)
        return self.original

    def plan(self):
        return self.api.preview(self.f.admin, self.f.scope, original_operation_id='partition-release')

    def undo(self, plan=None, **kw):
        args = dict(original_operation_id='partition-release', plan_digest=(plan or self.plan())['plan_digest'],
            reason='Synthetic exact original topology restoration', operation_id='partition-undo', confirm_compensation=True)
        args.update(kw)
        return self.api._compensate_local(self.f.admin, self.f.scope, **args)

    def rejected(self, plan, code=None, **kw):
        before = self.h.snapshot()
        with self.assertRaises(PlatformError) as error:
            self.undo(plan, **kw)
        if code:
            self.assertEqual(error.exception.code, code)
        self.assertEqual(before, self.h.snapshot())

    def test_original_native_receipt_readback_is_historical_and_readonly(self):
        receipt = self.release()
        before = self.h.snapshot(); changes = self.f.store.db.total_changes
        self.assertEqual(self.h.api._get(self.f.admin, self.f.scope, operation_id='partition-release'), receipt)
        self.assertEqual(before, self.h.snapshot())
        self.assertEqual(changes, self.f.store.db.total_changes)
        self.assertEqual(receipt['schema'], 'seraph.alias-partition-release/2')
        self.assertTrue(receipt['compensation_preview_required'])

    def test_parent_release_undo_restores_child_chain_and_keeps_knowledge_anchors(self):
        receipt = self.release()
        before = self.h.snapshot()
        plan = self.plan()
        self.assertTrue(plan['execution_available']); self.assertEqual(plan['changed_sections'], [])
        result = self.undo(plan)
        after = self.h.snapshot()
        for table in ('entities', 'entity_revisions', 'entity_keys', 'assertion_revisions', 'assertion_interpretations',
                'review_revisions', 'review_heads', 'acceptances', 'acceptance_history', 'knowledge_feedback', 'jobs'):
            self.assertEqual(before[table], after[table], table)
        for key in ('a', 'b', 'root'):
            resolution = EntityRedirects(self.f.store).resolve(self.f.admin, self.f.scope, entity_id=self.h.h.ids[key])
            self.assertEqual(resolution['canonical_id'], self.h.h.ids['root'])
        rows = self.f.store.db.execute('SELECT revision,state,target_id FROM entity_redirect_revisions WHERE source_id=? ORDER BY revision',
            (self.h.h.ids['b'],)).fetchall()
        self.assertEqual([tuple(r) for r in rows], [(1, 'active', self.h.h.ids['root']), (2, 'released', None), (3, 'active', self.h.h.ids['root'])])
        self.assertEqual(self.api.get(self.f.admin, self.f.scope, operation_id='partition-undo'), result)
        self.assertEqual(self.h.api._get(self.f.admin, self.f.scope, operation_id='partition-release'), receipt)
        self.assertFalse(self.plan()['execution_available'])

    def test_leaf_release_undo_restores_direct_target_which_is_still_an_alias(self):
        self.release(releases=('a',))
        plan = self.plan(); target = self.h.h.ids['b']
        self.assertEqual(plan['restorations'][0]['target_id'], target)
        self.assertTrue(EntityRedirects(self.f.store).resolve(self.f.admin, self.f.scope, entity_id=target)['redirected'])
        result = self.undo(plan)
        self.assertEqual(result['restored'][0]['target_id'], target)
        resolution = EntityRedirects(self.f.store).resolve(self.f.admin, self.f.scope, entity_id=self.h.h.ids['a'])
        self.assertEqual(resolution['path'][0]['target_id'], target)
        self.assertEqual(resolution['canonical_id'], self.h.h.ids['root'])

    def test_nested_multi_release_undo_restores_descendants_before_parents(self):
        receipt = self.release(releases=('a', 'b'))
        self.assertEqual({m['entity_id'] for m in receipt['compensation_checkpoint']['historical_knowledge']['entities']}, set(self.h.h.ids.values()))
        plan = self.plan()
        self.assertEqual([r['source_id'] for r in plan['restorations']], [self.h.h.ids['a'], self.h.h.ids['b']])
        result = self.undo(plan)
        self.assertEqual(len(result['restored']), 2)
        self.assertEqual(self.api.get(self.f.admin, self.f.scope, operation_id='partition-undo'), result)
        for key, target in (('a', 'b'), ('b', 'root')):
            path = EntityRedirects(self.f.store).resolve(self.f.admin, self.f.scope, entity_id=self.h.h.ids[key])['path']
            self.assertEqual(path[0]['target_id'], self.h.h.ids[target])
            self.assertEqual(path[0]['revision'], 3)

    def test_later_member_revision_need_not_equal_its_canonical_revision(self):
        key = self.h.h.ids['a']
        self.f.store.revise_entity(self.f.admin, self.f.scope, key, name='Synthetic revised alias', description='Synthetic',
            expected_revision=1, reason='Synthetic prior alias edit', operation_id='prior-alias-edit')
        EvidenceTrust(self.f.store).identity_attest(self.f.admin, self.f.scope, key, entity_revision=2,
            expected_attestation_revision=1, status='verified', namespace='history-split', external_key='a',
            reason='Synthetic prior identity review', operation_id='prior-alias-proof')
        self.h.drain()
        self.release(releases=('a',))
        self.h.api._get(self.f.admin, self.f.scope, operation_id='partition-release')
        self.undo()
        self.assertEqual(self.f.store.get_entity(self.f.admin, self.f.scope, key)['current_revision'], 2)

    def test_exact_undo_retry_after_later_release_returns_history_without_reapplying(self):
        self.release(); plan = self.plan(); first = self.undo(plan)
        with self.f.store.transaction():
            EntityRedirects(self.f.store)._append_in_transaction(self.f.admin, self.f.scope,
                source_id=self.h.h.ids['b'], target_id=None, state='released', expected_redirect_revision=3,
                expected_source_revision=1, expected_target_revision=None, reason='Synthetic later release', operation_id='later-release')
        before = self.h.snapshot(); changes = self.f.store.db.total_changes
        self.assertEqual(self.undo(plan), first)
        self.assertEqual(self.api.get(self.f.admin, self.f.scope, operation_id='partition-undo'), first)
        self.assertEqual(before, self.h.snapshot()); self.assertEqual(changes, self.f.store.db.total_changes)
        self.rejected(plan, code='OPERATION_REUSED', reason='Different compensation request')

    def test_actual_recall_still_has_old_l3_revision_after_undo(self):
        self.release(); self.undo()
        result = self.f.search('private', layer='L3')
        self.assertEqual(result['total'], 1)
        item = result['items'][0]
        self.assertEqual((item['assertion_id'], item['revision'], item['acceptance_revision']), (self.h.h.claim['assertion_id'], 1, 1))
        self.assertEqual(item['identity_interpretation']['endpoints']['subject_id']['interpreted_entity_id'], self.h.h.ids['root'])
        self.assertTrue(item['identity_interpretation']['endpoints']['subject_id']['pinned'])

    def test_new_knowledge_prevents_old_compensation_without_changing_history(self):
        receipt = self.release(); plan = self.plan()
        self.f.add('Synthetic later independent alias fact', subject_id=self.h.h.ids['b'], predicate='state',
            object_value=dict(type='string', value='new'))
        self.assertFalse(self.plan()['execution_available'])
        self.assertEqual(self.h.api._get(self.f.admin, self.f.scope, operation_id='partition-release'), receipt)
        self.rejected(plan, code='REVISION_CONFLICT')
        self.rejected(self.plan(), code='ALIAS_PARTITION_COMPENSATION_BLOCKED')

    def test_source_withdrawal_blocks_compensation_but_original_receipt_is_still_readable(self):
        receipt = self.release(); plan = self.plan()
        EvidenceTrust(self.f.store).source_attest(self.f.admin, self.f.scope, self.args['decision_source_id'],
            source_revision=1, expected_attestation_revision=1, status='retracted', origin_family='synthetic-independent',
            origin_ref='synthetic://partition', reason='Synthetic later review withdrawal', operation_id='withdraw-partition')
        self.rejected(plan, code='REVISION_CONFLICT')
        self.assertEqual(self.h.api._get(self.f.admin, self.f.scope, operation_id='partition-release'), receipt)

    def test_feedback_or_manual_acceptance_change_blocks_old_compensation(self):
        self.release(); plan = self.plan()
        KnowledgeReview(self.f.store).feedback(self.f.admin, self.f.scope, self.h.h.incoming['assertion_id'],
            assertion_revision=1, kind='uncertain', reason='Synthetic later feedback', operation_id='later-feedback')
        self.rejected(plan, code='REVISION_CONFLICT')

    def test_alias_release_and_reactivation_aba_never_restores_old_guard(self):
        self.release(); plan = self.plan()
        for state, expected in (('active', 2), ('released', 3)):
            with self.f.store.transaction():
                EntityRedirects(self.f.store)._append_in_transaction(self.f.admin, self.f.scope,
                    source_id=self.h.h.ids['b'], target_id=self.h.h.ids['root'] if state == 'active' else None,
                    state=state, expected_redirect_revision=expected, expected_source_revision=1,
                    expected_target_revision=1 if state == 'active' else None,
                    reason='Synthetic later identity ABA', operation_id='aba-'+state)
        self.rejected(plan, code='REVISION_CONFLICT')
        self.assertFalse(self.plan()['execution_available'])

    def test_second_restoration_failure_rolls_back_first_edge_and_all_journals(self):
        self.release(releases=('a', 'b')); plan = self.plan(); before = self.h.snapshot()
        native = EntityRedirects._restore_released_in_transaction; calls = []
        def fail_second(engine, *args, **kw):
            calls.append(kw['source_id'])
            if len(calls) == 2:
                raise RuntimeError('Synthetic second restoration failure')
            return native(engine, *args, **kw)
        with patch.object(EntityRedirects, '_restore_released_in_transaction', fail_second), self.assertRaises(RuntimeError):
            self.undo(plan)
        self.assertEqual(len(calls), 2); self.assertEqual(before, self.h.snapshot())

    def test_late_topology_verification_failure_rolls_back_complete_undo(self):
        self.release(); plan = self.plan(); before = self.h.snapshot()
        with patch.object(self.api, '_verify_restored', side_effect=RuntimeError('Synthetic late topology failure')):
            with self.assertRaises(RuntimeError):
                self.undo(plan)
        self.assertEqual(before, self.h.snapshot())

    def test_late_release_checkpoint_failure_also_rolls_back_original_release(self):
        args = self.h.arguments(); plan = self.h.preview(args); before = self.h.snapshot()
        with patch('seraph_platform.alias_partition_checkpoint.capture', side_effect=RuntimeError('Synthetic final checkpoint failure')):
            with self.assertRaises(RuntimeError):
                self.h.release(args, plan)
        self.assertEqual(before, self.h.snapshot())

    def test_authority_confirmation_and_parent_transaction_boundaries(self):
        self.release(); plan = self.plan(); before = self.h.snapshot()
        self.rejected(plan, code='REVIEW_CONFIRMATION_REQUIRED', confirm_compensation=False)
        with self.assertRaises(PlatformError):
            self.api.get(self.f.agent, self.f.scope, operation_id='partition-undo')
        with request_authority([self.f.scope], {'admin', 'read'}):
            self.assertTrue(self.plan()['execution_available'])
            self.rejected(plan)
        with self.f.store.transaction():
            self.rejected(plan, code='SPLIT_EXECUTION_CONTEXT')
        self.assertEqual(before, self.h.snapshot())

    def test_missing_native_receipt_guard_or_redirect_guard_fails_closed(self):
        self.release()
        for name in ('immutable_operations_update', 'entity_redirect_no_update'):
            sql = self.f.store.db.execute('SELECT sql FROM sqlite_master WHERE name=?', (name,)).fetchone()[0]
            self.f.store.db.execute('DROP TRIGGER '+name)
            with self.assertRaises(PlatformError):
                self.h.api._get(self.f.admin, self.f.scope, operation_id='partition-release')
            self.f.store.db.execute(sql)
        self.assertFalse(self.plan()['execution_available'])  # Schema cookie never returns to the old value.

    def test_tracked_direct_sql_without_an_outbox_event_still_invalidates_compensation(self):
        self.release(); plan = self.plan()
        self.f.store.db.execute('UPDATE jobs SET attempts=attempts+1 WHERE id=(SELECT id FROM jobs LIMIT 1)')
        fresh = self.plan()
        self.assertIn('scope_mutation_guard', fresh['changed_sections'])
        self.rejected(plan, code='REVISION_CONFLICT')

    def test_unrelated_scope_creation_keeps_original_plan_valid(self):
        self.release(); plan = self.plan()
        self.f.store.create_scope(self.f.admin, 'Synthetic other scope')
        fresh = self.plan()
        self.assertEqual(fresh, plan)
        self.assertTrue(self.undo(plan)['original_topology_restored'])

    def test_other_scope_evidence_and_profile_keep_original_undo_valid(self):
        from seraph_platform.profiles import Profiles
        self.release();plan=self.plan()
        other=self.f.store.create_scope(self.f.admin,'Other business activity')
        self.f.store.record_source(self.f.admin,other,system='synthetic',external_id='other-evidence',
            content='Unrelated synthetic evidence',operation_id='other-source')
        Profiles(self.f.store).create(self.f.admin,other,name='Other profile',description='Synthetic',operation_id='other-profile')
        self.assertEqual(plan,self.plan())
        self.assertTrue(self.undo(plan)['original_topology_restored'])

    def test_historical_v1_checkpoint_keeps_global_fence(self):
        from seraph_platform.alias_partition_checkpoint import capture
        def legacy(*args,**kwargs):
            kwargs['checkpoint_schema']='seraph.alias-partition-checkpoint/1'
            return capture(*args,**kwargs)
        with patch('seraph_platform.alias_partition_checkpoint.capture',legacy):self.release()
        plan=self.plan();self.assertTrue(plan['execution_available'])
        self.f.store.create_scope(self.f.admin,'Other legacy activity')
        self.assertIn('ordinary_nonoperation_frontier',self.plan()['changed_sections'])
        self.rejected(plan,code='REVISION_CONFLICT')

    def test_malformed_checkpoint_shapes_fail_with_native_integrity_error(self):
        from seraph_platform.alias_partition_receipts import _checkpoint
        for value in (None,[],True,'synthetic malformed checkpoint',
                *[dict(schema=schema,current_knowledge={},historical_knowledge={}) for schema in (None,1,[],{})]):
            with self.subTest(value=value),self.assertRaises(PlatformError) as error:_checkpoint(value,self.f.scope)
            self.assertEqual(error.exception.code,'MAPPING_INTEGRITY')

    def test_forged_digest_and_mutated_caller_copy_cannot_authorize_compensation(self):
        self.release(); plan = self.plan(); original = copy.deepcopy(plan)
        plan['restorations'][0]['target_id'] = self.h.h.ids['target']
        self.assertEqual(self.plan(), original)
        self.rejected(dict(original, plan_digest='0'*64), code='REVISION_CONFLICT')

    def test_legacy_native_receipt_is_readable_but_never_receives_guessed_compensation(self):
        native = self.f.store._command
        def old_writer(session, scope, permission, operation, kind, payload, action):
            def legacy():
                result = action()
                # The historical v1 writer used the entity marker, before the
                # actor-scoped command marker was introduced in v2.
                args = payload['arguments']
                self.f.store._event(scope, 'entity', args['source_entity_id'], args['expected_source_revision'],
                    'identity.alias_partition_released', operation)
                result['schema'] = 'seraph.alias-partition-release/1'
                for key in ('compensation_checkpoint', 'original_members', 'compensation_preview_required'):
                    result.pop(key, None)
                return result
            return native(session, scope, permission, operation, kind, payload, legacy if kind == 'entity.split_alias_release' else action)
        with patch.object(self.f.store, '_command', old_writer):
            receipt = self.release()
        self.assertEqual(self.h.api._get(self.f.admin, self.f.scope, operation_id='partition-release'), receipt)
        plan = self.plan(); self.assertEqual(plan['blockers'], ['ALIAS_PARTITION_CHECKPOINT_REQUIRED'])
        self.rejected(plan, code='ALIAS_PARTITION_COMPENSATION_BLOCKED')

    def test_different_scope_does_not_expose_a_matching_receipt(self):
        self.release(); other = self.f.store.create_scope(self.f.admin, 'Synthetic unrelated scope')
        with self.assertRaises(PlatformError):
            self.h.api._get(self.f.admin, other, operation_id='partition-release')
        with self.assertRaises(PlatformError):
            self.api.preview(self.f.admin, other, original_operation_id='partition-release')

    def test_returned_receipt_mutation_does_not_change_the_native_proof(self):
        original = self.release(); returned = self.h.api._get(self.f.admin, self.f.scope, operation_id='partition-release')
        returned['original_members'][0]['direct_target_id'] = 'caller-edit'
        returned['compensation_checkpoint']['current_knowledge']['entities'].clear()
        self.assertEqual(self.h.api._get(self.f.admin, self.f.scope, operation_id='partition-release'), original)
        self.assertTrue(self.plan()['execution_available'])

    def test_receipt_without_middle_member_cannot_become_an_undo_authority(self):
        self.release(releases=('a', 'b'))
        sql = self.f.store.db.execute("SELECT sql FROM sqlite_master WHERE name='immutable_operations_update'").fetchone()[0]
        value = json.loads(self.f.store.db.execute('SELECT result_json FROM operations WHERE operation_id=?', ('partition-release',)).fetchone()[0])
        value['original_members'] = [m for m in value['original_members'] if m['entity_id'] != self.h.h.ids['b']]
        self.f.store.db.execute('DROP TRIGGER immutable_operations_update')
        self.f.store.db.execute('UPDATE operations SET result_json=? WHERE operation_id=?', (json.dumps(value), 'partition-release'))
        self.f.store.db.execute(sql)
        with self.assertRaises(PlatformError):
            self.h.api._get(self.f.admin, self.f.scope, operation_id='partition-release')
        with self.assertRaises(PlatformError):
            self.plan()

    def test_compensation_readback_requires_its_own_kind_and_exact_native_edges(self):
        self.release(); self.undo()
        with self.assertRaises(PlatformError):
            self.api.get(self.f.admin, self.f.scope, operation_id='partition-release')
        sql = self.f.store.db.execute("SELECT sql FROM sqlite_master WHERE name='entity_redirect_no_update'").fetchone()[0]
        self.f.store.db.execute('DROP TRIGGER entity_redirect_no_update')
        self.f.store.db.execute('UPDATE entity_redirect_revisions SET reason=? WHERE source_id=? AND revision=3',
            ('Synthetic altered history', self.h.h.ids['b']))
        self.f.store.db.execute(sql)
        with self.assertRaises(PlatformError):
            self.api.get(self.f.admin, self.f.scope, operation_id='partition-undo')

    def test_restore_primitive_refuses_an_unrelated_target_or_a_different_release(self):
        self.release(); member = self.h.h.ids['b']; target = self.h.h.ids['root']
        release_op = 'split-alias-edge:' + digest([self.f.admin.principal_id, 'partition-release', member])
        path = EntityRedirects(self.f.store).resolve(self.f.admin, self.f.scope, entity_id=target)['path']
        args = dict(source_id=member, target_id=target, expected_redirect_revision=2, released_operation_id=release_op,
            expected_source_revision=1, expected_target_revision=1, expected_target_path_digest=digest(path),
            reason='Synthetic guarded primitive', operation_id='guarded-primitive')
        before = self.h.snapshot()
        for change in ({'target_id': self.h.h.ids['target']}, {'released_operation_id': 'unrelated-release'},
                {'expected_target_path_digest': '0'*64}):
            with self.f.store.transaction(), self.assertRaises(PlatformError):
                EntityRedirects(self.f.store)._restore_released_in_transaction(self.f.admin, self.f.scope, **dict(args, **change))
        self.assertEqual(before, self.h.snapshot())

    def test_final_undo_event_failure_rolls_back_all_restored_edges(self):
        self.release(releases=('a', 'b')); plan = self.plan(); before = self.h.snapshot()
        native = self.f.store._event
        def fail_final(*args, **kw):
            if len(args) > 4 and args[4] == 'identity.alias_partition_compensated':
                raise RuntimeError('Synthetic final compensation journal failure')
            return native(*args, **kw)
        with patch.object(self.f.store, '_event', fail_final), self.assertRaises(RuntimeError):
            self.undo(plan)
        self.assertEqual(before, self.h.snapshot())

    def test_two_admins_can_reuse_operation_names_without_breaking_either_history(self):
        from seraph_platform import Session
        from seraph_platform.entity_split_alias_release import AliasPartitionRelease
        from seraph_platform.entity_split_identity import SplitIdentityPreview
        original = self.release(); original_undo = self.undo(); f = self.f
        actor = Session(f.store.provision_principal(f.admin, 'Synthetic second administrator', admin=True))
        f.store.set_grants(f.admin, actor.principal_id, f.scope, ['read', 'write', 'accept'])
        later = f.store.create_entity(f.admin, f.scope, namespace='history-split', external_key='c', type_key='host',
            name='Synthetic later alias', operation_id='later-entity')['entity_id']
        EvidenceTrust(f.store).identity_attest(f.admin, f.scope, later, entity_revision=1, expected_attestation_revision=0,
            status='verified', namespace='history-split', external_key='c', reason='Synthetic later identity', operation_id='later-proof')
        f.add('Synthetic later unpinned alias fact', subject_id=later, predicate='state', object_value=dict(type='string', value='later'))
        with f.store.transaction():
            EntityRedirects(f.store)._append_in_transaction(f.admin, f.scope, source_id=later, target_id=self.h.h.ids['root'],
                state='active', expected_redirect_revision=0, expected_source_revision=1, expected_target_revision=1,
                reason='Synthetic later alias', operation_id='later-alias')
        self.h.drain()
        args = self.h.h.args(); raw = SplitIdentityPreview(f.store).preview(actor, f.scope, **args)
        args['decisions'] = [dict(entity_id=m['entity_id'], expected_entity_revision=m['entity_revision'],
            expected_redirect_revision=m['redirect_revision'], expected_keys_fingerprint=m['key_inventory_fingerprint'],
            action='release_alias' if m['entity_id'] == later else 'retain_redirect_edge') for m in raw['members']]
        raw = SplitIdentityPreview(f.store).preview(actor, f.scope, **args)
        args['knowledge_dispositions'] = [dict(assertion_id=r['assertion_id'], assertion_revision=r['revision'],
            expected_body_fingerprint=r['body_fingerprint'], expected_acceptance_revision=r['acceptance_head_revision'] or 0,
            action='preserve_current_interpretation') for r in raw['historical_impact']['revisions'] if r['canonical_interpretation_changes']]
        src = f.store.record_source(actor, f.scope, system='synthetic.second-partition', external_id='decision',
            content=encode(raw['identity_review']['review_template']), operation_id='second-decision')
        EvidenceTrust(f.store).source_attest(actor, f.scope, src['source_id'], source_revision=1, expected_attestation_revision=0,
            status='verified', origin_family='synthetic-independent', origin_ref='synthetic://second-partition',
            reason='Synthetic independent second partition review', operation_id='second-review')
        self.h.drain(); args.update(decision_source_id=src['source_id'], decision_source_revision=1)
        api = AliasPartitionRelease(f.store); plan = api.preview(actor, f.scope, **args)
        second = api._release_local(actor, f.scope, arguments=args, plan_digest=plan['plan_digest'],
            reason='Synthetic second actor release', operation_id='partition-release', confirm_release=True)
        self.assertEqual(api._get(actor, f.scope, operation_id='partition-release'), second)
        self.assertEqual(api._get(f.admin, f.scope, operation_id='partition-release'), original)
        undo = AliasPartitionCompensation(f.store); plan = undo.preview(actor, f.scope, original_operation_id='partition-release')
        second_undo = undo._compensate_local(actor, f.scope, original_operation_id='partition-release', plan_digest=plan['plan_digest'],
            reason='Synthetic second actor restoration', operation_id='partition-undo', confirm_compensation=True)
        before = self.h.snapshot(); changes = f.store.db.total_changes
        self.assertEqual(undo.get(actor, f.scope, operation_id='partition-undo'), second_undo)
        self.assertEqual(undo.get(f.admin, f.scope, operation_id='partition-undo'), original_undo)
        self.assertEqual(api._get(actor, f.scope, operation_id='partition-release'), second)
        self.assertEqual(api._get(f.admin, f.scope, operation_id='partition-release'), original)
        self.assertEqual(before, self.h.snapshot()); self.assertEqual(changes, f.store.db.total_changes)


if __name__ == '__main__':
    unittest.main()
