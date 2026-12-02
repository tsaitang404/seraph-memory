"""Conservative source-revision composition; no query-cache admission."""
from dataclasses import replace
import unittest
import test_reader_version as fixtures
from seraph_platform import PlatformError
from seraph_platform.core import request_authority
from seraph_platform.read_source_revision_changes import SourceRevisionObservation


class SourceRevisionChangeTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.ReaderVersionTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.source=self.record('one',0,'initial')['source_id']

    def record(self,key,revision,content):
        f=self.f
        return f.store.record_source(f.owner,f.scope,system='synthetic',external_id=key,content=content,
                                    expected_revision=revision,operation_id=key+'-'+str(revision))

    def capture(self,**kwargs):
        f=self.f
        return SourceRevisionObservation.capture(f.reader,f.agent,f.scope,**kwargs)

    def before(self):
        with self.f.reader.transaction(read_only=True):return self.capture()

    def test_native_multi_source_and_multiple_revision_steps(self):
        self.record('two',0,'second');old=self.before()
        self.record('one',1,'changed');self.record('one',2,'changed again');self.record('two',1,'second changed')
        f=self.f
        with f.reader.transaction(read_only=True):
            current=self.capture();result=current.changes_since(old,f.agent)
            self.assertIsNotNone(result);self.assertEqual(result.revision_steps,3)
            self.assertIn((self.source,1,3),result.revised)
            self.assertNotIn('changed',repr(current));self.assertNotIn('changed',repr(result))
        self.assertEqual(f.reader.db.total_changes,0)

    def test_empty_and_old_wal_snapshot(self):
        f=self.f
        with f.reader.transaction(read_only=True):
            old=self.capture();self.record('one',1,'changed')
            self.assertEqual(self.capture().changes_since(old,f.agent).revision_steps,0)
        with f.reader.transaction(read_only=True):self.assertEqual(self.capture().changes_since(old,f.agent).revision_steps,1)

    def test_mixed_ordinary_change_rejected(self):
        old=self.before();self.record('one',1,'changed');f=self.f
        f.store.db.execute('UPDATE scopes SET name=? WHERE id=?',('Renamed',f.scope))
        with f.reader.transaction(read_only=True):self.assertIsNone(self.capture().changes_since(old,f.agent))

    def test_fts_only_change_rejected(self):
        old=self.before();f=self.f
        f.store.db.execute("INSERT INTO lexical_fts(rowid,text) VALUES (999999,'Synthetic FTS change')")
        with f.reader.transaction(read_only=True):self.assertIsNone(self.capture().changes_since(old,f.agent))

    def test_added_source_and_identity_change_rejected(self):
        old=self.before();self.record('two',0,'new');f=self.f
        with f.reader.transaction(read_only=True):self.assertIsNone(self.capture().changes_since(old,f.agent))
        old=self.before();f.store.db.execute('UPDATE sources SET external_id=? WHERE id=?',('renamed',self.source))
        with f.reader.transaction(read_only=True):self.assertIsNone(self.capture().changes_since(old,f.agent))

    def test_future_history_prefix_rejected(self):
        f=self.f
        f.store.db.execute('INSERT INTO source_revisions SELECT source_id,scope_id,3,NULL,content,content_hash,observed_at,recorded_at,? FROM source_revisions WHERE source_id=? AND revision=1',('future',self.source))
        with f.reader.transaction(read_only=True):self.assertIsNone(self.capture())

    def test_missing_history_prefix_rejected(self):
        f=self.f
        with f.store.transaction():
            f.store.db.execute('INSERT INTO source_revisions SELECT source_id,scope_id,3,NULL,content,content_hash,observed_at,recorded_at,? FROM source_revisions WHERE source_id=? AND revision=1',('gap',self.source))
            f.store.db.execute('UPDATE sources SET current_revision=3 WHERE id=?',(self.source,))
        with f.reader.transaction(read_only=True):self.assertIsNone(self.capture())

    def test_budgets_are_complete_or_fallback(self):
        old=self.before();self.record('one',1,'x'*1000);self.record('one',2,'y'*1000);f=self.f
        with f.reader.transaction(read_only=True):
            current=self.capture();self.assertIsNone(current.changes_since(old,f.agent,max_revisions=1))
            self.assertIsNone(current.changes_since(old,f.agent,max_payload_bytes=512))
            self.assertIsNone(self.capture(max_history_rows=2))
            self.assertEqual(current.changes_since(old,f.agent).revision_steps,2)
            for args in ({'max_revisions':True},{'max_payload_bytes':511}):
                with self.assertRaises(ValueError):current.changes_since(old,f.agent,**args)

    def test_context_authority_and_observation_binding(self):
        f=self.f;old=self.before();self.record('one',1,'changed')
        with f.reader.transaction(read_only=True):
            current=self.capture();self.assertIsNone(current.changes_since(old,f.owner))
            self.assertIsNone(current.changes_since(replace(old,outbox_high=current.outbox_high),f.agent))
            with request_authority([f.scope],[]),self.assertRaises(PlatformError):current.changes_since(old,f.agent)
        self.assertIsNone(current.changes_since(old,f.agent))

    def test_revocation_checked_before_metadata(self):
        f=self.f;f.store.set_grants(f.owner,f.agent.principal_id,f.scope,[])
        statements=[];f.reader.db.set_trace_callback(statements.append);self.addCleanup(f.reader.db.set_trace_callback,None)
        with f.reader.transaction(read_only=True),self.assertRaises(PlatformError):self.capture()
        self.assertFalse(any('source_revisions' in sql for sql in statements))

    def test_mismatched_native_shaped_receipt_is_rejected(self):
        from unittest.mock import patch
        old=self.before();f=self.f
        with patch('seraph_platform.core.digest',return_value='0'*64):self.record('one',1,'changed')
        with f.reader.transaction(read_only=True):self.assertIsNone(self.capture().changes_since(old,f.agent))

    def test_optional_native_metadata_and_replay(self):
        f=self.f;old=self.before()
        args=dict(system='synthetic',external_id='one',content='changed',expected_revision=1,
                  operation_id='metadata',external_revision='v2',observed_at='2026-12-03T10:00:00+08:00')
        f.store.record_source(f.owner,f.scope,**args);f.store.record_source(f.owner,f.scope,**args)
        with f.reader.transaction(read_only=True):self.assertEqual(self.capture().changes_since(old,f.agent).revision_steps,1)

    def test_corrupt_inserted_content_cannot_match_its_receipt(self):
        old=self.before();f=self.f;connection=f.store.db
        class CorruptInsert:
            def __getattr__(self,name):return getattr(connection,name)
            def execute(self,sql,parameters=()):
                if sql.startswith('INSERT INTO source_revisions VALUES'):
                    parameters=list(parameters);parameters[4]='Synthetic damaged content'
                return connection.execute(sql,parameters)
        f.store.db=CorruptInsert()
        try:self.record('one',1,'changed')
        finally:f.store.db=connection
        with f.reader.transaction(read_only=True):self.assertIsNone(self.capture().changes_since(old,f.agent))
