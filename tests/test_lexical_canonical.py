"""Canonical index maintenance in isolated Core databases, never activation."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from seraph_platform import PlatformStore, Session, PlatformError
from seraph_platform.lexical_canonical import CanonicalLexicalIndex
from seraph_platform.retrieval import Retrieval


class CanonicalLexicalIndexTests(unittest.TestCase):
    def setUp(self):
        scratch=Path(__file__).resolve().parents[1]/'artifacts/retrieval-capacity'
        scratch.mkdir(parents=True,exist_ok=True)
        temporary=tempfile.TemporaryDirectory(dir=scratch);self.addCleanup(temporary.cleanup)
        self.store=PlatformStore(Path(temporary.name)/'core.db',clock=lambda:1800000000)
        self.addCleanup(self.store.close)
        self.owner=Session(self.store.bootstrap('Synthetic index','Owner')['principal_id'])
        self.scope=self.store.create_scope(self.owner,'Synthetic')
        self.api=CanonicalLexicalIndex(self.store);self.counter=0

    def add(self, text, **fields):
        self.counter+=1
        source=self.store.record_source(self.owner,self.scope,system='synthetic',external_id=str(self.counter),
            content=text,operation_id='source-'+str(self.counter))
        fact=self.store.create_assertion(self.owner,self.scope,body={'text':text,**fields},
            source_id=source['source_id'],source_revision=1,operation_id='assertion-'+str(self.counter))
        return fact,source

    def candidates(self, query):
        with self.store.transaction(read_only=True):return self.api.candidates(self.scope,query)

    def test_unready_index_falls_back_without_initialization_or_writes(self):
        self.add('original phrase');before=self.store.db.total_changes
        self.assertIsNone(self.candidates('original'))
        self.assertEqual(self.store.db.total_changes,before)
        self.assertEqual(self.store.db.execute('SELECT normalization FROM lexical_index_meta').fetchone()[0],'')

    def test_invalid_memory_budget_is_rejected_without_maintenance_writes(self):
        before=self.store.db.total_changes
        for invalid in (0,True,-1,1.5,1000001):
            with self.assertRaises(PlatformError):CanonicalLexicalIndex(self.store,candidate_budget=invalid)
        self.assertEqual(self.store.db.total_changes,before)

    def test_failed_initialization_leaves_no_partial_derived_schema(self):
        fact,_=self.add('original phrase')
        before=[tuple(r) for r in self.store.db.execute("SELECT name,sql FROM sqlite_master WHERE name LIKE 'lexical_%' ORDER BY name")]
        with patch('seraph_platform.lexical_canonical.tracking_triggers',side_effect=RuntimeError('synthetic failure')):
            with self.assertRaises(RuntimeError):self.api.initialize()
        self.assertEqual([tuple(r) for r in self.store.db.execute("SELECT name,sql FROM sqlite_master WHERE name LIKE 'lexical_%' ORDER BY name")],before)
        self.assertEqual(self.store.get_assertion(self.owner,self.scope,fact['assertion_id'])['body']['text'],'original phrase')

    def test_persistent_tracking_and_checkpoint_are_visible_to_another_store(self):
        fact,_=self.add('original phrase');self.api.initialize();self.api.rebuild()
        other=PlatformStore(self.store.path,clock=lambda:1800000000)
        try:
            adapter=CanonicalLexicalIndex(other)
            with other.transaction(read_only=True):
                self.assertEqual(adapter.candidates(self.scope,'original'),{(fact['assertion_id'],1)})
                self.assertTrue(adapter.audit()['checkpoint_current'])
            source=other.record_source(self.owner,self.scope,system='synthetic',external_id='other',
                content='another phrase',operation_id='other-source')
            other.create_assertion(self.owner,self.scope,body={'text':'another phrase'},
                source_id=source['source_id'],source_revision=1,operation_id='other-assertion')
            self.assertIsNone(self.candidates('original'))
        finally:other.close()

    def test_existing_canonical_content_is_fully_rebuilt_without_changing_business_rows(self):
        fact,_=self.add('original phrase')
        def snapshot():
            tables=[r[0] for r in self.store.db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' AND name NOT LIKE 'lexical_%' AND name NOT IN ('read_mutation_events','scope_mutation_epochs')")]
            return {name:sorted(repr(tuple(row)) for row in self.store.db.execute('SELECT * FROM "'+name+'"')) for name in tables}
        before=snapshot();journal_before=self.store.db.execute('SELECT max(sequence) FROM read_mutation_events').fetchone()[0];self.api.initialize()
        self.assertIsNone(self.candidates('original'))
        report=self.api.rebuild()
        self.assertEqual(report['expected_documents'],1)
        self.assertTrue(report['coverage_matches']);self.assertTrue(report['fts_postings_checked'])
        self.assertEqual(before,snapshot())
        events=self.store.db.execute('SELECT table_name FROM read_mutation_events WHERE sequence>?',(journal_before,)).fetchall()
        self.assertTrue(events);self.assertTrue(all(row[0].startswith('lexical_') for row in events))
        self.assertEqual(self.candidates('original'),{(fact['assertion_id'],1)})
        changes=self.store.db.total_changes
        self.assertTrue(self.api.audit()['checkpoint_current'])
        self.assertEqual(self.store.db.total_changes,changes)

    def test_new_knowledge_invalidates_until_full_rebuild(self):
        self.api.initialize();self.api.rebuild()
        fact,_=self.add('newly added phrase')
        self.assertIsNone(self.candidates('newly'))
        report=self.api.audit();self.assertFalse(report['checkpoint_current']);self.assertFalse(report['coverage_matches'])
        self.api.rebuild()
        self.assertEqual(self.candidates('newly'),{(fact['assertion_id'],1)})

    def test_direct_import_sql_invalidates_and_both_assertion_revisions_are_retained(self):
        fact,_=self.add('original phrase');self.api.initialize();self.api.rebuild()
        with self.store.transaction():
            row=list(self.store.db.execute('SELECT * FROM assertion_revisions WHERE assertion_id=?',(fact['assertion_id'],)).fetchone())
            body=json.loads(row[3]);body['text']='replacement phrase';row[2]=2;row[3]=json.dumps(body);row[7]='synthetic-import'
            self.store.db.execute('INSERT INTO assertion_revisions VALUES (?,?,?,?,?,?,?,?,?)',row)
            self.store.db.execute('UPDATE assertions SET current_revision=2 WHERE id=?',(fact['assertion_id'],))
        self.assertIsNone(self.candidates('replacement'))
        report=self.api.refresh();self.assertEqual(report['added_assertion_revisions'],1)
        self.assertEqual(self.candidates('original'),{(fact['assertion_id'],1)})
        self.assertEqual(self.candidates('replacement'),{(fact['assertion_id'],2)})

    def test_entity_rename_invalidates_then_updates_name_candidates(self):
        host=self.store.create_entity(self.owner,self.scope,namespace='synthetic',external_key='host',
            type_key='host',name='previous hostname',operation_id='host')['entity_id']
        fact,_=self.add('host property',subject_id=host,predicate='online',object_value={'type':'boolean','value':True})
        self.api.initialize();self.api.rebuild()
        self.store.revise_entity(self.owner,self.scope,host,name='current hostname',description='',expected_revision=1,
            reason='Synthetic rename',operation_id='host-rename')
        self.assertIsNone(self.candidates('current'))
        self.api.rebuild()
        self.assertEqual(self.candidates('current'),{(fact['assertion_id'],1)})
        self.assertEqual(self.candidates('previous'),set())

    def test_canonical_rollback_restores_generation_and_ready_index(self):
        fact,_=self.add('original phrase');self.api.initialize();self.api.rebuild()
        before=self.api.audit()['canonical_generation']
        with self.assertRaisesRegex(RuntimeError,'rollback'):
            with self.store.transaction():
                self.add('rolled back phrase')
                self.assertIsNone(self.api.candidates(self.scope,'original'))
                raise RuntimeError('rollback')
        self.assertEqual(self.api.audit()['canonical_generation'],before)
        self.assertEqual(self.candidates('original'),{(fact['assertion_id'],1)})

    def test_failed_rebuild_rolls_back_index_but_preserves_confirmed_canonical_writes(self):
        self.add('original phrase');self.api.initialize();self.api.rebuild()
        new,_=self.add('newly confirmed phrase')
        with patch.object(self.api.index,'put_assertion',return_value=None):
            with self.assertRaises(PlatformError) as caught:self.api.rebuild()
        self.assertEqual(caught.exception.code,'LEXICAL_INDEX_COVERAGE')
        self.assertEqual(self.store.get_assertion(self.owner,self.scope,new['assertion_id'])['body']['text'],'newly confirmed phrase')
        self.assertIsNone(self.candidates('newly'))
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM lexical_documents').fetchone()[0],1)
        self.api.rebuild();self.assertEqual(self.candidates('newly'),{(new['assertion_id'],1)})

    def test_missing_tracking_trigger_forces_scan_and_refuses_rebuild(self):
        self.add('original phrase');self.api.initialize();self.api.rebuild()
        with self.store.transaction():self.store.db.execute('DROP TRIGGER lexical_canonical_assertion_revisions_insert')
        self.assertIsNone(self.candidates('original'))
        self.assertFalse(self.api.audit()['tracking_intact'])
        with self.assertRaises(PlatformError) as caught:self.api.rebuild()
        self.assertEqual(caught.exception.code,'LEXICAL_INDEX_TRACKING')

    def test_source_change_does_not_claim_candidate_truth_or_replace_retrieval_gates(self):
        fact,_=self.add('original phrase');self.api.initialize();self.api.rebuild()
        self.store.record_source(self.owner,self.scope,system='synthetic',external_id='1',content='changed evidence',
            expected_revision=1,operation_id='changed-source')
        self.assertTrue(self.api.audit()['checkpoint_current'])
        self.assertEqual(self.candidates('original'),{(fact['assertion_id'],1)})
        self.assertEqual(Retrieval(self.store).search(self.owner,self.scope,query='original')['total'],0)

    def test_explicit_audit_detects_missing_documents_then_rebuild_repairs_derived_data(self):
        fact,_=self.add('original phrase');self.api.initialize();self.api.rebuild()
        with self.store.transaction():self.store.db.execute('DELETE FROM lexical_documents')
        self.assertFalse(self.api.audit()['coverage_matches'])
        self.api.rebuild();self.assertEqual(self.candidates('original'),{(fact['assertion_id'],1)})

    def test_refresh_indexes_only_new_revisions_and_is_idempotent(self):
        old,_=self.add('original phrase');self.api.initialize();self.api.rebuild()
        before=tuple(self.store.db.execute('SELECT * FROM lexical_documents').fetchone())
        new,_=self.add('newly confirmed phrase')
        with patch.object(self.api.index,'rebuild',side_effect=AssertionError('must not full rebuild')):
            with patch.object(self.api.index,'put_assertion',wraps=self.api.index.put_assertion) as put:
                report=self.api.refresh();self.assertEqual(put.call_count,1)
        self.assertEqual(report['added_assertion_revisions'],1)
        self.assertEqual(report['updated_entity_heads'],0)
        self.assertTrue(report['coverage_matches']);self.assertTrue(report['fts_postings_checked'])
        self.assertEqual(tuple(self.store.db.execute('SELECT * FROM lexical_documents WHERE object_id=?',(old['assertion_id'],)).fetchone()),before)
        self.assertEqual(self.candidates('newly'),{(new['assertion_id'],1)})
        repeated=self.api.refresh()
        self.assertEqual(repeated['added_assertion_revisions'],0)
        self.assertEqual(repeated['updated_entity_heads'],0)
        self.assertEqual(repeated['removed_documents'],0)

    def test_refresh_updates_entity_head_and_preserves_old_assertion_revision(self):
        host=self.store.create_entity(self.owner,self.scope,namespace='synthetic',external_key='host',
            type_key='host',name='previous hostname',operation_id='host')['entity_id']
        fact,_=self.add('host property',subject_id=host,predicate='online',object_value={'type':'boolean','value':True})
        self.api.initialize();self.api.rebuild()
        self.store.revise_entity(self.owner,self.scope,host,name='current hostname',description='',expected_revision=1,
            reason='Synthetic rename',operation_id='rename')
        report=self.api.refresh()
        self.assertEqual(report['added_assertion_revisions'],0);self.assertEqual(report['updated_entity_heads'],1)
        self.assertEqual(self.candidates('current'),{(fact['assertion_id'],1)})
        self.assertEqual(self.candidates('previous'),set())

    def test_failed_refresh_rolls_back_derived_writes_not_new_canonical_data(self):
        self.add('original phrase');self.api.initialize();self.api.rebuild()
        new,_=self.add('newly confirmed phrase')
        with patch.object(self.api.index,'put_assertion',return_value=None):
            with self.assertRaises(PlatformError) as caught:self.api.refresh()
        self.assertEqual(caught.exception.code,'LEXICAL_INDEX_COVERAGE')
        self.assertEqual(self.store.get_assertion(self.owner,self.scope,new['assertion_id'])['body']['text'],'newly confirmed phrase')
        self.assertIsNone(self.candidates('newly'))
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM lexical_documents').fetchone()[0],1)
        self.api.refresh();self.assertEqual(self.candidates('newly'),{(new['assertion_id'],1)})

    def test_refresh_removes_orphan_derived_document_without_deleting_canonical_data(self):
        fact,_=self.add('original phrase');self.api.initialize();self.api.rebuild()
        with self.store.transaction():
            self.api.index.put_assertion(self.scope,'orphan',1,{'text':'orphan phrase'})
            self.api.index.seal(self.api._generation())
        report=self.api.refresh();self.assertEqual(report['removed_documents'],1)
        self.assertEqual(self.candidates('original'),{(fact['assertion_id'],1)})
        self.assertEqual(self.candidates('orphan'),set())

    def test_refresh_does_not_reindex_documents_after_source_only_change(self):
        self.add('original phrase');self.api.initialize();self.api.rebuild()
        self.store.record_source(self.owner,self.scope,system='synthetic',external_id='1',content='new source revision',
            expected_revision=1,operation_id='source-update')
        with patch.object(self.api.index,'put_assertion',side_effect=AssertionError('no changed body')):
            report=self.api.refresh()
        self.assertEqual(report['added_assertion_revisions'],0)
        self.assertEqual(Retrieval(self.store).search(self.owner,self.scope,query='original')['total'],0)

    def test_refresh_refuses_old_normalization_until_full_rebuild(self):
        self.add('original phrase');self.api.initialize();self.api.rebuild()
        with self.store.transaction():self.store.db.execute("UPDATE lexical_index_meta SET normalization='old-format'")
        with self.assertRaises(PlatformError) as caught:self.api.refresh()
        self.assertEqual(caught.exception.code,'LEXICAL_INDEX_FORMAT')
        self.api.rebuild();self.assertTrue(self.api.audit()['checkpoint_current'])

    def test_posting_check_failure_rolls_back_refresh_with_safe_error(self):
        import sqlite3
        self.add('original phrase');self.api.initialize();self.api.rebuild()
        new,_=self.add('newly confirmed phrase')
        connection=self.store.db
        class FailedCheck:
            def execute(self,sql,*arguments):
                if "VALUES('integrity-check',1)" in sql:
                    raise sqlite3.DatabaseError('synthetic private diagnostic')
                return connection.execute(sql,*arguments)
        with patch.object(self.api,'db',FailedCheck()):
            with self.assertRaises(PlatformError) as caught:self.api.refresh()
        self.assertEqual(caught.exception.code,'LEXICAL_INDEX_INTEGRITY')
        self.assertNotIn('private diagnostic',str(caught.exception))
        self.assertIsNone(self.candidates('newly'))
        self.assertEqual(self.store.get_assertion(self.owner,self.scope,new['assertion_id'])['body']['text'],'newly confirmed phrase')
        self.api.refresh();self.assertEqual(self.candidates('newly'),{(new['assertion_id'],1)})
