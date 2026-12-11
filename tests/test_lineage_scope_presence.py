"""Optional-table absence never survives its managed read snapshot."""
import unittest
from unittest.mock import patch
from test_vector_index import VectorTests
from seraph_platform import PlatformStore
from seraph_platform.archives import SourceArchives
from seraph_platform.trust import EvidenceTrust


class LineageScopePresenceTests(unittest.TestCase):
    def setUp(self):
        self.f=VectorTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.trust=EvidenceTrust(self.f.store)

    def lineage(self,source=None):
        return self.trust.lineage(self.f.scope,source or self.f.source['source_id'],1)

    def attest(self,store=None,**extra):
        f=self.f
        return EvidenceTrust(store or f.store).source_attest(
            f.admin,f.scope,f.source['source_id'],source_revision=1,
            expected_attestation_revision=0,status='retracted',origin_family='fixture',
            origin_ref='synthetic',reason='Synthetic source correction',operation_id='attest',**extra)

    def test_absence_reuse_reduces_reads_without_changing_lineage(self):
        f=self.f
        with f.store.transaction(read_only=True):
            with patch.object(EvidenceTrust,'_scope_has_rows',return_value=True):
                before=[];f.store.db.set_trace_callback(before.append)
                try:expected=self.lineage()
                finally:f.store.db.set_trace_callback(None)
            self.assertEqual(self.lineage(),expected)
            after=[];f.store.db.set_trace_callback(after.append)
            changes=f.store.db.total_changes
            try:self.assertEqual(self.lineage(),expected)
            finally:f.store.db.set_trace_callback(None)
            self.assertLess(len(after),len(before))
            self.assertEqual(f.store.db.total_changes,changes)

    def test_archive_parents_and_retracted_sources_match_original_checks(self):
        f=self.f
        archived=SourceArchives(f.store).ensure(f.admin,f.scope,f.source['source_id'],1)
        self.attest(parents=[{'source_id':f.store.db.execute(
            'SELECT source_id FROM assertion_revisions WHERE assertion_id=?',(f.cat['assertion_id'],)).fetchone()[0],
                              'source_revision':1}])
        with f.store.transaction(read_only=True):
            for source in (f.source['source_id'],archived):
                with patch.object(EvidenceTrust,'_scope_has_rows',return_value=True):
                    expected=self.lineage(source)
                self.assertEqual(self.lineage(source),expected)
                self.assertTrue(expected['invalid_ancestor'])
                self.assertGreaterEqual(len(expected['visited']),2)

    def test_new_transaction_sees_new_attestation_with_same_trust_object(self):
        f=self.f
        with f.store.transaction(read_only=True):
            self.assertFalse(self.lineage()['invalid_ancestor'])
            self.assertFalse(self.trust._scope_has_rows('source_attestations',f.scope))
        self.attest()
        with f.store.transaction(read_only=True):
            self.assertTrue(self.lineage()['invalid_ancestor'])

    def test_external_commit_keeps_old_snapshot_then_refreshes(self):
        f=self.f;other=PlatformStore(f.store.path);self.addCleanup(other.close)
        with f.store.transaction(read_only=True):
            self.assertFalse(self.lineage()['invalid_ancestor'])
            self.attest(other)
            self.assertFalse(self.lineage()['invalid_ancestor'])
        with f.store.transaction(read_only=True):
            self.assertTrue(self.lineage()['invalid_ancestor'])

    def test_nested_rollback_invalidates_absence_snapshot(self):
        f=self.f
        with f.store.transaction(read_only=True):
            self.lineage();old=self.trust._presence_snapshot
            with self.assertRaises(ValueError):
                with f.store.transaction(read_only=True):raise ValueError('Synthetic rollback')
            # Until native authorization refreshes the snapshot, use exact reads.
            self.assertTrue(self.trust._scope_has_rows('source_attestations',f.scope))
            self.assertIsNone(self.trust._presence_snapshot)
            f.store._authorize(f.agent,f.scope,'read')
            self.assertFalse(self.trust._scope_has_rows('source_attestations',f.scope))
            self.assertIsNot(self.trust._presence_snapshot,old)

    def test_writer_and_unmanaged_reads_do_not_use_absence_cache(self):
        f=self.f
        with f.store.transaction(read_only=True):self.lineage()
        self.assertTrue(self.trust._scope_has_rows('source_attestations',f.scope))
        self.assertEqual(self.trust._presence,{})
        with f.store.transaction():
            self.assertTrue(self.trust._scope_has_rows('source_attestations',f.scope))
            self.assertEqual(self.trust._presence,{})

    def test_scope_is_part_of_bounded_presence_key(self):
        f=self.f;other=f.store.create_scope(f.admin,'Other synthetic scope');self.attest()
        with f.store.transaction(read_only=True):
            self.assertFalse(self.trust._scope_has_rows('source_attestations',other))
            self.assertTrue(self.trust._scope_has_rows('source_attestations',f.scope))
            for number in range(100):
                self.assertFalse(self.trust._scope_has_rows('source_attestations','missing-'+str(number)))
            self.assertEqual(len(self.trust._presence),64)
            with self.assertRaises(ValueError):self.trust._scope_has_rows('arbitrary_table',f.scope)


def load_tests(loader,tests,pattern):
    return loader.loadTestsFromTestCase(LineageScopePresenceTests)
