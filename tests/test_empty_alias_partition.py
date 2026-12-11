"""Zero affected versions is an explicit reviewed identity-only operation."""
import json
import unittest
from unittest.mock import patch
from seraph_platform import PlatformError
from seraph_platform.core import encode, request_authority
from seraph_platform.entity_redirects import EntityRedirects
from seraph_platform.entity_split_alias_commands import EntitySplitAliasCommands
from seraph_platform.entity_split_knowledge_prepare import SplitKnowledgePreparation
from seraph_platform.split_preparation_checkpoint import PreparationCompensation, capture
from seraph_platform.trust import EvidenceTrust
from seraph_platform.promotion import Promotion
import test_retrieval as fixtures


class EmptyAliasPartitionTests(unittest.TestCase):
    def setUp(self):
        self.f = fixtures.RetrievalTests(); self.addCleanup(self.f.doCleanups); self.f.setUp()
        self.store = self.f.store; self.api = EntitySplitAliasCommands(self.store); self.ids = {}
        for key in ('a', 'b', 'root'):
            self.ids[key] = self.store.create_entity(self.f.admin, self.f.scope, namespace='empty-alias', external_key=key,
                type_key='host', name=key, operation_id='entity-'+key)['entity_id']
            EvidenceTrust(self.store).identity_attest(self.f.admin, self.f.scope, self.ids[key], entity_revision=1,
                expected_attestation_revision=0, status='verified', namespace='empty-alias', external_key=key,
                reason='Synthetic independent identity', operation_id='proof-'+key)
        for left, right in (('a', 'b'), ('b', 'root')):
            with self.store.transaction():
                EntityRedirects(self.store)._append_in_transaction(self.f.admin, self.f.scope, source_id=self.ids[left],
                    target_id=self.ids[right], state='active', expected_redirect_revision=0, expected_source_revision=1,
                    expected_target_revision=1, reason='Synthetic old alias', operation_id='alias-'+left)
        self.drain()

    def drain(self):
        for _ in range(50):
            if Promotion(self.store).run_one(self.f.admin, self.f.scope)['state'] == 'idle': return
        self.fail('Synthetic tasks did not drain')

    def arguments(self, releases=('b',), approve=True, explicit=True, label='review'):
        base = dict(source_entity_id=self.ids['root'], expected_source_revision=1)
        initial = self.api.preview(self.f.admin, self.f.scope, **base)
        selected = {self.ids[k] for k in releases}
        base.update(targets=initial['normalized_targets'], decisions=[dict(entity_id=m['entity_id'],
            expected_entity_revision=m['entity_revision'], expected_redirect_revision=m['redirect_revision'],
            expected_keys_fingerprint=m['key_inventory_fingerprint'], action='release_alias' if m['entity_id'] in selected else 'retain_redirect_edge') for m in initial['members']])
        if explicit: base['knowledge_dispositions'] = []
        if approve:
            projected = self.api.preview(self.f.admin, self.f.scope, **base)
            source = self.store.record_source(self.f.admin, self.f.scope, system='synthetic.empty-partition', external_id=label,
                content=encode(projected['identity_review']['review_template']), operation_id=label+':source')
            EvidenceTrust(self.store).source_attest(self.f.admin, self.f.scope, source['source_id'], source_revision=1,
                expected_attestation_revision=0, status='verified', origin_family='synthetic-independent',
                origin_ref='synthetic://'+label, reason='Synthetic complete zero-impact review', operation_id=label+':proof')
            self.drain(); base.update(decision_source_id=source['source_id'], decision_source_revision=1)
        return base

    def apply(self, args, plan=None, **extra):
        call = dict(args, plan_digest=(plan or self.api.preview(self.f.admin, self.f.scope, **args))['plan_digest'],
            reason='Synthetic reviewed identity-only partition', operation_id='empty-release', confirm_release=True)
        call.update(extra); return self.api.apply(self.f.admin, self.f.scope, **call)

    def undo_plan(self): return self.api.compensation_preview(self.f.admin, self.f.scope, original_operation_id='empty-release')

    def undo(self, plan):
        return self.api.compensate(self.f.admin, self.f.scope, original_operation_id='empty-release', plan_digest=plan['plan_digest'],
            reason='Synthetic original alias topology', operation_id='empty-undo', confirm_compensation=True)

    def snapshot(self):
        names = ('entity_keys', 'entity_redirect_heads', 'entity_redirect_revisions', 'assertions', 'assertion_revisions',
            'assertion_interpretations', 'sources', 'source_revisions', 'review_heads', 'review_revisions', 'acceptances',
            'acceptance_history', 'knowledge_feedback', 'jobs', 'operations', 'outbox', 'read_mutation_events')
        return {name: [tuple(r) for r in self.store.db.execute('SELECT * FROM '+name+' ORDER BY rowid')] for name in names}

    def test_no_knowledge_release_get_history_and_undo_create_no_knowledge_evidence_or_scores(self):
        args = self.arguments(); plan = self.api.preview(self.f.admin, self.f.scope, **args)
        self.assertTrue(plan['identity_only']); self.assertTrue(plan['execution_available'])
        self.assertEqual(plan['historical_impact']['related_revisions'], 0)
        before = self.snapshot(); result = self.apply(args, plan)
        self.assertEqual(result['preserved_versions'], 0)
        native = self.api.core._get(self.f.admin, self.f.scope, operation_id='empty-release')
        child = PreparationCompensation(self.store)._receipt(self.f.admin, self.f.scope,
            original_operation_id=native['knowledge_preparation_operation_id'])
        self.assertTrue(child['identity_only']); self.assertIs(child['request']['allow_identity_only'], True)
        self.assertEqual(child['anchors'], []); self.assertEqual(child['holds'], [])
        protected = native['compensation_checkpoint']['historical_knowledge']['entities']
        self.assertEqual({m['entity_id'] for m in protected}, set(self.ids.values()))
        self.assertEqual(self.api.get(self.f.admin, self.f.scope, operation_id='empty-release')['record'], result)
        undo = self.undo(self.undo_plan())
        self.assertEqual(undo['aliases_restored'], 1)
        after = self.snapshot()
        for name in ('entity_keys', 'assertions', 'assertion_revisions', 'assertion_interpretations', 'sources',
                'source_revisions', 'review_heads', 'review_revisions', 'acceptances', 'acceptance_history', 'knowledge_feedback', 'jobs'):
            self.assertEqual(before[name], after[name], name)
        self.assertEqual(len(self.api.list(self.f.admin, self.f.scope)['items']), 2)
        self.assertEqual(EntityRedirects(self.store).resolve(self.f.admin, self.f.scope, entity_id=self.ids['a'])['canonical_id'], self.ids['root'])

    def test_omitted_or_null_disposition_is_not_an_explicit_empty_review(self):
        args = self.arguments(explicit=False)
        for value in ('omit', None):
            request = dict(args)
            if value is None: request['knowledge_dispositions'] = None
            plan = self.api.preview(self.f.admin, self.f.scope, **request)
            self.assertIn('SPLIT_KNOWLEDGE_DISPOSITION_REQUIRED', plan['blockers'])
            self.assertFalse(plan['execution_available'])

    def test_empty_inventory_still_requires_independent_review_and_a_real_alias_release(self):
        args = self.arguments(approve=False)
        self.assertFalse(self.api.preview(self.f.admin, self.f.scope, **args)['execution_available'])
        args = self.arguments(releases=(), approve=False)
        self.assertIn('SPLIT_ALIAS_RELEASE_REQUIRED', self.api.preview(self.f.admin, self.f.scope, **args)['blockers'])

    def test_normal_knowledge_preparation_remains_closed_without_its_private_empty_mode(self):
        args = self.arguments(); prep = SplitKnowledgePreparation(self.store)
        ordinary = prep.preview(self.f.admin, self.f.scope, **args)
        self.assertIn('SPLIT_NO_KNOWLEDGE_CHANGES', ordinary['blockers'])
        before = self.snapshot()
        with self.assertRaises(PlatformError):
            prep._prepare_local(self.f.admin, self.f.scope, arguments=args, plan_digest=ordinary['plan_digest'],
                reason='Synthetic ordinary preparation', operation_id='ordinary-prepare', confirm_prepare=True)
        self.assertEqual(before, self.snapshot())

    def test_identity_only_child_cannot_be_used_as_knowledge_compensation_authority(self):
        self.apply(self.arguments()); native = self.api.core._get(self.f.admin, self.f.scope, operation_id='empty-release')
        with self.assertRaises(PlatformError) as error:
            PreparationCompensation(self.store).preview(self.f.admin, self.f.scope,
                original_operation_id=native['knowledge_preparation_operation_id'])
        self.assertEqual(error.exception.code, 'PREPARATION_COMPENSATION_UNSUPPORTED')
        self.assertTrue(self.undo_plan()['execution_available'])

    def test_same_empty_request_and_undo_replay_only_historical_records(self):
        args = self.arguments(); plan = self.api.preview(self.f.admin, self.f.scope, **args)
        first = self.apply(args, plan); undo_plan = self.undo_plan(); undone = self.undo(undo_plan)
        before = self.snapshot(); changes = self.store.db.total_changes
        self.assertEqual(first, self.apply(args, plan)); self.assertEqual(undone, self.undo(undo_plan))
        self.assertEqual(before, self.snapshot()); self.assertEqual(changes, self.store.db.total_changes)

    def test_new_fact_after_empty_preview_invalidates_independent_review_and_never_releases(self):
        args = self.arguments(); plan = self.api.preview(self.f.admin, self.f.scope, **args)
        self.f.add('Synthetic later root knowledge', subject_id=self.ids['root'], predicate='state', object_value=dict(type='string', value='later'))
        before = self.snapshot()
        with self.assertRaises(PlatformError): self.apply(args, plan)
        self.assertEqual(before, self.snapshot())

    def test_new_fact_after_identity_release_blocks_old_undo_but_not_history(self):
        first = self.apply(self.arguments()); plan = self.undo_plan()
        self.f.add('Synthetic later independent b', subject_id=self.ids['b'], predicate='state', object_value=dict(type='string', value='later'))
        self.assertFalse(self.undo_plan()['execution_available'])
        self.assertEqual(self.api.get(self.f.admin, self.f.scope, operation_id='empty-release')['record'], first)
        before = self.snapshot()
        with self.assertRaises(PlatformError): self.undo(plan)
        self.assertEqual(before, self.snapshot())

    def test_unaffected_existing_l2_and_l3_are_retained_without_new_anchors(self):
        claim, _ = self.f.add('Synthetic unchanged canonical fact', subject_id=self.ids['root'], predicate='state', object_value=dict(type='string', value='ready'))
        self.store.accept(self.f.admin, self.f.scope, claim['assertion_id'], assertion_revision=1, expected_assertion_revision=1,
            expected_acceptance_revision=0, reason='Synthetic existing L3', operation_id='old-l3')
        self.drain(); args = self.arguments(); before = self.snapshot()
        plan = self.api.preview(self.f.admin, self.f.scope, **args)
        self.assertEqual(plan['historical_impact']['related_revisions'], 1)
        self.assertEqual(plan['historical_impact']['changed_revisions'], 0)
        self.apply(args, plan); self.undo(self.undo_plan())
        for name in ('assertions', 'assertion_revisions', 'assertion_interpretations', 'acceptances', 'review_revisions'):
            self.assertEqual(before[name], self.snapshot()[name])
        self.assertEqual(self.f.search('Synthetic unchanged', layer='L3')['total'], 1)

    def test_second_alias_failure_rolls_back_identity_only_preparation_and_first_edge(self):
        args = self.arguments(releases=('a', 'b')); plan = self.api.preview(self.f.admin, self.f.scope, **args)
        native = EntityRedirects._append_in_transaction; calls = []
        def fail_second(engine, *a, **kw):
            calls.append(kw['source_id'])
            if len(calls) == 2: raise RuntimeError('Synthetic later alias failure')
            return native(engine, *a, **kw)
        before = self.snapshot()
        with patch.object(EntityRedirects, '_append_in_transaction', fail_second), self.assertRaises(RuntimeError): self.apply(args, plan)
        self.assertEqual(len(calls), 2); self.assertEqual(before, self.snapshot())

    def test_empty_capture_requires_opt_in_and_real_identity_seeds(self):
        before = self.snapshot()
        with self.store.transaction(read_only=True):
            for kw in ({}, {'allow_empty': True, 'entity_ids': []}, {'allow_empty': 1}):
                args = dict(plans=[], entity_ids=[self.ids['root']]); args.update(kw)
                with self.assertRaises(PlatformError): capture(self.store, self.f.admin, self.f.scope, **args)
            proof = capture(self.store, self.f.admin, self.f.scope, plans=[], entity_ids=[self.ids['root']], allow_empty=True)
        self.assertEqual({r['entity_id'] for r in proof['entities']}, set(self.ids.values()))
        self.assertEqual(before, self.snapshot())

    def test_readonly_admin_and_unconfirmed_requests_cannot_release_even_empty_partitions(self):
        args = self.arguments(); before = self.snapshot()
        with request_authority([self.f.scope], {'admin', 'read'}), self.assertRaises(PlatformError): self.apply(args)
        with self.assertRaises(PlatformError): self.apply(args, confirm_release=False)
        self.assertEqual(before, self.snapshot())

    def test_empty_marker_without_its_native_payload_cannot_be_a_valid_history(self):
        self.apply(self.arguments()); native = self.api.core._get(self.f.admin, self.f.scope, operation_id='empty-release')
        child = native['knowledge_preparation_operation_id']
        value = json.loads(self.store.db.execute('SELECT result_json FROM operations WHERE operation_id=?', (child,)).fetchone()[0])
        value.pop('identity_only'); sql = self.store.db.execute("SELECT sql FROM sqlite_master WHERE name='immutable_operations_update'").fetchone()[0]
        self.store.db.execute('DROP TRIGGER immutable_operations_update')
        self.store.db.execute('UPDATE operations SET result_json=? WHERE operation_id=?', (json.dumps(value), child)); self.store.db.execute(sql)
        with self.assertRaises(PlatformError): self.api.get(self.f.admin, self.f.scope, operation_id='empty-release')

    def test_empty_mode_cannot_hide_real_affected_versions_or_prepare_them_without_dispositions(self):
        import test_alias_partition_release as affected
        h=affected.AliasPartitionReleaseTests();self.addCleanup(h.doCleanups);h.setUp()
        args=h.arguments();api=EntitySplitAliasCommands(h.f.store);before=h.snapshot()
        with self.assertRaises(PlatformError):api.preview(h.f.admin,h.f.scope,**dict(args,knowledge_dispositions=[]))
        prep=SplitKnowledgePreparation(h.f.store);plan=prep.preview(h.f.admin,h.f.scope,allow_identity_only=True,**args)
        self.assertNotIn('identity_only',plan)
        with self.assertRaises(PlatformError):
            prep._prepare_local(h.f.admin,h.f.scope,arguments=args,plan_digest=plan['plan_digest'],reason='Synthetic invalid empty mode',
                operation_id='invalid-empty-mode',confirm_prepare=True,allow_identity_only=True)
        self.assertEqual(before,h.snapshot())

    def test_previously_fixed_historical_knowledge_allows_another_identity_only_partition(self):
        import test_alias_partition_compensation as fixed
        h=fixed.AliasPartitionCompensationTests();self.addCleanup(h.doCleanups);h.setUp();h.release();h.undo()
        f=h.f;api=EntitySplitAliasCommands(f.store);ids=h.h.h.ids
        base=dict(source_entity_id=ids['root'],expected_source_revision=1);initial=api.preview(f.admin,f.scope,**base)
        base.update(targets=initial['normalized_targets'],knowledge_dispositions=[],decisions=[dict(entity_id=m['entity_id'],
            expected_entity_revision=m['entity_revision'],expected_redirect_revision=m['redirect_revision'],
            expected_keys_fingerprint=m['key_inventory_fingerprint'],action='release_alias' if m['entity_id']==ids['b'] else 'retain_redirect_edge') for m in initial['members']])
        raw=api.preview(f.admin,f.scope,**base);self.assertEqual(raw['historical_impact']['changed_revisions'],0)
        self.assertGreater(raw['historical_impact']['related_revisions'],0)
        source=f.store.record_source(f.admin,f.scope,system='synthetic.fixed-empty',external_id='review',
            content=encode(raw['identity_review']['review_template']),operation_id='fixed-empty-review')
        EvidenceTrust(f.store).source_attest(f.admin,f.scope,source['source_id'],source_revision=1,expected_attestation_revision=0,
            status='verified',origin_family='synthetic-independent',origin_ref='synthetic://fixed-empty',reason='Synthetic repeated identity review',operation_id='fixed-empty-proof')
        h.h.drain();base.update(decision_source_id=source['source_id'],decision_source_revision=1)
        plan=api.preview(f.admin,f.scope,**base);before=h.h.snapshot()
        result=api.apply(f.admin,f.scope,**base,plan_digest=plan['plan_digest'],reason='Synthetic identity-only repeated partition',operation_id='fixed-empty-release',confirm_release=True)
        self.assertEqual(result['preserved_versions'],0)
        undo=api.compensation_preview(f.admin,f.scope,original_operation_id='fixed-empty-release')
        api.compensate(f.admin,f.scope,original_operation_id='fixed-empty-release',plan_digest=undo['plan_digest'],reason='Synthetic original topology again',operation_id='fixed-empty-undo',confirm_compensation=True)
        after=h.h.snapshot()
        for name in ('assertion_revisions','assertion_interpretations','review_revisions','acceptances','acceptance_history','knowledge_feedback','jobs','entity_keys'):
            self.assertEqual(before[name],after[name],name)


if __name__ == '__main__': unittest.main()
