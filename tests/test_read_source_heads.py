"""Real scoped source-head observations; no incremental reuse authorization."""
from dataclasses import replace,FrozenInstanceError
from unittest.mock import patch
import unittest
import test_reader_version as fixtures
from seraph_platform import Session,PlatformError
from seraph_platform.core import request_authority
from seraph_platform.read_source_heads import SourceHeads


class SourceHeadsTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.ReaderVersionTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.source=self.add('one')

    def add(self,name):
        f=self.f
        return f.store.record_source(f.owner,f.scope,system='synthetic',external_id=name,content='Synthetic observation '+name,operation_id='source-'+name)

    def capture(self,**kwargs):return SourceHeads.capture(self.f.reader,self.f.agent,self.f.scope,**kwargs)

    def test_complete_addition_revision_and_identity_changes_are_distinct(self):
        f=self.f
        with f.reader.transaction(read_only=True):old=self.capture()
        f.store.record_source(f.owner,f.scope,system='synthetic',external_id='one',content='Synthetic revision two',expected_revision=1,operation_id='source-one-two')
        added=self.add('two')
        with f.reader.transaction(read_only=True):
            current=self.capture();changes=current.changes_from(old,f.agent)
            self.assertEqual(changes.added,(added['source_id'],));self.assertEqual(changes.removed,())
            self.assertEqual(changes.revised,((self.source['source_id'],1,2),));self.assertEqual(changes.identity_changed,())
        # A synthetic raw metadata update is deliberately not inferred from outbox.
        before=f.store.db.execute('SELECT count(*) FROM outbox').fetchone()[0]
        f.store.db.execute('UPDATE sources SET external_id=? WHERE id=?',('changed-identity',self.source['source_id']))
        self.assertEqual(f.store.db.execute('SELECT count(*) FROM outbox').fetchone()[0],before)
        with f.reader.transaction(read_only=True):
            next_heads=self.capture();changes=next_heads.changes_from(current,f.agent)
            self.assertEqual(changes.identity_changed,(self.source['source_id'],));self.assertEqual(changes.revised,())
        self.assertEqual(f.reader.db.total_changes,0)

    def test_removed_identifiers_are_reported_by_pure_snapshot_comparison(self):
        f=self.f
        with f.reader.transaction(read_only=True):
            old=self.capture();empty=replace(old,rows=())
            self.assertEqual(empty.changes_from(old,f.agent).removed,(self.source['source_id'],))
        # No native immutable source history was deleted to manufacture this case.
        self.assertEqual(f.store.db.execute('SELECT count(*) FROM sources').fetchone()[0],1)

    def test_source_count_and_byte_budget_fail_closed_without_truncation(self):
        self.add('two');f=self.f
        with f.reader.transaction(read_only=True):
            self.assertIsNone(self.capture(max_sources=1));self.assertIsNone(self.capture(max_bytes=512))
            self.assertEqual(len(self.capture(max_sources=2).rows),2)
        self.assertEqual(f.reader.db.total_changes,0)

    def test_current_snapshot_required_and_writer_or_other_reader_cannot_be_compared(self):
        f=self.f
        with self.assertRaises(ValueError):self.capture()
        with f.store.transaction(read_only=True),self.assertRaises(ValueError):SourceHeads.capture(f.store,f.agent,f.scope)
        with f.reader.transaction(read_only=True):old=self.capture()
        with self.assertRaises(ValueError):old.changes_from(old,f.agent)
        other=f.store.open_reader();self.addCleanup(other.close)
        with other.transaction(read_only=True):
            current=SourceHeads.capture(other,f.agent,f.scope)
            with self.assertRaises(ValueError):current.changes_from(old,f.agent)

    def test_reader_snapshot_stays_consistent_across_concurrent_commit(self):
        f=self.f
        with f.reader.transaction(read_only=True):
            old=self.capture()
            f.store.record_source(f.owner,f.scope,system='synthetic',external_id='one',content='Concurrent synthetic update',expected_revision=1,operation_id='source-concurrent')
            same=self.capture();self.assertEqual(same.changes_from(old,f.agent).revised,())
        with f.reader.transaction(read_only=True):self.assertEqual(self.capture().changes_from(old,f.agent).revised,((self.source['source_id'],1,2),))

    def test_capture_authorizes_before_source_reads_and_comparison_rechecks_ceiling(self):
        f=self.f
        with f.reader.transaction(read_only=True):
            old=self.capture()
            with request_authority([f.scope],[]),self.assertRaises(PlatformError):old.changes_from(old,f.agent)
        f.store.set_grants(f.owner,f.agent.principal_id,f.scope,[])
        statements=[];f.reader.db.set_trace_callback(statements.append);self.addCleanup(f.reader.db.set_trace_callback,None)
        with f.reader.transaction(read_only=True),self.assertRaises(PlatformError):self.capture()
        self.assertFalse(any('FROM sources' in sql for sql in statements))

    def test_scope_principal_and_immutable_snapshot_ownership_are_bound(self):
        f=self.f
        with f.reader.transaction(read_only=True):
            old=self.capture()
            for prior,session in ((replace(old,scope_id='other'),f.agent),(replace(old,principal_id=f.owner.principal_id),f.agent),(old,f.owner)):
                with self.assertRaises(ValueError):old.changes_from(prior,session)
            with self.assertRaises(FrozenInstanceError):old.rows=()
            self.assertNotIn('synthetic',repr(old));self.assertNotIn('one',repr(old))

    def test_other_native_writes_are_not_certified_by_an_empty_head_diff(self):
        f=self.f
        with f.reader.transaction(read_only=True):old=self.capture()
        f.store.create_entity(f.owner,f.scope,namespace='synthetic',external_key='host',type_key='host',name='Synthetic host',operation_id='unrelated-entity')
        with f.reader.transaction(read_only=True):
            current=self.capture();changes=current.changes_from(old,f.agent)
            self.assertFalse(current.version.matches_prior(old.version))
            self.assertEqual((changes.added,changes.removed,changes.revised,changes.identity_changed),((),(),(),()))

    def test_invalid_budgets_are_rejected_before_capture(self):
        for values in ({'max_sources':True},{'max_sources':0},{'max_bytes':True},{'max_bytes':511}):
            with self.assertRaises(ValueError):self.capture(**values)
