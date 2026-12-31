from test_schema_fixture import SOURCE_REVIEW_HISTORY_OBJECTS,SCOPE_CURRENT_OBJECTS,INSTANCE_OBJECTS,INSTANCE_TABLES,RECALL_TABLES
from test_schema_fixture import EVIDENCE_APPROVAL_LOOKUP_OBJECTS
from test_schema_fixture import EVIDENCE_APPEND_SCAN_OBJECTS,EVIDENCE_APPEND_SCAN_TABLES
from test_schema_fixture import COALESCENCE_EXTENSION_LOOKUP_OBJECTS
from test_schema_fixture import COALESCENCE_EXTENSION_OBJECTS,COALESCENCE_EXTENSION_TABLES
from test_schema_fixture import COALESCENCE_ADOPTION_STATE_OBJECTS,COALESCENCE_ADOPTION_STATE_TABLES
from test_schema_fixture import COALESCENCE_ADOPTION_OBJECTS,COALESCENCE_ADOPTION_TABLES
from test_schema_fixture import COALESCENCE_EVIDENCE_OBJECTS,COALESCENCE_EVIDENCE_TABLES
from test_schema_fixture import ASSERTION_IDENTITY_OBJECTS,ASSERTION_IDENTITY_TABLES
from test_schema_fixture import PARENT_LINK_OBJECTS
from test_schema_fixture import assert_current_schema,assert_empty_alias_table,ALIAS_TABLES,ALIAS_OBJECTS,REFRESH_INDEX_OBJECTS
from seraph_platform.scope_mutation_tracking import expected_objects as scope_objects
from test_schema_fixture import INTERPRETATION_TABLES,INTERPRETATION_OBJECTS
from test_schema_fixture import MAPPING_MULTIPLICITY_OBJECTS
from test_schema_fixture import NOTE_SELECTION_TABLES,NOTE_SELECTION_OBJECTS
from test_schema_fixture import EVIDENCE_IDENTITY_TABLES,EVIDENCE_IDENTITY_OBJECTS
from test_schema_fixture import IDENTITY_REVIEW_TABLES,IDENTITY_REVIEW_OBJECTS
"""Canonical subject lookup: bounded work and transactional Core55 upgrade."""
from contextlib import closing
from pathlib import Path
import sqlite3
import unittest
from unittest.mock import patch
import test_retrieval as fixtures
from test_schema_fixture import without_subject_lookup_schema,EVIDENCE_CONTRIBUTION_OBJECTS,EVIDENCE_PRODUCER_OBJECTS,EVIDENCE_WITHDRAWAL_OBJECTS,EVIDENCE_TASK_OBJECTS,READ_PAYLOAD_OBJECTS,READ_EVIDENCE_OBJECTS,READ_MUTATION_OBJECTS,REVIEW_LOOKUP_OBJECTS,REDIRECT_OBJECTS,REDIRECT_TABLES
from seraph_platform import PlatformStore,PlatformError
from seraph_platform.retrieval import Retrieval
from seraph_platform.lexical_canonical import CanonicalLexicalIndex


class SubjectLookupTests(unittest.TestCase):
    add=fixtures.RetrievalTests.add

    def setUp(self):
        fixtures.RetrievalTests.setUp(self)
        self.subject=self.store.create_entity(self.admin,self.scope,namespace='subject-test',external_key='one',
            type_key='host',name='Canonical subject',operation_id='subject-one')['entity_id']
        self.fact,self.source=self.add('Canonical old fact',subject_id=self.subject,predicate='online',object_value={'type':'boolean','value':True})
        self.store.accept(self.admin,self.scope,self.fact['assertion_id'],assertion_revision=1,
            expected_assertion_revision=1,expected_acceptance_revision=0,reason='Synthetic',operation_id='accept-one')

    def test_structural_sql_uses_canonical_index_with_work_independent_of_unrelated_assertions(self):
        retrieval=Retrieval(self.store)
        def measured(layer):
            captured=[]
            def capture(sql,params,scope,*,_rows=None):
                self.assertIsNone(_rows)  # This probe measures the native SQL path.
                captured.append((sql,params));return iter(())
            with self.store.transaction(read_only=True),patch.object(retrieval,'_candidate_evidence',side_effect=capture):
                retrieval._eligible(self.agent,self.scope,layer,None,_promotion_conflicts=True,_subject_id=self.subject)
                sql,params=captured[0]
                plan=[r[3] for r in self.store.db.execute('EXPLAIN QUERY PLAN '+sql,params)]
                self.assertTrue(any('assertion_subject_revisions' in p and '<expr>=?' in p for p in plan))
                steps=[0]
                def tick():steps[0]+=1;return 0
                self.store.db.set_progress_handler(tick,1)
                try:rows=list(self.store.db.execute(sql,params))
                finally:self.store.db.set_progress_handler(None,0)
                self.assertEqual([r['id'] for r in rows],[self.fact['assertion_id']])
            return steps[0]
        initial={layer:measured(layer) for layer in ('L2','L3')}
        with self.store.transaction():
            for number in range(300):self.add('Unrelated '+str(number))
        for layer in ('L2','L3'):self.assertLessEqual(measured(layer),initial[layer]+50)

    def historical(self):
        other=self.store.create_entity(self.admin,self.scope,namespace='subject-test',external_key='two',
            type_key='host',name='Current subject',operation_id='subject-two')['entity_id']
        self.store.revise_assertion(self.admin,self.scope,self.fact['assertion_id'],
            body={'text':'Canonical new fact','subject_id':other,'predicate':'online','object_value':{'type':'boolean','value':False}},
            source_id=self.source['source_id'],source_revision=1,expected_revision=1,reason='Synthetic',operation_id='revise-one')
        CanonicalLexicalIndex(self.store).rebuild()
        path=self.store.path.parent/'historical55.db'
        with closing(sqlite3.connect(path)) as db:
            self.store.db.backup(db);without_subject_lookup_schema(db)
            db.execute("UPDATE platform_meta SET value='55' WHERE key='schema_version'");db.commit()
        return path,other

    def snapshot(self,path):
        with closing(sqlite3.connect(path)) as db:
            schema=list(db.execute("SELECT type,name,tbl_name,sql FROM sqlite_master ORDER BY type,name"))
            tables=[r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
            rows={name:sorted(repr(tuple(r)) for r in db.execute('SELECT * FROM "'+name+'"')) for name in tables}
            return schema,rows

    def test_nonempty55_upgrade_and_reopen_preserve_data_and_exact_revision_subjects(self):
        path,other=self.historical();before=self.snapshot(path);inode=path.stat().st_ino
        with closing(PlatformStore(path)) as upgraded:
            assert_current_schema(self,upgraded);assert_empty_alias_table(self,upgraded);self.assertEqual(path.stat().st_ino,inode)
            for table in RECALL_TABLES:
                self.assertEqual(upgraded.db.execute('SELECT count(*) FROM '+table).fetchone()[0],0)
            self.assertEqual(upgraded.lexical_startup_status['state'],'verified')
            retrieval=Retrieval(upgraded)
            with upgraded.transaction(read_only=True):
                old=retrieval._eligible(self.agent,self.scope,'L3',None,_promotion_conflicts=True,_subject_id=self.subject)
                current=retrieval._eligible(self.agent,self.scope,'L2',None,_promotion_conflicts=True,_subject_id=other)
                self.assertEqual([r['revision'] for r in old],[1]);self.assertEqual([r['revision'] for r in current],[2])
                self.assertEqual(retrieval._eligible(self.agent,self.scope,'L2',None,_promotion_conflicts=True,_subject_id=self.subject),[])
            self.assertEqual(upgraded.db.execute('PRAGMA foreign_key_check').fetchall(),[])
            self.assertEqual(upgraded.db.execute('PRAGMA integrity_check').fetchone()[0],'ok')
        after=self.snapshot(path)
        self.assertEqual({k:v for k,v in before[1].items() if k!='platform_meta'},
            {k:after[1][k] for k in before[1] if k!='platform_meta'})
        self.assertEqual(set(after[1])-set(before[1]),{'evidence_contributions','evidence_producer_bindings','evidence_contribution_withdrawals','read_payload_meta','read_body_payloads','read_evidence_meta','read_evidence_generation','read_evidence_payloads','read_mutation_events','scope_mutation_epochs'}|REDIRECT_TABLES|IDENTITY_REVIEW_TABLES|EVIDENCE_IDENTITY_TABLES|NOTE_SELECTION_TABLES|INTERPRETATION_TABLES|ALIAS_TABLES|ASSERTION_IDENTITY_TABLES|COALESCENCE_EVIDENCE_TABLES|COALESCENCE_ADOPTION_TABLES|COALESCENCE_ADOPTION_STATE_TABLES|COALESCENCE_EXTENSION_TABLES|EVIDENCE_APPEND_SCAN_TABLES|set(INSTANCE_TABLES)|{'extraction_job_events'}|set(RECALL_TABLES))
        additions=set(after[0])-set(before[0])
        self.assertEqual({row[1] for row in additions},EVIDENCE_CONTRIBUTION_OBJECTS|EVIDENCE_PRODUCER_OBJECTS|EVIDENCE_WITHDRAWAL_OBJECTS|EVIDENCE_TASK_OBJECTS|READ_PAYLOAD_OBJECTS|READ_EVIDENCE_OBJECTS|READ_MUTATION_OBJECTS|REVIEW_LOOKUP_OBJECTS|REDIRECT_OBJECTS|IDENTITY_REVIEW_OBJECTS|EVIDENCE_IDENTITY_OBJECTS|NOTE_SELECTION_OBJECTS|INTERPRETATION_OBJECTS|MAPPING_MULTIPLICITY_OBJECTS|{'endpoint_review_bindings','verification_resumption_events','verification_resumption_receipts'}|{'trilium_sync_maps','review_revisions','assertion_subject_revisions','extraction_review_event_transition'}|set(scope_objects())|ALIAS_OBJECTS|REFRESH_INDEX_OBJECTS|PARENT_LINK_OBJECTS|ASSERTION_IDENTITY_OBJECTS|COALESCENCE_EVIDENCE_OBJECTS|COALESCENCE_ADOPTION_OBJECTS|COALESCENCE_ADOPTION_STATE_OBJECTS|COALESCENCE_EXTENSION_OBJECTS|COALESCENCE_EXTENSION_LOOKUP_OBJECTS|EVIDENCE_APPEND_SCAN_OBJECTS|EVIDENCE_APPROVAL_LOOKUP_OBJECTS|SOURCE_REVIEW_HISTORY_OBJECTS|SCOPE_CURRENT_OBJECTS|INSTANCE_OBJECTS|{'plugin_documents','plugin_sync_attempts'})
        from seraph_platform.review_reset_schema import target_schema
        review_sql=next(row[3] for row in after[0] if row[0]=='table' and row[1]=='review_revisions')
        self.assertEqual(review_sql.replace('CREATE TABLE "review_revisions"','CREATE TABLE review_revisions',1),target_schema()['review_revisions'])
        self.assertIn(('index','assertion_subject_revisions','assertion_revisions',
            "CREATE INDEX assertion_subject_revisions ON assertion_revisions(scope_id,json_extract(body_json,'$.subject_id'),assertion_id,revision)"),additions)
        with closing(PlatformStore(path)):pass
        self.assertEqual(self.snapshot(path),after)

    def test_partial_migration_rolls_back_index_and_metadata(self):
        path,_=self.historical();before=self.snapshot(path);read=Path.read_text
        def broken(p,*a,**kw):
            return 'CREATE INDEX partial_subject ON assertion_revisions(scope_id);\nCREATE TABLE incomplete(' if p.name=='migration_v56.sql' else read(p,*a,**kw)
        with patch.object(Path,'read_text',broken):
            with self.assertRaises(PlatformError):PlatformStore(path)
        self.assertEqual(self.snapshot(path),before)

    def test_missing_or_replaced_index_refuses_reopen_without_silent_repair(self):
        for replacement in (False,True):
            with self.subTest(replacement=replacement):
                path=self.store.path.parent/('damaged-'+str(replacement)+'.db')
                with closing(sqlite3.connect(path)) as db:
                    self.store.db.backup(db);db.execute('DROP INDEX assertion_subject_revisions')
                    if replacement:db.execute('CREATE INDEX assertion_subject_revisions ON assertion_revisions(scope_id)')
                    db.commit()
                before=self.snapshot(path)
                with self.assertRaises(PlatformError) as error:PlatformStore(path)
                self.assertEqual(error.exception.code,'SCHEMA_VERSION');self.assertEqual(self.snapshot(path),before)
