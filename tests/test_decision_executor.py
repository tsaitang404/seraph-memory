"""Synthetic transaction, compensation and authorization tests; no online access."""
import copy
import hashlib
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from seraph_platform import PlatformStore, Session, PlatformError
from seraph_platform.importer import OfflineImporter
from seraph_platform.migration_decisions import template, fingerprint
from seraph_platform.decision_executor import DecisionExecutor

ROOT = Path(__file__).resolve().parents[1]


class ExecutorTests(unittest.TestCase):
    def setUp(self):
        scratch = ROOT / 'artifacts/decision-tests'
        scratch.mkdir(parents=True, exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=scratch)
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / 'target.db'
        self.store = PlatformStore(self.path)
        self.addCleanup(self.store.close)
        self.session = Session(self.store.bootstrap('Fixture', 'Owner')['principal_id'])
        self.scope = self.store.create_scope(self.session, 'Import')
        self.note = {'noteId': 'unbound', 'title': 'Service', 'type': 'text', 'content': 'Evidence', 'attributes': []}
        data = {'entities': [{'entity_id': 1, 'name': 'Service', 'entity_type': 'service'}],
                'facts': [], 'relations': [], 'fact_entities': [], 'note_map': [], 'notes': [self.note]}
        result = OfflineImporter(self.store).import_data(self.session, self.scope, instance_id='fixture', data=data)
        self.batch = result['batch_id']
        ledger = self.store.db.execute("SELECT * FROM import_items WHERE kind='note'").fetchone()
        self.report = {'audit': {'instance': 'fixture'}, 'invalid_references': [],
                       'identity_candidates': [{'review_id': 'note:unbound', 'note_id': 'unbound',
                         'source': {'ledger_ordinal': ledger['ordinal'], 'note_record_sha256': fingerprint(self.note)}}]}
        self.doc = template(self.report)
        self.doc['decisions'][0].update(action='bind_entity', target={'legacy_entity_id': '1'},
            reviewer='Owner', reason='Stable identity checked', evidence_refs=['inventory:resource-id'])
        self.executor = DecisionExecutor(self.store)

    def apply(self, **kwargs):
        return self.executor.apply(self.session, self.batch, self.report, self.doc,
             expected_heads=kwargs.get('expected_heads', {'note:unbound': None}), operation_id=kwargs.get('operation_id', 'apply'))

    def code(self, code, callback):
        with self.assertRaises(PlatformError) as exc: callback()
        self.assertEqual(exc.exception.code, code)

    def test_apply_replay_compensate_and_reopen(self):
        before = self.store.db.execute('SELECT COUNT(*) FROM trilium_bindings').fetchone()[0]
        result = self.apply()
        self.assertEqual(result, self.apply())
        bound = self.executor.note_bindings(self.session, self.batch, 'unbound')
        self.assertEqual(bound['action'], 'bind_entity')
        self.assertEqual(len(bound['entity_ids']), 1)
        head = result['events']['note:unbound']
        undo = lambda: self.executor.compensate(self.session, self.batch, 'note:unbound', expected_head=head, reason='Wrong interpretation', operation_id='undo')
        self.assertEqual(undo(), undo())
        self.assertEqual(self.executor.note_bindings(self.session, self.batch, 'unbound')['entity_ids'], [])
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM trilium_bindings').fetchone()[0], before)
        other = PlatformStore(self.path)
        try:
            self.assertEqual(DecisionExecutor(other).note_bindings(self.session, self.batch, 'unbound')['action'], 'imported')
            self.assertEqual(other.db.execute('SELECT COUNT(*) FROM migration_decision_events').fetchone()[0], 2)
            self.assertEqual(other.db.execute('PRAGMA foreign_key_check').fetchall(), [])
        finally: other.close()

    def test_stale_apply_and_compensation_do_not_overwrite_later_decision(self):
        first = self.apply()['events']['note:unbound']
        self.doc['decisions'][0].update(action='historical', target=None)
        second = self.apply(expected_heads={'note:unbound': first}, operation_id='new')['events']['note:unbound']
        self.code('DECISION_CONFLICT', lambda: self.executor.compensate(self.session, self.batch, 'note:unbound', expected_head=first, reason='Stale', operation_id='undo'))
        self.assertEqual(self.executor.note_bindings(self.session, self.batch, 'unbound')['event_id'], second)
        self.executor.compensate(self.session, self.batch, 'note:unbound', expected_head=second, reason='Restore prior', operation_id='undo-new')
        self.assertEqual(self.executor.note_bindings(self.session, self.batch, 'unbound')['action'], 'bind_entity')

    def test_partial_batch_failure_rolls_back_events_operations_and_outbox(self):
        # First item succeeds inside transaction, second lacks matching source ledger.
        self.report['identity_candidates'].append({'review_id': 'note:zz-missing', 'note_id': 'zz-missing',
                 'source': {'ledger_ordinal': 999, 'note_record_sha256': 'invalid'}})
        original = copy.deepcopy(self.doc['decisions'][0])
        self.doc = template(self.report)
        self.doc['decisions'][0] = original
        self.doc['decisions'][1].update(action='historical', reviewer='Owner', reason='Checked', evidence_refs=['inventory:checked'])
        before = self.store.db.execute('SELECT COUNT(*) FROM outbox').fetchone()[0]
        self.code('DECISION_EVIDENCE', lambda: self.apply(expected_heads={'note:unbound': None, 'note:zz-missing': None}))
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM migration_decision_events').fetchone()[0], 0)
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM outbox').fetchone()[0], before)
        self.assertFalse(self.store.db.execute("SELECT 1 FROM operations WHERE operation_id='apply'").fetchone())

    def test_authorization_rechecked_before_replay(self):
        self.apply()
        self.store.db.execute('UPDATE principals SET admin=0 WHERE id=?', (self.session.principal_id,))
        self.code('FORBIDDEN', self.apply)
        self.code('NOT_FOUND', lambda: self.executor.note_bindings(self.session, self.batch, 'unbound'))

    def test_withdrawn_scope_cannot_apply_or_read_overlay(self):
        OfflineImporter(self.store).rollback(self.session, self.batch)
        self.code('SCOPE_ROLLED_BACK', self.apply)
        self.code('SCOPE_ROLLED_BACK', lambda: self.executor.note_bindings(self.session, self.batch, 'unbound'))

    def test_event_history_is_immutable(self):
        self.apply()
        for sql in ('DELETE FROM migration_decision_events', "UPDATE migration_decision_events SET action='historical'"):
            with self.assertRaises(sqlite3.IntegrityError):
                with self.store.transaction(): self.store.db.execute(sql)

    def test_creation_proposal_never_creates_entity_implicitly(self):
        self.doc['decisions'][0].update(action='independent_entity', target=None)
        before = self.store.db.execute('SELECT COUNT(*) FROM entities').fetchone()[0]
        self.code('ENTITY_CREATION_REQUIRED', self.apply)
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM entities').fetchone()[0], before)

    def test_existing_v2_database_is_upgraded_with_original_rows(self):
        path = Path(self.temp.name) / 'v2.db'
        db = sqlite3.connect(path)
        base = (ROOT/'seraph_platform/schema.sql').read_text()
        v2 = (ROOT/'seraph_platform/migration_v2.sql').read_text()
        db.executescript(base)
        db.executescript(v2)
        db.execute("UPDATE platform_meta SET value='2' WHERE key='schema_version'")
        db.executemany('INSERT INTO platform_meta VALUES (?,?)', [('schema_digest', hashlib.sha256(base.encode()).hexdigest()), ('migration_2_digest', hashlib.sha256(v2.encode()).hexdigest())])
        db.execute("INSERT INTO workspaces VALUES ('old','Preserved')")
        db.commit(); db.close()
        upgraded = PlatformStore(path)
        try:
            self.assertEqual(upgraded.db.execute("SELECT name FROM workspaces WHERE id='old'").fetchone()[0], 'Preserved')
            self.assertEqual(upgraded.db.execute("SELECT value FROM platform_meta WHERE key='schema_version'").fetchone()[0], PlatformStore.SCHEMA_VERSION)
        finally: upgraded.close()

    def test_source_revision_drift_blocks_old_review(self):
        row = self.store.db.execute("SELECT s.* FROM sources s JOIN trilium_notes n ON n.source_id=s.id WHERE n.note_id='unbound'").fetchone()
        self.store.record_source(self.session, self.scope, system=row['system'], external_id=row['external_id'], content='Changed evidence', expected_revision=1, operation_id='edit-source')
        self.code('DECISION_SOURCE_CHANGED', self.apply)
        self.assertFalse(self.store.db.execute('SELECT 1 FROM migration_decision_events').fetchone())

    def test_reused_operation_does_not_accept_changed_decision(self):
        self.apply()
        self.doc['decisions'][0]['reason'] = 'Different decision'
        self.code('OPERATION_REUSED', self.apply)

    def test_note_identity_must_match_source_row(self):
        self.report['identity_candidates'][0]['review_id'] = 'note:other'
        self.doc = template(self.report)
        self.doc['decisions'][0].update(action='historical', reviewer='Owner', reason='Checked', evidence_refs=['source:checked'])
        self.code('DECISION_EVIDENCE', lambda: self.apply(expected_heads={'note:other': None}))

    def test_competing_connections_only_one_head_wins(self):
        from concurrent.futures import ThreadPoolExecutor
        import threading
        barrier = threading.Barrier(2)
        def run(index):
            store = PlatformStore(self.path)
            try:
                barrier.wait()
                try:
                    DecisionExecutor(store).apply(self.session, self.batch, self.report, self.doc,
                        expected_heads={'note:unbound': None}, operation_id='race-' + str(index))
                    return 'applied'
                except PlatformError as exc: return exc.code
            finally: store.close()
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(run, range(2)))
        self.assertCountEqual(results, ['applied', 'DECISION_CONFLICT'])
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM migration_decision_events').fetchone()[0], 1)

    def test_retrieval_uses_source_disposition_and_compensation(self):
        from seraph_platform.retrieval import Retrieval
        source = self.store.db.execute("SELECT source_id FROM trilium_notes WHERE batch_id=? AND note_id='unbound'", (self.batch,)).fetchone()[0]
        self.store.create_assertion(self.session, self.scope, body={'text':'Evidence memory'}, source_id=source, source_revision=1, operation_id='candidate')
        retrieval = Retrieval(self.store)
        self.assertEqual(retrieval.search(self.session,self.scope,query='memory')['total'],1)
        self.doc['decisions'][0].update(action='historical', target=None)
        head = self.apply()['events']['note:unbound']
        self.assertEqual(retrieval.search(self.session,self.scope,query='memory')['total'],0)
        self.executor.compensate(self.session,self.batch,'note:unbound',expected_head=head,reason='Verified current',operation_id='undo-history')
        self.assertEqual(retrieval.search(self.session,self.scope,query='memory')['total'],1)
