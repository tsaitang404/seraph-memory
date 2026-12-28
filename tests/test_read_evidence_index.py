from test_schema_fixture import SOURCE_REVIEW_HISTORY_OBJECTS,SCOPE_CURRENT_OBJECTS,INSTANCE_OBJECTS
from test_schema_fixture import EVIDENCE_APPROVAL_LOOKUP_OBJECTS
from test_schema_fixture import EVIDENCE_APPEND_SCAN_OBJECTS,EVIDENCE_APPEND_SCAN_TABLES
from test_schema_fixture import COALESCENCE_EXTENSION_LOOKUP_OBJECTS
from test_schema_fixture import COALESCENCE_EXTENSION_OBJECTS,COALESCENCE_EXTENSION_TABLES
from test_schema_fixture import COALESCENCE_ADOPTION_STATE_OBJECTS,COALESCENCE_ADOPTION_STATE_TABLES
from test_schema_fixture import COALESCENCE_ADOPTION_OBJECTS,COALESCENCE_ADOPTION_TABLES
from test_schema_fixture import COALESCENCE_EVIDENCE_OBJECTS,COALESCENCE_EVIDENCE_TABLES
from test_schema_fixture import ASSERTION_IDENTITY_OBJECTS
from test_schema_fixture import PARENT_LINK_OBJECTS
from test_schema_fixture import assert_current_schema,assert_empty_alias_table,ALIAS_OBJECTS,REFRESH_INDEX_OBJECTS
from seraph_platform.scope_mutation_tracking import expected_objects as scope_objects
from test_schema_fixture import INTERPRETATION_TABLES,INTERPRETATION_OBJECTS
from test_schema_fixture import MAPPING_MULTIPLICITY_OBJECTS
from test_schema_fixture import NOTE_SELECTION_TABLES,NOTE_SELECTION_OBJECTS
from test_schema_fixture import EVIDENCE_IDENTITY_TABLES,EVIDENCE_IDENTITY_OBJECTS
from test_schema_fixture import IDENTITY_REVIEW_TABLES,IDENTITY_REVIEW_OBJECTS
"""Native identity index certification, atomic migration and snapshot safety."""
from contextlib import closing
from pathlib import Path
import sqlite3,unittest
from unittest.mock import patch
from seraph_platform import PlatformStore,PlatformError
from seraph_platform.read_evidence_index import ReadEvidenceIndex
from test_schema_fixture import without_read_evidence_schema,READ_EVIDENCE_OBJECTS,READ_MUTATION_OBJECTS,REVIEW_LOOKUP_OBJECTS,REDIRECT_OBJECTS,REDIRECT_TABLES
import test_retrieval as fixtures
import test_evidence_withdrawals as withdrawals


class ReadEvidenceIndexTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.RetrievalTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.claim,self.source=self.f.add('memory evidence')
        self.api=ReadEvidenceIndex(self.f.store)

    def read(self):return self.api.get(self.f.agent,self.f.scope,self.claim['assertion_id'],1)

    def snapshot(self,db):
        return {name:sorted(repr(tuple(row)) for row in db.execute('SELECT * FROM "'+name+'"')) for name, in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}

    def test_starts_unready_and_rebuild_preserves_canonical_rows_and_zero_read_writes(self):
        f=self.f;self.assertIsNone(self.read());before=self.snapshot(f.store.db)
        report=self.api.rebuild();self.assertTrue(report['certified']);self.assertFalse(report['serves_agent_reads']);self.assertFalse(report['certifies_source_eligibility'])
        self.assertEqual(self.read().source_id,self.source['source_id'])
        after=self.snapshot(f.store.db)
        for name in before:
            if not name.startswith('read_evidence_') and name not in ('read_mutation_events','scope_mutation_epochs'):self.assertEqual(before[name],after[name],name)
        changes=f.store.db.total_changes;self.assertTrue(self.api.audit()['certified']);self.read()
        self.assertEqual(changes,f.store.db.total_changes)

    def test_new_revision_and_shared_contribution_invalidate_complete_history(self):
        f=self.f;self.api.rebuild()
        f.store.create_assertion(f.admin,f.scope,body={'text':'memory evidence'},source_id=self.source['source_id'],source_revision=1,operation_id='shared-command')
        self.assertIsNone(self.read());self.assertEqual(self.api.rebuild()['expected_rows'],1);self.assertEqual(self.read().edge_count,1)
        f.store.revise_assertion(f.admin,f.scope,self.claim['assertion_id'],body={'text':'memory newer'},source_id=self.source['source_id'],source_revision=1,expected_revision=1,reason='Synthetic revision',operation_id='evidence-revise')
        self.assertIsNone(self.read());self.assertEqual(self.api.rebuild()['expected_rows'],2)

    def test_last_withdrawal_invalidates_and_rebuilds_zero_identity(self):
        w=withdrawals.WithdrawalTests();w.setUp();self.addCleanup(w.doCleanups)
        _,key,c=w.auto();api=ReadEvidenceIndex(w.f.store);api.rebuild()
        self.assertEqual(api.get(w.f.agent,w.f.scope,key,1).edge_count,1)
        w.apply(c);self.assertIsNone(api.get(w.f.agent,w.f.scope,key,1))
        api.rebuild();row=api.get(w.f.agent,w.f.scope,key,1)
        self.assertEqual(row.edge_count,0);self.assertIsNone(row.source_id)

    def test_source_head_is_live_eligibility_not_identity_certification(self):
        from seraph_platform.retrieval import Retrieval
        f=self.f;self.api.rebuild()
        f.store.record_source(f.admin,f.scope,system='test',external_id='1',content='Synthetic changed source',expected_revision=1,operation_id='source-changed')
        self.assertTrue(self.api.audit()['certified']);self.assertEqual(self.read().source_revision,1)
        self.assertEqual(Retrieval(f.store).search(f.agent,f.scope,query='memory')['total'],0)

    def test_incomplete_or_orphan_rows_and_wrong_values_are_quarantined(self):
        self.api.rebuild();db=self.f.store.db
        db.execute('DELETE FROM read_evidence_payloads');self.assertIsNone(self.read())
        self.assertEqual(self.api.audit()['mismatched_rows'],1)
        db.execute("UPDATE read_evidence_meta SET state='ready'")
        self.assertEqual(self.api.verify_startup()['state'],'quarantined')
        self.api.rebuild()
        db.execute("INSERT INTO read_evidence_payloads VALUES ('scope','orphan',1,0,NULL,NULL)")
        self.assertEqual(self.api.audit()['mismatched_rows'],1)
        self.api.rebuild();db.execute('UPDATE read_evidence_payloads SET edge_count=0,source_id=NULL,source_revision=NULL')
        db.execute("UPDATE read_evidence_meta SET state='ready'")
        self.assertEqual(self.api.verify_startup()['state'],'quarantined')

    def test_missing_tracking_and_altered_native_view_cannot_be_certified(self):
        self.api.rebuild();db=self.f.store.db
        db.execute('DROP TRIGGER read_evidence_track_evidence_contributions_insert')
        self.assertIsNone(self.read())
        with self.assertRaises(PlatformError):self.api.rebuild()
        # Recreate the exact trigger; then independently reject changed view SQL.
        from seraph_platform.read_evidence_index import tracking_triggers
        db.execute(dict(tracking_triggers())['read_evidence_track_evidence_contributions_insert'])
        db.execute('DROP VIEW active_assertion_evidence');db.execute('CREATE VIEW active_assertion_evidence AS SELECT * FROM assertion_evidence')
        self.assertFalse(self.api.audit()['tracking_intact']);self.assertIsNone(self.read())
        with self.assertRaises(PlatformError):self.api.rebuild()

    def test_failed_rebuild_is_atomic_and_reader_cannot_rebuild(self):
        self.api.rebuild();before=self.snapshot(self.f.store.db)
        with patch.object(self.api,'_expected',side_effect=ValueError('Synthetic preparation failure')):
            with self.assertRaises(ValueError):self.api.rebuild()
        self.assertEqual(self.snapshot(self.f.store.db),before)
        reader=self.f.store.open_reader();self.addCleanup(reader.close)
        with self.assertRaises(PlatformError) as error:ReadEvidenceIndex(reader).rebuild()
        self.assertEqual(error.exception.code,'READ_EVIDENCE_READ_ONLY');self.assertEqual(reader.db.total_changes,0)

    def test_authorization_precedes_hint_lookup(self):
        self.api.rebuild();f=self.f;f.store.set_grants(f.admin,f.agent.principal_id,f.scope,[])
        with patch.object(self.api,'ready_in_snapshot',side_effect=AssertionError('must authorize first')):
            with self.assertRaises(PlatformError):self.read()

    def test_sql_constraints_reject_partial_single_identity_and_preserve_opaque_text_ids(self):
        db=self.f.store.db
        for number,source in enumerate(('\x00source','opaque:;源')):
            db.execute('INSERT INTO read_evidence_payloads VALUES (?,?,?,?,?,?)',('scope','opaque'+str(number),1,1,source,1))
        for count,source,version in ((1,None,1),(1,'source',None),(1,b'blob',1),(1,'',1),(1,'source',1.5),(0,'source',1),(2,'source',1)):
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute('INSERT INTO read_evidence_payloads VALUES (?,?,?,?,?,?)',('scope','invalid',1,count,source,version))

    def test_missing_generation_never_reuses_ready_identity(self):
        self.api.rebuild();self.f.store.db.execute('DELETE FROM read_evidence_generation')
        self.assertIsNone(self.read())
        with self.assertRaises(PlatformError):self.api.rebuild()
        self.assertEqual(self.f.store.db.execute('SELECT count(*) FROM assertions').fetchone()[0],1)

    def test_immutable_edge_changes_are_rejected_without_invalidating_valid_metadata(self):
        f=self.f;db=f.store.db;self.api.rebuild();before=self.snapshot(db)
        for statement in ('UPDATE assertion_evidence SET source_revision=2 WHERE assertion_id=?','DELETE FROM assertion_evidence WHERE assertion_id=?'):
            with self.assertRaises(sqlite3.IntegrityError):db.execute(statement,(self.claim['assertion_id'],))
        self.assertEqual(self.snapshot(db),before)
        self.assertTrue(self.api.audit()['certified']);self.assertEqual(self.read().source_revision,1)

    def test_malformed_derived_key_is_quarantined_instead_of_crashing_startup(self):
        self.api.rebuild();db=self.f.store.db
        db.execute('PRAGMA ignore_check_constraints=ON')
        try:db.execute('INSERT INTO read_evidence_payloads VALUES (?,?,?,?,?,?)',(b'bad-scope','orphan',1,0,None,None))
        finally:db.execute('PRAGMA ignore_check_constraints=OFF')
        db.execute("UPDATE read_evidence_meta SET state='ready'")
        with closing(PlatformStore(self.f.store.path)) as reopened:
            self.assertEqual(reopened.read_evidence_startup_status,{'state':'quarantined','code':'READ_EVIDENCE_INPUT'})
            self.assertEqual(reopened.db.execute('SELECT count(*) FROM assertions').fetchone()[0],1)

    def historical61(self):
        path=self.f.store.path.parent/'historical61.db'
        with closing(sqlite3.connect(path)) as db:
            self.f.store.db.backup(db);without_read_evidence_schema(db)
            db.execute("UPDATE platform_meta SET value='61' WHERE key='schema_version'");db.commit()
        return path

    def test_nonempty61_upgrade_preserves_all_old_rows_and_exact_new_objects(self):
        path=self.historical61();inode=path.stat().st_ino
        with closing(sqlite3.connect(path)) as db:
            before=self.snapshot(db);names={r[0] for r in db.execute('SELECT name FROM sqlite_master')}
        with closing(PlatformStore(path)) as upgraded:
            assert_current_schema(self,upgraded);assert_empty_alias_table(self,upgraded);self.assertEqual(path.stat().st_ino,inode)
            after=self.snapshot(upgraded.db)
            for name in before:
                if name!='platform_meta':self.assertEqual(before[name],after[name],name)
            self.assertEqual({r[0] for r in upgraded.db.execute('SELECT name FROM sqlite_master')}-names,READ_EVIDENCE_OBJECTS|READ_MUTATION_OBJECTS|REVIEW_LOOKUP_OBJECTS|REDIRECT_OBJECTS|IDENTITY_REVIEW_OBJECTS|EVIDENCE_IDENTITY_OBJECTS|NOTE_SELECTION_OBJECTS|INTERPRETATION_OBJECTS|MAPPING_MULTIPLICITY_OBJECTS|{'endpoint_review_bindings','verification_resumption_events','verification_resumption_receipts'}|set(scope_objects())|ALIAS_OBJECTS|REFRESH_INDEX_OBJECTS|PARENT_LINK_OBJECTS|ASSERTION_IDENTITY_OBJECTS|COALESCENCE_EVIDENCE_OBJECTS|COALESCENCE_ADOPTION_OBJECTS|COALESCENCE_ADOPTION_STATE_OBJECTS|COALESCENCE_EXTENSION_OBJECTS|COALESCENCE_EXTENSION_LOOKUP_OBJECTS|EVIDENCE_APPEND_SCAN_OBJECTS|EVIDENCE_APPROVAL_LOOKUP_OBJECTS|SOURCE_REVIEW_HISTORY_OBJECTS|SCOPE_CURRENT_OBJECTS|INSTANCE_OBJECTS)
            self.assertEqual(upgraded.db.execute('PRAGMA foreign_key_check').fetchall(),[])
            self.assertEqual(upgraded.read_evidence_startup_status['state'],'unready')

    def test_partial62_migration_rolls_back_and_reopen_verifies_ready_claim(self):
        path=self.historical61()
        with closing(sqlite3.connect(path)) as db:before=self.snapshot(db)
        read=Path.read_text
        def broken(file,*args,**kwargs):
            return 'CREATE TABLE partial_evidence(id);\nCREATE TABLE unfinished(' if file.name=='migration_v62.sql' else read(file,*args,**kwargs)
        with patch.object(Path,'read_text',broken):
            with self.assertRaises(PlatformError):PlatformStore(path)
        with closing(sqlite3.connect(path)) as db:self.assertEqual(self.snapshot(db),before)
        self.api.rebuild()
        with closing(PlatformStore(self.f.store.path)) as reopened:self.assertEqual(reopened.read_evidence_startup_status['state'],'verified')
