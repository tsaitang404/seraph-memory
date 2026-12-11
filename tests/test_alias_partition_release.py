"""Private alias release preserves historical meaning and rolls back as a unit."""
import copy
import unittest
from unittest.mock import patch
from seraph_platform import PlatformError
from seraph_platform.core import encode, digest
from seraph_platform.entity_split_alias_release import AliasPartitionRelease
from seraph_platform.entity_redirects import EntityRedirects
from seraph_platform.assertion_interpretation import AssertionInterpretation
from seraph_platform.trust import EvidenceTrust
from seraph_platform.review import KnowledgeReview
import test_entity_split_history as fixtures


class AliasPartitionReleaseTests(unittest.TestCase):
    def setUp(self):
        self.h = fixtures.SplitHistoryTests()
        self.addCleanup(self.h.doCleanups)
        self.h.setUp()
        self.f = self.h.f
        self.drain()
        self.api = AliasPartitionRelease(self.f.store)

    def drain(self):
        from seraph_platform.promotion import Promotion
        for _ in range(50):
            if Promotion(self.f.store).run_one(self.f.admin, self.f.scope)['state'] == 'idle':
                break
        else:
            self.fail('Synthetic knowledge jobs did not drain')

    def arguments(self, releases=('b',), action='preserve_current_interpretation', approve=True):
        args = self.h.args()
        initial = self.h.api.preview(self.f.admin, self.f.scope, **args)
        released = {self.h.ids[k] for k in releases}
        args['decisions'] = [dict(entity_id=r['entity_id'], expected_entity_revision=r['entity_revision'],
            expected_redirect_revision=r['redirect_revision'], expected_keys_fingerprint=r['key_inventory_fingerprint'],
            action='release_alias' if r['entity_id'] in released else 'retain_redirect_edge') for r in initial['members']]
        raw = self.h.api.preview(self.f.admin, self.f.scope, **args)
        args['knowledge_dispositions'] = [dict(assertion_id=r['assertion_id'], assertion_revision=r['revision'],
            expected_body_fingerprint=r['body_fingerprint'], expected_acceptance_revision=r['acceptance_head_revision'] or 0,
            action=action) for r in raw['historical_impact']['revisions'] if r['canonical_interpretation_changes']]
        if approve:
            source = self.f.store.record_source(self.f.admin, self.f.scope, system='synthetic.partition', external_id='decision',
                content=encode(raw['identity_review']['review_template']), operation_id='partition-source')
            EvidenceTrust(self.f.store).source_attest(self.f.admin, self.f.scope, source['source_id'], source_revision=1,
                expected_attestation_revision=0, status='verified', origin_family='synthetic-independent',
                origin_ref='synthetic://partition', reason='Synthetic full partition review', operation_id='partition-proof')
            args.update(decision_source_id=source['source_id'], decision_source_revision=1)
            self.drain()
        return args

    def preview(self, args):
        return self.api.preview(self.f.admin, self.f.scope, **args)

    def release(self, args, plan=None, **kw):
        call = dict(arguments=args, plan_digest=(plan or self.preview(args))['plan_digest'],
            reason='Synthetic preserve-only alias partition', operation_id='partition-release', confirm_release=True)
        call.update(kw)
        return self.api._release_local(self.f.admin, self.f.scope, **call)

    def snapshot(self):
        tables = ['entities', 'entity_revisions', 'entity_keys', 'entity_redirect_heads', 'entity_redirect_revisions',
            'assertion_revisions', 'assertion_interpretations', 'review_revisions', 'review_heads', 'acceptances',
            'acceptance_history', 'knowledge_feedback', 'jobs', 'operations', 'outbox', 'read_mutation_events']
        return {name: [tuple(r) for r in self.f.store.db.execute('SELECT * FROM '+name+' ORDER BY rowid')] for name in tables}

    def rejected(self, args, plan=None, code=None, **kw):
        before = self.snapshot()
        with self.assertRaises(PlatformError) as error:
            self.release(args, plan, **kw)
        if code:
            self.assertEqual(error.exception.code, code)
        self.assertEqual(before, self.snapshot())

    def test_release_retains_child_edge_original_keys_old_l3_and_all_endpoint_meanings(self):
        args = self.arguments()
        plan = self.preview(args)
        before = self.snapshot()
        self.assertTrue(plan['internal_release_available'])
        self.assertFalse(plan['public_write_available'])
        self.assertEqual(before, self.snapshot())
        result = self.release(args, plan)
        after = self.snapshot()
        for table in ('entities', 'entity_revisions', 'entity_keys', 'assertion_revisions', 'review_revisions',
                'review_heads', 'acceptances', 'acceptance_history', 'knowledge_feedback', 'jobs'):
            self.assertEqual(before[table], after[table], table)
        for key in ('a', 'b'):
            self.assertEqual(EntityRedirects(self.f.store).resolve(self.f.admin, self.f.scope,
                entity_id=self.h.ids[key])['canonical_id'], self.h.ids['b'])
        original_child = self.f.store.db.execute('SELECT revision FROM entity_redirect_heads WHERE source_id=?',
            (self.h.ids['a'],)).fetchone()[0]
        self.assertEqual(original_child, 1)
        interpreter = AssertionInterpretation(self.f.store)
        old = interpreter.read(self.f.admin, self.f.scope, assertion_id=self.h.claim['assertion_id'], assertion_revision=1)
        incoming = interpreter.read(self.f.admin, self.f.scope, assertion_id=self.h.incoming['assertion_id'], assertion_revision=1)
        self.assertEqual(old['endpoints']['subject_id']['interpreted_entity_id'], self.h.ids['root'])
        self.assertEqual(incoming['endpoints']['object_entity_id']['interpreted_entity_id'], self.h.ids['root'])
        self.assertEqual(result['preserved_versions'], 2)
        self.assertTrue(result['historical_meanings_preserved'])
        self.assertFalse(result['knowledge_reassigned'])
        self.assertFalse(result['compensation_available'])
        self.assertFalse(result['full_split_complete'])

    def test_multiple_explicit_releases_match_the_full_projected_partition(self):
        args = self.arguments(releases=('a', 'b'))
        result = self.release(args)
        self.assertEqual(len(result['releases']), 2)
        for key in ('a', 'b', 'root', 'target'):
            self.assertEqual(EntityRedirects(self.f.store).resolve(self.f.admin, self.f.scope,
                entity_id=self.h.ids[key])['canonical_id'], self.h.ids[key])

    def test_actual_l2_l3_recall_retains_old_meanings_and_later_source_withdrawal_still_filters(self):
        args = self.arguments()
        self.release(args)
        l2 = self.f.search('private', layer='L2')
        incoming = next(i for i in l2['items'] if i['assertion_id'] == self.h.incoming['assertion_id'])
        endpoint = incoming['entity_resolution']['endpoints']['object_entity_id']
        self.assertEqual(endpoint['canonical_id'], self.h.ids['root'])
        self.assertEqual(endpoint['live_canonical_id'], self.h.ids['b'])
        l3 = self.f.search('private', layer='L3')
        self.assertEqual(l3['total'], 1)
        old = l3['items'][0]
        self.assertEqual((old['assertion_id'], old['revision'], old['acceptance_revision']),
            (self.h.claim['assertion_id'], 1, 1))
        self.assertEqual(old['entity_resolution']['endpoints']['subject_id']['canonical_id'], self.h.ids['root'])
        EvidenceTrust(self.f.store).source_attest(self.f.admin, self.f.scope, self.h.evidence['source_id'],
            source_revision=1, expected_attestation_revision=0, status='retracted',
            origin_family='synthetic-independent', origin_ref='synthetic://original-evidence',
            reason='Synthetic later evidence withdrawal', operation_id='withdraw-original')
        self.assertEqual(self.f.search('private', layer='L3')['total'], 0)
        self.assertEqual(self.f.store.db.execute('SELECT status FROM acceptances WHERE assertion_id=?',
            (self.h.claim['assertion_id'],)).fetchone()[0], 'accepted')

    def test_exact_retry_after_later_identity_change_is_historical_and_never_releases_again(self):
        args = self.arguments()
        plan = self.preview(args)
        first = self.release(args, plan)
        with self.f.store.transaction():
            EntityRedirects(self.f.store)._append_in_transaction(self.f.admin, self.f.scope,
                source_id=self.h.ids['b'], target_id=self.h.ids['root'], state='active', expected_redirect_revision=2,
                expected_source_revision=1, expected_target_revision=1, reason='Synthetic later identity', operation_id='later-alias')
        before = self.snapshot()
        self.assertEqual(first, self.release(args, plan))
        self.assertEqual(before, self.snapshot())
        self.rejected(args, plan, code='OPERATION_REUSED', reason='Different request')

    def test_missing_review_confirmation_and_reverification_choice_never_release(self):
        args = self.arguments(approve=False)
        self.assertIn('SPLIT_IDENTITY_DECISION_REVIEW_REQUIRED', self.preview(args)['blockers'])
        self.rejected(args, code='SPLIT_REVIEW_REQUIRED')
        args = self.arguments(action='require_reverification')
        self.assertIn('SPLIT_ALIAS_PRESERVATION_REQUIRED', self.preview(args)['blockers'])
        self.rejected(args, code='SPLIT_REVIEW_REQUIRED')
        self.rejected(args, confirm_release=False, code='REVIEW_CONFIRMATION_REQUIRED')

    def test_late_partition_verification_failure_rolls_back_releases_pins_and_child_receipt(self):
        args = self.arguments()
        plan = self.preview(args)
        before = self.snapshot()
        with patch.object(self.api, '_verify_partition', side_effect=RuntimeError('Synthetic late failure')):
            with self.assertRaises(RuntimeError):
                self.release(args, plan)
        self.assertEqual(before, self.snapshot())

    def test_second_release_failure_rolls_back_first_release_and_preparation(self):
        args = self.arguments(releases=('a', 'b'))
        plan = self.preview(args)
        native = EntityRedirects._append_in_transaction
        seen = []
        def fail_second(api, *a, **kw):
            seen.append(kw['source_id'])
            if len(seen) == 2:
                raise RuntimeError('Synthetic second release failure')
            return native(api, *a, **kw)
        before = self.snapshot()
        with patch.object(EntityRedirects, '_append_in_transaction', fail_second):
            with self.assertRaises(RuntimeError):
                self.release(args, plan)
        self.assertEqual(len(seen), 2)
        self.assertEqual(before, self.snapshot())

    def test_feedback_after_preview_requires_a_fresh_plan(self):
        args = self.arguments()
        plan = self.preview(args)
        KnowledgeReview(self.f.store).feedback(self.f.admin, self.f.scope, self.h.incoming['assertion_id'],
            assertion_revision=1, kind='uncertain', reason='Synthetic later feedback', operation_id='later-feedback')
        self.rejected(args, plan, code='REVISION_CONFLICT')

    def test_new_knowledge_after_review_invalidates_partition_review(self):
        args = self.arguments()
        plan = self.preview(args)
        self.f.add('Synthetic later alias fact', subject_id=self.h.ids['a'], predicate='state',
            object_value=dict(type='string', value='new'))
        self.rejected(args, plan, code='REVISION_CONFLICT')

    def test_preexisting_child_preparation_cannot_be_adopted(self):
        from seraph_platform.entity_split_knowledge_prepare import SplitKnowledgePreparation
        args = self.arguments()
        plan = self.preview(args)
        child = 'split-alias-knowledge:' + digest([self.f.admin.principal_id, 'partition-release'])
        preparation = SplitKnowledgePreparation(self.f.store)
        preparation._prepare_local(self.f.admin, self.f.scope, arguments=args,
            plan_digest=plan['preparation_plan_digest'], reason='Synthetic earlier preparation',
            operation_id=child, confirm_prepare=True)
        self.rejected(args, plan)

    def test_caller_owned_arguments_detached_and_forged_plan_digest_refused(self):
        args = self.arguments()
        plan = self.preview(args)
        original = copy.deepcopy(plan)
        args['decisions'][0]['action'] = 'invalid'
        self.assertEqual(plan, original)
        args = self.arguments()
        self.rejected(args, dict(plan, plan_digest='0'*64), code='REVISION_CONFLICT')

    def test_nonadmin_and_insufficient_request_authority_cannot_release(self):
        from seraph_platform.core import request_authority
        args = self.arguments()
        plan = self.preview(args)
        before = self.snapshot()
        with self.assertRaises(PlatformError):
            self.api._release_local(self.f.agent, self.f.scope, arguments=args, plan_digest=plan['plan_digest'],
                reason='Synthetic unauthorized request', operation_id='unauthorized', confirm_release=True)
        with request_authority(frozenset({self.f.scope}), frozenset({'admin', 'read'})):
            self.rejected(args, plan)
        self.assertEqual(before, self.snapshot())

    def test_parent_transaction_cannot_hide_prior_writes(self):
        args = self.arguments()
        plan = self.preview(args)
        with self.f.store.transaction():
            self.rejected(args, plan, code='SPLIT_EXECUTION_CONTEXT')

    def test_final_partition_event_failure_rolls_back_every_native_change(self):
        args = self.arguments()
        plan = self.preview(args)
        before = self.snapshot()
        native = self.f.store._event
        def fail_final(*a, **kw):
            if len(a) > 4 and a[4] == 'identity.alias_partition_released':
                raise RuntimeError('Synthetic final partition journal failure')
            return native(*a, **kw)
        with patch.object(self.f.store, '_event', fail_final):
            with self.assertRaises(RuntimeError):
                self.release(args, plan)
        self.assertEqual(before, self.snapshot())

    def test_withdrawn_review_after_preview_cannot_release(self):
        args = self.arguments()
        plan = self.preview(args)
        EvidenceTrust(self.f.store).source_attest(self.f.admin, self.f.scope, args['decision_source_id'],
            source_revision=1, expected_attestation_revision=1, status='retracted',
            origin_family='synthetic-independent', origin_ref='synthetic://partition',
            reason='Synthetic review correction', operation_id='withdraw-review')
        self.rejected(args, plan, code='REVISION_CONFLICT')

    def test_mapped_notes_remain_blocked_without_a_complete_identity_note_protocol(self):
        import test_entity_merge_imports as imports
        from seraph_platform.entity_split_identity import SplitIdentityPreview
        h = imports.ImportedMergeTests()
        self.addCleanup(h.doCleanups)
        h.setUp()
        h.bind_sync_note(0)
        h.plan = h.preview()
        h.apply()
        args = dict(source_entity_id=h.ids[1], expected_source_revision=1,
            targets=[dict(entity_id=h.ids[0], expected_revision=1)])
        raw = SplitIdentityPreview(h.store).preview(h.f.admin, h.f.scope, **args)
        args['decisions'] = [dict(entity_id=r['entity_id'], expected_entity_revision=r['entity_revision'],
            expected_redirect_revision=r['redirect_revision'], expected_keys_fingerprint=r['key_inventory_fingerprint'],
            action='release_alias' if r['entity_id'] == h.ids[0] else 'retain_redirect_edge') for r in raw['members']]
        api = AliasPartitionRelease(h.store)
        plan = api.preview(h.f.admin, h.f.scope, **args)
        self.assertIn('SPLIT_NOTE_FENCING_REQUIRED', plan['blockers'])
        self.assertFalse(plan['internal_release_available'])
        before = h.snapshot()
        with self.assertRaises(PlatformError):
            api._release_local(h.f.admin, h.f.scope, arguments=args, plan_digest=plan['plan_digest'],
                reason='Synthetic blocked mapped alias release', operation_id='blocked-notes', confirm_release=True)
        self.assertEqual(before, h.snapshot())

    def test_no_public_tool_or_false_claim_of_complete_split(self):
        from seraph_platform.service import ToolService
        names = {d['name'] for d in ToolService(self.f.store, []).descriptors()}
        self.assertNotIn('entity_split_alias_release', names)
        args = self.arguments()
        result = self.release(args)
        self.assertFalse(result['public_write_available'])
        self.assertFalse(result['identity_attestations_transferred'])

    def test_unknown_scope_and_foreign_key_contracts_cannot_be_silently_retained(self):
        self.f.store.db.execute('CREATE TABLE unknown_alias_reference(id TEXT PRIMARY KEY, scope_id TEXT, entity_id TEXT REFERENCES entities(id))')
        self.f.store.db.execute('INSERT INTO unknown_alias_reference VALUES (?,?,?)', ('unknown', self.f.scope, self.h.ids['a']))
        args = self.arguments()
        plan = self.preview(args)
        self.assertIn('SPLIT_ALIAS_REFERENCE_REVIEW_REQUIRED', plan['blockers'])
        self.assertIn('unknown_alias_reference', plan['unreviewed_reference_tables'])
        self.rejected(args, plan, code='SPLIT_REVIEW_REQUIRED')

    def test_recoverable_task_cannot_be_copied_across_a_live_identity_change(self):
        from seraph_platform.queue import JobQueue
        args = self.arguments()
        job = JobQueue(self.f.store).enqueue(self.f.admin, self.f.scope, kind='knowledge.verify',
            dedupe_key='synthetic-active-partition-job', payload=dict(assertion_id=self.h.incoming['assertion_id'], assertion_revision=1),
            input_versions=[])
        JobQueue(self.f.store).claim(self.f.admin, self.f.scope, kinds=['knowledge.verify'], job_id=job['id'])
        plan = self.preview(args)
        self.assertIn('SPLIT_ALIAS_REFERENCE_REVIEW_REQUIRED', plan['blockers'])
        self.assertIn('RECOVERABLE_TASKS_REQUIRE_REVIEW', plan['scope_contract']['reason_codes'])
        self.rejected(args, plan, code='SPLIT_REVIEW_REQUIRED')


if __name__ == '__main__':
    unittest.main()
