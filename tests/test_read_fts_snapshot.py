"""Native read-only FTS fingerprints: complete or unavailable, never eligibility."""
from unittest.mock import patch
import unittest
import test_reader_version as fixtures
from seraph_platform import PlatformError
from seraph_platform.core import request_authority
from seraph_platform.read_fts_snapshot import FtsShadowSnapshot
from seraph_platform.lexical_canonical import CanonicalLexicalIndex


class FtsSnapshotTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.ReaderVersionTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        f=self.f
        self.source=f.store.record_source(f.owner,f.scope,system='synthetic',external_id='source',content='Synthetic source',operation_id='source')['source_id']

    def capture(self,**kwargs):return FtsShadowSnapshot.capture(self.f.reader,self.f.agent,self.f.scope,**kwargs)

    def test_unchanged_fts_can_match_across_other_writes_but_does_not_certify_them(self):
        f=self.f
        with f.reader.transaction(read_only=True):old=self.capture()
        self.assertIsNotNone(old)
        f.store.record_source(f.owner,f.scope,system='synthetic',external_id='source',content='Synthetic source update',expected_revision=1,operation_id='source-two')
        with f.reader.transaction(read_only=True):
            current=self.capture();self.assertTrue(current.matches_prior(old,f.agent))
            self.assertFalse(current.version.matches_prior(old.version))
        self.assertEqual(f.reader.db.total_changes,0)

    def test_real_index_mutation_changes_fingerprint_without_schema_change(self):
        f=self.f
        with f.reader.transaction(read_only=True):old=self.capture()
        f.store.db.execute('INSERT INTO lexical_fts(rowid,text) VALUES (?,?)',(999999,'Synthetic index-only change'))
        with f.reader.transaction(read_only=True):
            current=self.capture();self.assertIsNotNone(current)
            self.assertEqual(current.schema_version,old.schema_version);self.assertFalse(current.matches_prior(old,f.agent))
        self.assertEqual(f.reader.db.total_changes,0)

    def test_native_rebuild_and_configuration_changes_are_observed(self):
        f=self.f
        f.store.create_assertion(f.owner,f.scope,body={'text':'Synthetic searchable claim'},source_id=self.source,source_revision=1,operation_id='claim')
        with f.reader.transaction(read_only=True):old=self.capture()
        CanonicalLexicalIndex(f.store).rebuild()
        with f.reader.transaction(read_only=True):
            rebuilt=self.capture();self.assertFalse(rebuilt.matches_prior(old,f.agent))
        f.store.db.execute("INSERT INTO lexical_fts(lexical_fts,rank) VALUES ('automerge',8)")
        with f.reader.transaction(read_only=True):self.assertFalse(self.capture().matches_prior(rebuilt,f.agent))

    def test_row_byte_and_cell_budgets_return_no_partial_snapshot(self):
        f=self.f
        with f.reader.transaction(read_only=True):
            full=self.capture();self.assertIsNotNone(full)
            count=sum(value for _,value in full.table_rows)
            self.assertIsNone(self.capture(max_rows=1));self.assertIsNone(self.capture(max_bytes=512));self.assertIsNone(self.capture(max_cell_bytes=1))
            self.assertIsNone(self.capture(max_rows=count-1));self.assertIsNotNone(self.capture(max_rows=count))
            self.assertIsNotNone(self.capture(max_bytes=full.bytes_hashed))
            self.assertIsNone(self.capture(max_bytes=full.bytes_hashed-1))

    def test_old_snapshot_is_stable_across_concurrent_index_commit(self):
        f=self.f
        with f.reader.transaction(read_only=True):
            old=self.capture()
            f.store.db.execute('INSERT INTO lexical_fts(rowid,text) VALUES (?,?)',(999999,'Synthetic concurrent index change'))
            self.assertTrue(self.capture().matches_prior(old,f.agent))
        with f.reader.transaction(read_only=True):self.assertFalse(self.capture().matches_prior(old,f.agent))

    def test_authorization_precedes_index_reads_and_comparison_rechecks_ceiling(self):
        f=self.f
        with f.reader.transaction(read_only=True):
            old=self.capture()
            with request_authority([f.scope],[]),self.assertRaises(PlatformError):old.matches_prior(old,f.agent)
        f.store.set_grants(f.owner,f.agent.principal_id,f.scope,[])
        statements=[];f.reader.db.set_trace_callback(statements.append);self.addCleanup(f.reader.db.set_trace_callback,None)
        with f.reader.transaction(read_only=True),self.assertRaises(PlatformError):self.capture()
        self.assertFalse(any('lexical_fts' in sql for sql in statements))

    def test_context_scope_and_principal_binding(self):
        f=self.f
        with self.assertRaises(ValueError):self.capture()
        with f.store.transaction(read_only=True),self.assertRaises(ValueError):FtsShadowSnapshot.capture(f.store,f.agent,f.scope)
        with f.reader.transaction(read_only=True):
            old=self.capture();self.assertFalse(old.matches_prior(old,f.owner))
        self.assertFalse(old.matches_prior(old,f.agent))
        other=f.store.open_reader();self.addCleanup(other.close)
        with other.transaction(read_only=True):self.assertFalse(FtsShadowSnapshot.capture(other,f.agent,f.scope).matches_prior(old,f.agent))

    def test_unknown_index_tables_fail_closed_and_other_schema_changes_invalidate_comparison(self):
        f=self.f
        with f.reader.transaction(read_only=True):old=self.capture()
        f.store.db.execute('CREATE TABLE synthetic_schema_change (value TEXT)')
        with f.reader.transaction(read_only=True):
            current=self.capture();self.assertEqual(current.fingerprint,old.fingerprint);self.assertFalse(current.matches_prior(old,f.agent))
        f.store.db.execute('CREATE TABLE lexical_fts_unexpected (value TEXT)')
        with f.reader.transaction(read_only=True):self.assertIsNone(self.capture())

    def test_identical_global_postings_do_not_allow_cross_scope_comparison(self):
        f=self.f;other_scope=f.store.create_scope(f.owner,'Other synthetic scope')
        f.store.set_grants(f.owner,f.agent.principal_id,other_scope,['read'])
        with f.reader.transaction(read_only=True):
            first=self.capture();other=FtsShadowSnapshot.capture(f.reader,f.agent,other_scope)
            self.assertEqual(first.fingerprint,other.fingerprint);self.assertFalse(other.matches_prior(first,f.agent))

    def test_scalar_framing_distinguishes_storage_types_and_embedded_nuls(self):
        from seraph_platform.read_fts_snapshot import _cell
        values=(None,'',b'',0,0.0,-0.0,'0',b'0','a\x00b',b'a\x00b',-9223372036854775808,9223372036854775807)
        framed=[]
        for value in values:
            tag,data=_cell(value);framed.append(tag+len(data).to_bytes(8,'big')+data)
        self.assertEqual(len(set(framed)),len(values))

    def test_bad_budgets_and_value_failure_do_not_produce_a_stamp(self):
        for args in ({'max_rows':True},{'max_rows':0},{'max_bytes':511},{'max_cell_bytes':0}):
            with self.assertRaises(ValueError):self.capture(**args)
        # Do not damage FTS internals to test a missing schema object.
        f=self.f
        with f.reader.transaction(read_only=True),patch('seraph_platform.read_fts_snapshot._cell',side_effect=ValueError('Synthetic malformed value')):
            self.assertIsNone(self.capture())
