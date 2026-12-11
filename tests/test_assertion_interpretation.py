"""Historical endpoint anchors survive identity release without rewriting facts."""
from test_schema_fixture import assert_current_schema
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
from seraph_platform import PlatformStore
from seraph_platform import PlatformError
from seraph_platform.core import digest
from seraph_platform.assertion_interpretation import AssertionInterpretation
from seraph_platform.entity_redirects import EntityRedirects
from seraph_platform.knowledge_views import KnowledgeViews
import test_entity_split_history as fixtures


class InterpretationTests(unittest.TestCase):
    def setUp(self):
        self.h = fixtures.SplitHistoryTests(); self.h.setUp(); self.addCleanup(self.h.doCleanups)
        self.f = self.h.f; self.api = AssertionInterpretation(self.f.store)
        self.aid = self.h.claim['assertion_id']

    def capture(self, **overrides):
        args = dict(assertion_id=self.aid, assertion_revision=1,
                    expected_body_fingerprint=digest(self.f.store.get_assertion(self.f.admin,self.f.scope,self.aid,1)['body']),
                    basis_digest='synthetic-partition', operation_id='capture')
        args.update(overrides)
        return self.api._capture_in_transaction(self.f.admin,self.f.scope,**args)

    def read(self, version=1):
        return self.api.read(self.f.admin,self.f.scope,assertion_id=self.aid,assertion_revision=version)

    def test_literal_retained_id_survives_release_and_detail_consumes_it(self):
        original=self.f.store.get_assertion(self.f.admin,self.f.scope,self.aid,1)
        with self.f.store.transaction():self.capture()
        with self.f.store.transaction():
            EntityRedirects(self.f.store)._append_in_transaction(self.f.admin,self.f.scope,
                source_id=self.h.ids['b'],target_id=None,state='released',expected_redirect_revision=1,
                expected_source_revision=1,expected_target_revision=None,reason='Synthetic release',operation_id='release')
        endpoint=self.read()['endpoints']['subject_id']
        self.assertTrue(endpoint['pinned']); self.assertEqual(endpoint['interpreted_entity_id'],self.h.ids['root'])
        self.assertEqual(endpoint['stored_entity_id'],self.h.ids['a'])
        detail=KnowledgeViews(self.f.store).detail(self.f.admin,self.f.scope,assertion_id=self.aid,assertion_revision=1)
        self.assertEqual(detail['identity_interpretation'],self.read())
        self.assertEqual(original,self.f.store.get_assertion(self.f.admin,self.f.scope,self.aid,1))
        self.assertFalse(self.read(2)['endpoints']['subject_id']['pinned'])

    def test_capture_requires_managed_writer(self):
        with self.assertRaises(PlatformError):self.capture()
        with self.f.store.transaction(read_only=True):
            with self.assertRaises(PlatformError):self.capture()

    def test_wrong_body_and_late_failure_leave_no_anchors(self):
        with self.assertRaises(PlatformError):
            with self.f.store.transaction():self.capture(expected_body_fingerprint='stale')
        with self.assertRaises(RuntimeError):
            with self.f.store.transaction():
                self.capture(); raise RuntimeError('synthetic late rollback')
        self.assertFalse(self.read()['endpoints']['subject_id']['pinned'])

    def test_idempotent_capture_and_database_immutability(self):
        with self.f.store.transaction():self.capture(); self.capture()
        self.assertEqual(self.f.store.db.execute('SELECT count(*) FROM assertion_interpretations').fetchone()[0],1)
        for sql in ('UPDATE assertion_interpretations SET retained_entity_id=stored_entity_id',
                    'DELETE FROM assertion_interpretations'):
            with self.assertRaises(sqlite3.IntegrityError):
                with self.f.store.transaction():self.f.store.db.execute(sql)

    def test_read_only_agent_cannot_capture(self):
        with self.assertRaises(PlatformError):
            with self.f.store.transaction():
                self.api._capture_in_transaction(self.f.agent,self.f.scope,assertion_id=self.aid,assertion_revision=1,
                    expected_body_fingerprint=self.read()['body_fingerprint'],basis_digest='synthetic',operation_id='denied')

    def test_projection_respects_pinned_historical_meaning(self):
        with self.f.store.transaction():self.capture()
        impact=self.h.preview()['historical_impact']
        old=next(r for r in impact['revisions'] if r['assertion_id']==self.aid and r['revision']==1)
        self.assertFalse(old['canonical_interpretation_changes'])
        self.assertEqual(old['endpoints'][0]['after_canonical_id'],self.h.ids['root'])

    def test_retained_subject_is_inventoried_after_its_stored_alias_leaves_component(self):
        with self.f.store.transaction():self.capture()
        with self.f.store.transaction():
            EntityRedirects(self.f.store)._append_in_transaction(self.f.admin,self.f.scope,
                source_id=self.h.ids['b'],target_id=None,state='released',expected_redirect_revision=1,
                expected_source_revision=1,expected_target_revision=None,reason='Synthetic release',operation_id='separate-stored-component')
        before=self.f.store.db.total_changes;impact=self.h.preview()['historical_impact']
        old=next(r for r in impact['revisions'] if r['assertion_id']==self.aid and r['revision']==1)
        endpoint=old['endpoints'][0]
        self.assertEqual(endpoint['stored_entity_id'],self.h.ids['a'])
        self.assertEqual(endpoint['before_canonical_id'],self.h.ids['root'])
        self.assertEqual(endpoint['after_canonical_id'],self.h.ids['root']);self.assertTrue(endpoint['interpretation_pinned'])
        self.assertFalse(old['canonical_interpretation_changes']);self.assertEqual(before,self.f.store.db.total_changes)

    def test_retained_object_outside_raw_component_does_not_raise_false_corruption(self):
        aid=self.h.incoming['assertion_id']
        with self.f.store.transaction():
            self.api._capture_in_transaction(self.f.admin,self.f.scope,assertion_id=aid,assertion_revision=1,
                expected_body_fingerprint=digest(self.f.store.get_assertion(self.f.admin,self.f.scope,aid,1)['body']),
                basis_digest='synthetic-object-pin',operation_id='object-pin')
        with self.f.store.transaction():
            EntityRedirects(self.f.store)._append_in_transaction(self.f.admin,self.f.scope,
                source_id=self.h.ids['b'],target_id=None,state='released',expected_redirect_revision=1,
                expected_source_revision=1,expected_target_revision=None,reason='Synthetic release',operation_id='separate-object-component')
        impact=self.h.preview()['historical_impact']
        row=next(r for r in impact['revisions'] if r['assertion_id']==aid and r['revision']==1)
        endpoint=next(r for r in row['endpoints'] if r['field']=='object_entity_id')
        self.assertTrue(endpoint['interpretation_pinned']);self.assertEqual(endpoint['after_canonical_id'],self.h.ids['root'])
        self.assertFalse(row['canonical_interpretation_changes'])

    def test_native_retention_does_not_claim_affected_interpretation_writer_support(self):
        from seraph_platform.entity_merge_scope import scope_reference_contract
        with self.f.store.transaction():self.capture()
        with self.f.store.transaction(read_only=True):
            contract=scope_reference_contract(self.f.store,self.f.scope)
        self.assertNotIn('assertion_interpretations',contract['unreviewed_tables'])
        audit=contract['interpretation_reference_contract']
        self.assertTrue(audit['retention_supported']);self.assertFalse(audit['writer_ready'])
        self.assertFalse(audit['supported'])
        self.assertIn('INTERPRETATION_WRITE_HANDLER_REQUIRED',audit['reason_codes'])

    def historical(self):
        path=self.f.store.path.parent/'historical71-interpretation.db'
        with closing(sqlite3.connect(path)) as db:
            self.f.store.db.backup(db)
            from test_schema_fixture import without_reconciliation_index_schema
            without_reconciliation_index_schema(db)
            db.execute('DROP TABLE assertion_interpretations')
            db.execute("DELETE FROM platform_meta WHERE key='migration_72_digest'")
            db.execute("UPDATE platform_meta SET value='71' WHERE key='schema_version'")
            db.commit()
        return path

    def test_migration_from71_and_reopen_durable_anchor(self):
        path=self.historical()
        with closing(PlatformStore(path)) as store:
            assert_current_schema(self,store)
            api=AssertionInterpretation(store)
            with store.transaction():
                api._capture_in_transaction(self.f.admin,self.f.scope,assertion_id=self.aid,assertion_revision=1,
                    expected_body_fingerprint=self.read()['body_fingerprint'],basis_digest='synthetic',operation_id='capture')
            self.assertEqual(store.db.execute('PRAGMA integrity_check').fetchone()[0],'ok')
            self.assertFalse(store.db.execute('PRAGMA foreign_key_check').fetchall())
        with closing(PlatformStore(path)) as store:
            self.assertTrue(AssertionInterpretation(store).read(self.f.admin,self.f.scope,
                assertion_id=self.aid,assertion_revision=1)['endpoints']['subject_id']['pinned'])

    def test_failed_migration_is_atomic(self):
        path=self.historical();native=Path.read_text
        def broken(p,*args,**kwargs):
            sql=native(p,*args,**kwargs)
            return sql+'\nCREATE TABLE incomplete(' if p.name=='migration_v72.sql' else sql
        with patch.object(Path,'read_text',broken),self.assertRaises(PlatformError):PlatformStore(path)
        with closing(sqlite3.connect(path)) as db:
            self.assertEqual(db.execute("SELECT value FROM platform_meta WHERE key='schema_version'").fetchone()[0],'71')
            self.assertFalse(db.execute("SELECT 1 FROM sqlite_master WHERE name='assertion_interpretations'").fetchall())
