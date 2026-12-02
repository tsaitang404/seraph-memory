"""Native bounded log intervals across snapshots, never cache admission."""
from collections import Counter
from contextlib import closing
import unittest
import test_reader_version as fixtures
from seraph_platform import PlatformStore,PlatformError
from seraph_platform.core import request_authority
from seraph_platform.read_mutation_checkpoint import OrdinaryMutationCheckpoint
from seraph_platform.read_mutation_tracking import RETENTION_EVENTS
from seraph_platform.read_fts_snapshot import FtsShadowSnapshot


class MutationCheckpointTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.ReaderVersionTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        f=self.f
        f.store.record_source(f.owner,f.scope,system='synthetic',external_id='one',content='Synthetic original',operation_id='source')

    def capture(self,**kwargs):return OrdinaryMutationCheckpoint.capture(self.f.reader,self.f.agent,self.f.scope,**kwargs)

    def advance(self,store=None):
        f=self.f
        (store or f.store).record_source(f.owner,f.scope,system='synthetic',external_id='one',content='Synthetic revised',expected_revision=1,operation_id='source-two')

    def test_cross_connection_source_write_is_a_contiguous_ordinary_interval(self):
        f=self.f
        with f.reader.transaction(read_only=True):old=self.capture();self.assertIsNotNone(old)
        with closing(PlatformStore(f.store.path)) as other:self.advance(other)
        with f.reader.transaction(read_only=True):
            current=self.capture();interval=current.since(old,f.agent)
            self.assertIsNotNone(interval);self.assertEqual(interval.first_exclusive,old.high_water)
            self.assertEqual(Counter((table,op) for _,table,op in interval.events),{('sources','UPDATE'):1,('source_revisions','INSERT'):1,('outbox','INSERT'):1,('operations','INSERT'):1})
            self.assertEqual([seq for seq,_,_ in interval.events],list(range(old.high_water+1,current.high_water+1)))
        self.assertEqual(f.reader.db.total_changes,0)

    def test_old_wal_snapshot_does_not_see_concurrent_interval_until_next_transaction(self):
        f=self.f
        with f.reader.transaction(read_only=True):
            old=self.capture();self.advance();self.assertEqual(self.capture().since(old,f.agent).events,())
        with f.reader.transaction(read_only=True):self.assertEqual(len(self.capture().since(old,f.agent).events),4)

    def test_row_and_byte_budgets_never_return_partial_intervals(self):
        f=self.f
        with f.reader.transaction(read_only=True):old=self.capture()
        self.advance()
        with f.reader.transaction(read_only=True):
            current=self.capture();self.assertIsNone(current.since(old,f.agent,max_events=3));self.assertIsNone(current.since(old,f.agent,max_bytes=512))
            full=current.since(old,f.agent,max_events=4)
            self.assertIsNotNone(full);self.assertIsNotNone(current.since(old,f.agent,max_bytes=full.accounted_bytes))
            self.assertIsNone(current.since(old,f.agent,max_bytes=full.accounted_bytes-1));self.assertIsNone(self.capture(max_schema_bytes=512))

    def test_retention_boundary_is_complete_then_expired_checkpoint_falls_back(self):
        f=self.f
        with f.reader.transaction(read_only=True):old=self.capture()
        with f.store.transaction():f.store.db.executemany("INSERT INTO read_mutation_events(table_name,operation) VALUES ('sources','UPDATE')",(() for _ in range(RETENTION_EVENTS)))
        with f.reader.transaction(read_only=True):
            current=self.capture();self.assertEqual(current.first_sequence,old.high_water+1)
            interval=current.since(old,f.agent,max_events=RETENTION_EVENTS,max_bytes=16*1024*1024)
            self.assertIsNotNone(interval);self.assertEqual(len(interval.events),RETENTION_EVENTS)
        f.store.db.execute("INSERT INTO read_mutation_events(table_name,operation) VALUES ('sources','UPDATE')")
        with f.reader.transaction(read_only=True):
            current=self.capture();self.assertGreater(current.first_sequence,old.high_water+1)
            self.assertIsNone(current.since(old,f.agent,max_events=RETENTION_EVENTS,max_bytes=16*1024*1024))

    def test_trigger_gap_and_restoration_cannot_certify_the_missed_interval(self):
        f=self.f
        with f.reader.transaction(read_only=True):old=self.capture()
        name='read_mutation_track_scopes_update'
        sql=f.store.db.execute('SELECT sql FROM sqlite_master WHERE name=?',(name,)).fetchone()[0]
        f.store.db.execute('DROP TRIGGER '+name)
        f.store.db.execute('UPDATE scopes SET name=? WHERE id=?',('Synthetic renamed',f.scope))
        with f.reader.transaction(read_only=True):self.assertIsNone(self.capture())
        f.store.db.execute(sql)
        with f.reader.transaction(read_only=True):
            current=self.capture();self.assertIsNotNone(current);self.assertIsNone(current.since(old,f.agent))

    def test_sequence_gaps_and_unknown_events_are_not_certified(self):
        f=self.f;last=f.store.db.execute('SELECT max(sequence) FROM read_mutation_events').fetchone()[0]
        f.store.db.execute("INSERT INTO read_mutation_events VALUES (?,'sources','UPDATE')",(last+2,))
        with f.reader.transaction(read_only=True):self.assertIsNone(self.capture())

    def test_fts_only_write_has_empty_ordinary_interval_and_requires_separate_fingerprint(self):
        f=self.f
        with f.reader.transaction(read_only=True):old=self.capture();fts=FtsShadowSnapshot.capture(f.reader,f.agent,f.scope)
        f.store.db.execute("INSERT INTO lexical_fts(rowid,text) VALUES (999999,'Synthetic FTS change')")
        with f.reader.transaction(read_only=True):
            current=self.capture();self.assertEqual(current.since(old,f.agent).events,())
            self.assertFalse(FtsShadowSnapshot.capture(f.reader,f.agent,f.scope).matches_prior(fts,f.agent))

    def test_current_native_context_and_authorization_ceiling_are_required(self):
        f=self.f
        with self.assertRaises(ValueError):self.capture()
        with f.store.transaction(read_only=True),self.assertRaises(ValueError):OrdinaryMutationCheckpoint.capture(f.store,f.agent,f.scope)
        with f.reader.transaction(read_only=True):
            old=self.capture();self.assertIsNone(old.since(old,f.owner))
            with request_authority([f.scope],[]),self.assertRaises(PlatformError):old.since(old,f.agent)
        self.assertIsNone(old.since(old,f.agent))
        other=f.store.open_reader();self.addCleanup(other.close)
        with other.transaction(read_only=True):self.assertIsNone(OrdinaryMutationCheckpoint.capture(other,f.agent,f.scope).since(old,f.agent))

    def test_unknown_event_inside_an_interval_forces_fallback(self):
        f=self.f
        with f.reader.transaction(read_only=True):old=self.capture()
        f.store.db.execute("INSERT INTO read_mutation_events(table_name,operation) VALUES ('unknown_fixture','UPDATE')")
        f.store.db.execute("INSERT INTO read_mutation_events(table_name,operation) VALUES ('sources','UPDATE')")
        with f.reader.transaction(read_only=True):
            current=self.capture();self.assertIsNotNone(current);self.assertIsNone(current.since(old,f.agent))

    def test_scope_tail_and_budget_bindings_are_not_relaxed(self):
        from dataclasses import replace
        f=self.f
        with f.reader.transaction(read_only=True):old=self.capture()
        self.advance()
        with f.reader.transaction(read_only=True):
            current=self.capture()
            self.assertIsNone(current.since(replace(old,scope_id='other'),f.agent))
            self.assertIsNone(current.since(replace(old,tail=(old.high_water,'sources','DELETE')),f.agent))
            self.assertIsNone(current.since(replace(old,high_water='invalid'),f.agent))
            for budget in ({'max_events':True},{'max_events':-1},{'max_bytes':511}):
                with self.assertRaises(ValueError):current.since(old,f.agent,**budget)
        with self.assertRaises(ValueError):self.capture(max_schema_bytes=511)

    def test_revocation_is_checked_before_reading_mutation_metadata(self):
        f=self.f;f.store.set_grants(f.owner,f.agent.principal_id,f.scope,[])
        statements=[];f.reader.db.set_trace_callback(statements.append);self.addCleanup(f.reader.db.set_trace_callback,None)
        with f.reader.transaction(read_only=True),self.assertRaises(PlatformError):self.capture()
        self.assertFalse(any('read_mutation_events' in sql for sql in statements))
