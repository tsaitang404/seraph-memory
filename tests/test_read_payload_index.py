from test_schema_fixture import POST_84_TABLES
from test_schema_fixture import assert_current_schema,assert_empty_alias_table,ALIAS_TABLES
from test_schema_fixture import INTERPRETATION_TABLES,INTERPRETATION_OBJECTS
from test_schema_fixture import NOTE_SELECTION_TABLES,NOTE_SELECTION_OBJECTS
from test_schema_fixture import EVIDENCE_IDENTITY_TABLES,EVIDENCE_IDENTITY_OBJECTS
from test_schema_fixture import IDENTITY_REVIEW_TABLES,IDENTITY_REVIEW_OBJECTS
"""Native derived read metadata: complete audit, fail-closed state, no recall."""
from test_schema_fixture import REDIRECT_TABLES
from contextlib import closing
from pathlib import Path
import sqlite3,unittest
from unittest.mock import patch
from seraph_platform import PlatformStore,PlatformError
from seraph_platform.read_payload_index import ReadPayloadIndex
import test_retrieval as fixtures
from test_schema_fixture import without_read_payload_schema


class ReadPayloadIndexTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.RetrievalTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.claim,self.source=self.f.add('memory ordinary')
        self.hidden,_=self.f.add('memory hidden',qualifiers={'password':'synthetic-only'})
        self.api=ReadPayloadIndex(self.f.store)

    def test_migration_starts_unready_and_reads_never_rebuild(self):
        before=self.f.store.db.total_changes
        self.assertIsNone(self.api.get(self.f.agent,self.f.scope,self.claim['assertion_id'],1))
        report=self.api.audit();self.assertFalse(report['certified']);self.assertEqual(report['expected_rows'],2)
        self.assertEqual(report['indexed_rows'],0);self.assertEqual(self.f.store.db.total_changes,before)
        self.assertEqual(self.f.store.read_payload_startup_status['state'],'unready')

    def test_explicit_rebuild_and_protected_rows_preserve_canonical_data(self):
        records=[tuple(row) for row in self.f.store.db.execute('SELECT * FROM assertion_revisions ORDER BY assertion_id')]
        report=self.api.rebuild();self.assertTrue(report['certified']);self.assertEqual(report['protected_rows'],1)
        self.assertFalse(report['serves_agent_reads'])
        ordinary=self.api.get(self.f.agent,self.f.scope,self.claim['assertion_id'],1)
        self.assertEqual(ordinary.decode_body()['text'],'memory ordinary')
        hidden=self.api.get(self.f.agent,self.f.scope,self.hidden['assertion_id'],1)
        self.assertTrue(hidden.credential_content);self.assertIsNone(hidden.canonical_json)
        row=self.f.store.db.execute('SELECT * FROM read_body_payloads WHERE assertion_id=?',(self.hidden['assertion_id'],)).fetchone()
        self.assertNotIn('synthetic-only',str(tuple(row)))
        self.assertEqual([tuple(row) for row in self.f.store.db.execute('SELECT * FROM assertion_revisions ORDER BY assertion_id')],records)
        before=self.f.store.db.total_changes;self.assertTrue(self.api.audit()['certified'])
        self.api.get(self.f.agent,self.f.scope,self.claim['assertion_id'],1);self.assertEqual(self.f.store.db.total_changes,before)

    def test_canonical_revision_or_entity_change_invalidates_before_metadata_lookup(self):
        self.api.rebuild()
        self.f.store.revise_assertion(self.f.admin,self.f.scope,self.claim['assertion_id'],body={'text':'memory revised'},source_id=self.source['source_id'],source_revision=1,expected_revision=1,reason='Synthetic revision',operation_id='payload-revise')
        self.assertIsNone(self.api.get(self.f.agent,self.f.scope,self.claim['assertion_id'],1))
        self.assertFalse(self.api.audit()['checkpoint_current'])
        rebuilt=self.api.rebuild();self.assertEqual(rebuilt['expected_rows'],3)
        self.assertEqual(self.api.get(self.f.agent,self.f.scope,self.claim['assertion_id'],1).text,'memory ordinary')
        self.assertEqual(self.api.get(self.f.agent,self.f.scope,self.claim['assertion_id'],2).text,'memory revised')
        self.f.store.create_entity(self.f.admin,self.f.scope,namespace='payload',external_key='host',type_key='host',name='Host',operation_id='payload-entity')
        self.assertIsNone(self.api.get(self.f.agent,self.f.scope,self.claim['assertion_id'],2))

    def test_tampered_or_partial_rows_are_not_certified_or_served(self):
        self.api.rebuild()
        with self.f.store.transaction():self.f.store.db.execute('DELETE FROM read_body_payloads WHERE assertion_id=?',(self.claim['assertion_id'],))
        self.assertIsNone(self.api.get(self.f.agent,self.f.scope,self.hidden['assertion_id'],1))
        report=self.api.audit();self.assertFalse(report['coverage_matches']);self.assertEqual(report['mismatched_rows'],1)
        self.f.store.db.execute("UPDATE read_payload_meta SET state='ready'")
        self.assertEqual(self.api.verify_startup()['state'],'quarantined')
        self.assertIsNone(self.api.get(self.f.agent,self.f.scope,self.hidden['assertion_id'],1))

    def test_missing_native_tracking_prevents_certification(self):
        self.api.rebuild()
        self.f.store.db.execute('DROP TRIGGER lexical_canonical_assertion_revisions_insert')
        self.assertIsNone(self.api.get(self.f.agent,self.f.scope,self.claim['assertion_id'],1))
        self.assertFalse(self.api.audit()['tracking_intact'])
        with self.assertRaises(PlatformError) as error:self.api.rebuild()
        self.assertEqual(error.exception.code,'READ_PAYLOAD_TRACKING')
        self.assertEqual(self.api.verify_startup()['state'],'quarantined')

    def test_read_only_reader_cannot_rebuild(self):
        with closing(self.f.store.open_reader()) as reader:
            with self.assertRaises(PlatformError) as error:ReadPayloadIndex(reader).rebuild()
            self.assertEqual(error.exception.code,'READ_PAYLOAD_READ_ONLY')
            self.assertEqual(reader.db.total_changes,0)

    def test_preparation_certificate_is_not_source_eligibility(self):
        self.api.rebuild()
        self.f.store.record_source(self.f.admin,self.f.scope,system='test',external_id='1',content='Changed source evidence',expected_revision=1,operation_id='payload-source-change')
        # The assertion body is unchanged, so its prepared bytes remain valid;
        # serving knowledge must still perform the live source-revision gate.
        self.assertTrue(self.api.audit()['certified'])
        self.assertIsNotNone(self.api.get(self.f.agent,self.f.scope,self.claim['assertion_id'],1))
        self.assertEqual(self.f.search('ordinary')['total'],0)

    def test_changed_preparation_rules_are_recognized_without_canonical_edits(self):
        from dataclasses import replace
        from seraph_platform.lexical_payload import prepare_body
        self.api.rebuild()
        def changed(raw):
            payload=prepare_body(raw)
            return replace(payload,body_lexical_text='changed rule') if not payload.credential_content else payload
        with patch('seraph_platform.read_payload_index.prepare_body',side_effect=changed):
            self.assertEqual(self.api.verify_startup()['state'],'quarantined')
        self.assertIsNone(self.api.get(self.f.agent,self.f.scope,self.claim['assertion_id'],1))

    def test_rebuild_failure_rolls_back_previous_derived_data(self):
        self.api.rebuild();before=self.snapshot(self.f.store.db)
        with patch('seraph_platform.read_payload_index.prepare_body',side_effect=ValueError('synthetic failure')):
            with self.assertRaises(PlatformError):self.api.rebuild()
        self.assertEqual(self.snapshot(self.f.store.db),before)

    def test_scope_grants_are_checked_before_reading_prepared_body(self):
        self.api.rebuild();self.f.store.set_grants(self.f.admin,self.f.agent.principal_id,self.f.scope,[])
        with self.assertRaises(PlatformError):self.api.get(self.f.agent,self.f.scope,self.claim['assertion_id'],1)
        self.assertIsNone(self.api.get(self.f.admin,self.f.scope,'unknown',1))

    def snapshot(self, db):
        names=[row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
        return {name:sorted(repr(tuple(row)) for row in db.execute('SELECT * FROM "'+name+'"')) for name in names}

    def historical60(self):
        path=self.f.store.path.parent/'historical60.db'
        with closing(sqlite3.connect(path)) as db:
            self.f.store.db.backup(db);without_read_payload_schema(db)
            db.execute("UPDATE platform_meta SET value='60' WHERE key='schema_version'");db.commit()
        return path

    def test_nonempty60_upgrade_preserves_tables_ids_and_inode(self):
        path=self.historical60();inode=path.stat().st_ino
        with closing(sqlite3.connect(path)) as db:before=self.snapshot(db)
        with closing(PlatformStore(path)) as upgraded:
            assert_current_schema(self,upgraded);assert_empty_alias_table(self,upgraded);self.assertEqual(path.stat().st_ino,inode)
            after=self.snapshot(upgraded.db)
            self.assertEqual({name:after[name] for name in before if name!='platform_meta'},{name:rows for name,rows in before.items() if name!='platform_meta'})
            self.assertEqual(set(after)-set(before),{'read_payload_meta','read_body_payloads','read_evidence_meta','read_evidence_generation','read_evidence_payloads','read_mutation_events'}|REDIRECT_TABLES|IDENTITY_REVIEW_TABLES|EVIDENCE_IDENTITY_TABLES|NOTE_SELECTION_TABLES|INTERPRETATION_TABLES|{'scope_mutation_epochs'}|ALIAS_TABLES|POST_84_TABLES)
            self.assertEqual(upgraded.db.execute('PRAGMA foreign_key_check').fetchall(),[])
            self.assertEqual(upgraded.read_payload_startup_status['state'],'unready')

    def test_partial61_migration_rolls_back_all_changes(self):
        path=self.historical60()
        with closing(sqlite3.connect(path)) as db:before=self.snapshot(db)
        read=Path.read_text
        def broken(file,*args,**kwargs):
            if file.name=='migration_v61.sql':return 'CREATE TABLE partial_payload(id TEXT);\nCREATE TABLE unfinished('
            return read(file,*args,**kwargs)
        with patch.object(Path,'read_text',broken):
            with self.assertRaises(PlatformError):PlatformStore(path)
        with closing(sqlite3.connect(path)) as db:
            self.assertEqual(self.snapshot(db),before)
            self.assertFalse(db.execute("SELECT 1 FROM sqlite_master WHERE name='partial_payload'").fetchone())

    def test_reopen_certifies_ready_rows_and_quarantines_wrong_content(self):
        self.api.rebuild();path=self.f.store.path
        with closing(PlatformStore(path)) as reopened:self.assertEqual(reopened.read_payload_startup_status['state'],'verified')
        self.f.store.db.execute("UPDATE read_body_payloads SET text='different' WHERE credential_content=0")
        self.f.store.db.execute("UPDATE read_payload_meta SET state='ready'")
        with closing(PlatformStore(path)) as reopened:
            self.assertEqual(reopened.read_payload_startup_status['state'],'quarantined')
            self.assertEqual(reopened.db.execute('SELECT count(*) FROM assertions').fetchone()[0],2)
