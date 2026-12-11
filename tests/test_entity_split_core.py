"""Internal split transaction preserves ancestry and rejects unsupported scopes."""
import unittest
from unittest.mock import patch
from seraph_platform import PlatformError
from seraph_platform.core import encode, request_authority
from seraph_platform.entity_split_core import CoreEntitySplit
from seraph_platform.entity_split_preview import EntitySplitPreview
from seraph_platform.trust import EvidenceTrust
from seraph_platform.promotion import Promotion
from seraph_platform.evidence_inheritance import EvidenceInheritance
import test_entity_merge_core as fixtures


class SplitCoreTests(unittest.TestCase):
    def setUp(self):
        self.h = h = fixtures.CoreMergeTests()
        h.setUp()
        self.addCleanup(h.doCleanups)
        self.f, self.store = h.f, h.f.store
        self.api = CoreEntitySplit(self.store)
        self.routes = [dict(assertion_id=h.claim['assertion_id'], expected_revision=1,
                            field='subject_id', target_entity_id=h.ids[1])]
        self.targets = [dict(entity_id=h.ids[1], expected_revision=1)]
        self.reviews = []
        template = self.preview()['target_support_reviews']['review_templates'][0]
        source = self.store.record_source(self.f.admin, self.f.scope, system='manual.split', external_id='decision',
                    content=encode(template), operation_id='split-decision')
        EvidenceTrust(self.store).source_attest(self.f.admin, self.f.scope, source['source_id'], source_revision=1,
            expected_attestation_revision=0, status='verified', origin_family='manual-review', origin_ref='synthetic://split',
            reason='Synthetic independently verified target semantics', operation_id='split-decision-attested')
        self.reviews = [dict(assertion_id=h.claim['assertion_id'], decision_source_id=source['source_id'], decision_source_revision=1)]
        self.drain()
        self.plan = self.preview()

    def drain(self):
        for _ in range(50):
            if Promotion(self.store).run_one(self.f.admin, self.f.scope)['state'] == 'idle':
                return
        self.fail('Synthetic promotion did not drain')

    def preview(self):
        return EntitySplitPreview(self.store).preview(self.f.admin, self.f.scope, source_entity_id=self.h.ids[0],
            expected_source_revision=1, targets=self.targets, routes=self.routes, support_reviews=self.reviews)

    def apply(self, **kw):
        args = dict(source_entity_id=self.h.ids[0], expected_source_revision=1, targets=self.targets,
                    routes=self.routes, support_reviews=self.reviews, plan_digest=self.plan['plan_digest'],
                    reason='Synthetic reviewed partition', operation_id='split', confirm_split=True)
        args.update(kw)
        return self.api._apply_local(self.f.admin, self.f.scope, **args)

    def snapshot(self):
        tables = ('assertions', 'assertion_revisions', 'assertion_keys', 'assertion_evidence', 'evidence_contributions',
                  'evidence_identity_derivations', 'evidence_identity_roots', 'evidence_identity_seals',
                  'entity_redirect_heads', 'entity_redirect_revisions', 'entities', 'entity_keys',
                  'acceptances', 'operations', 'outbox')
        return {table: [tuple(r) for r in self.store.db.execute('SELECT * FROM '+table)] for table in tables}

    def test_atomic_candidate_revision_retains_two_original_roots_and_old_l3(self):
        old = self.store.get_assertion(self.f.admin, self.f.scope, self.h.claim['assertion_id'])
        roots = {r[0] for r in self.store.db.execute('SELECT id FROM evidence_contributions WHERE assertion_id=?', (old['assertion_id'],))}
        keys = [tuple(r) for r in self.store.db.execute('SELECT * FROM entity_keys')]
        result = self.apply()
        now = self.store.get_assertion(self.f.admin, self.f.scope, old['assertion_id'])
        self.assertEqual(now['revision'], 2)
        self.assertEqual(now['body']['subject_id'], self.h.ids[1])
        self.assertEqual(old['evidence'], now['evidence'])
        self.assertEqual(self.store.db.execute('SELECT accepted_revision FROM acceptances WHERE assertion_id=?', (old['assertion_id'],)).fetchone()[0], 1)
        inherited_roots = set()
        for row in self.store.db.execute('SELECT id FROM evidence_contributions WHERE assertion_id=? AND assertion_revision=2', (old['assertion_id'],)):
            inherited = EvidenceInheritance(self.store).inspect(self.f.admin, self.f.scope, contribution_id=row[0])
            self.assertTrue(set(inherited['roots']) <= roots)
            inherited_roots.update(inherited['roots'])
            self.assertTrue(inherited['derived'])
        self.assertEqual(inherited_roots, roots)
        from seraph_platform.review import KnowledgeReview
        review = KnowledgeReview(self.store).get(self.f.admin, self.f.scope, old['assertion_id'], assertion_revision=2)
        self.assertIsNone(review['confidence'])
        self.assertEqual(review['status'], 'unassessed')
        self.assertEqual(keys, [tuple(r) for r in self.store.db.execute('SELECT * FROM entity_keys')])
        self.assertFalse(result['independent_support_created'])
        self.assertFalse(result['accepted_revisions_transferred'])
        self.assertFalse(result['full_split_complete'])
        self.assertFalse(self.store.db.execute('PRAGMA foreign_key_check').fetchall())

    def test_exact_retry_reuses_outer_receipt_without_new_revisions(self):
        result = self.apply()
        before = self.snapshot()
        self.assertEqual(result, self.apply())
        self.assertEqual(before, self.snapshot())
        with self.assertRaises(PlatformError) as error:
            self.apply(reason='Different input')
        self.assertEqual(error.exception.code, 'OPERATION_REUSED')

    def test_late_event_failure_rolls_back_all_native_revisions_and_receipts(self):
        before = self.snapshot()
        native = self.store._event
        def event(*args, **kw):
            if args[1] == 'entity_split':
                raise RuntimeError('Synthetic late split failure')
            return native(*args, **kw)
        with patch.object(self.store, '_event', side_effect=event), self.assertRaises(RuntimeError):
            self.apply()
        self.assertEqual(before, self.snapshot())
        self.assertEqual(self.apply()['migrated_assertions'][0]['after_revision'], 2)

    def test_outer_receipt_failure_rolls_back_completed_child_inheritance(self):
        import sqlite3
        self.store.db.execute("CREATE TRIGGER synthetic_split_receipt BEFORE INSERT ON operations WHEN NEW.operation_id='split' BEGIN SELECT RAISE(ABORT,'synthetic'); END")
        before = self.snapshot()
        with self.assertRaises(sqlite3.IntegrityError):
            self.apply()
        self.assertEqual(before, self.snapshot())

    def test_retry_on_independent_connection_uses_durable_receipt(self):
        from contextlib import closing
        from seraph_platform import PlatformStore
        result = self.apply()
        before = self.snapshot()
        with closing(PlatformStore(self.store.path, clock=self.store.clock)) as other:
            replay = CoreEntitySplit(other)._apply_local(self.f.admin, self.f.scope,
                source_entity_id=self.h.ids[0], expected_source_revision=1, targets=self.targets,
                routes=self.routes, support_reviews=self.reviews, plan_digest=self.plan['plan_digest'],
                reason='Synthetic reviewed partition', operation_id='split', confirm_split=True)
        self.assertEqual(result, replay)
        self.assertEqual(before, self.snapshot())

    def test_stale_plan_and_missing_review_do_not_write(self):
        before = self.snapshot()
        for args in (dict(plan_digest='0'*64), dict(support_reviews=[]), dict(confirm_split=False)):
            with self.assertRaises(PlatformError):
                self.apply(**args)
            self.assertEqual(before, self.snapshot())

    def test_unknown_reference_table_blocks_even_with_current_preview(self):
        self.store.db.execute('CREATE TABLE split_unknown(id TEXT PRIMARY KEY, scope_id TEXT, entity_id TEXT REFERENCES entities(id))')
        self.store.db.execute('INSERT INTO split_unknown VALUES (?,?,?)', ('x', self.f.scope, self.h.ids[0]))
        self.plan = self.preview()
        before = self.snapshot()
        with self.assertRaises(PlatformError) as error:
            self.apply()
        self.assertEqual(error.exception.code, 'SPLIT_SCOPE_UNSUPPORTED')
        self.assertEqual(before, self.snapshot())

    def test_delegated_read_cannot_execute_and_internal_method_not_registered(self):
        from seraph_platform.service import ToolService
        self.assertNotEqual(ToolService(self.store, []).tools['entity_split_apply'][0], self.api._apply_local)
        with request_authority([self.f.scope], ['read', 'admin']), self.assertRaises(PlatformError) as error:
            self.apply()
        self.assertEqual(error.exception.code, 'INSUFFICIENT_SCOPE')


if __name__ == '__main__':
    unittest.main()
