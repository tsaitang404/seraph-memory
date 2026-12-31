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
from test_schema_fixture import EVIDENCE_RUNTIME_OBJECTS
from test_schema_fixture import EVIDENCE_IDENTITY_TABLES,EVIDENCE_IDENTITY_OBJECTS
from test_schema_fixture import IDENTITY_REVIEW_TABLES,IDENTITY_REVIEW_OBJECTS
"""Revision-scoped review lookup work and atomic synthetic Core63 upgrades."""
from contextlib import closing
from collections import Counter
from pathlib import Path
from unittest.mock import patch
import sqlite3,unittest
from seraph_platform import PlatformStore,PlatformError
from seraph_platform.review import KnowledgeReview
from seraph_platform.retrieval import Retrieval,_canonical_query
from test_schema_fixture import without_review_lookup_schema,REVIEW_LOOKUP_OBJECTS,REDIRECT_OBJECTS,REDIRECT_TABLES
import test_retrieval as fixtures


class ReviewLookupTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.RetrievalTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.review=KnowledgeReview(self.f.store)

    def history(self,count):
        f=self.f;claim,source=f.add('memory historical '+str(f.counter+1))
        for version in range(count):
            self.review.assess(f.admin,f.scope,claim['assertion_id'],assertion_revision=1,
                expected_review_revision=version,status='rejected',confidence=.1,
                evidence=[{'source_id':source['source_id'],'source_revision':1}],
                reason='Synthetic historical review',operation_id=f"review-{claim['assertion_id']}-{version}")
        f.store.revise_assertion(f.admin,f.scope,claim['assertion_id'],body={'text':'memory current '+claim['assertion_id']},
            source_id=source['source_id'],source_revision=1,expected_revision=1,
            reason='Synthetic new revision',operation_id='revise-'+claim['assertion_id'])
        return claim,source

    def snapshot(self,path):
        with closing(sqlite3.connect(path)) as db:
            schema=db.execute('SELECT type,name,tbl_name,sql FROM sqlite_master ORDER BY type,name').fetchall()
            tables=[r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")]
            rows={name:sorted(repr(tuple(r)) for r in db.execute('SELECT * FROM "'+name+'"')) for name in tables}
            return schema,rows

    def historical63(self):
        claim,source=self.history(3);f=self.f;path=f.store.path.parent/'historical63.db'
        with closing(sqlite3.connect(path)) as db:
            f.store.db.backup(db);without_review_lookup_schema(db)
            db.execute("UPDATE platform_meta SET value='63' WHERE key='schema_version'");db.commit()
        return path,claim,source

    def test_unreviewed_current_lookup_work_does_not_grow_with_old_reviews(self):
        f=self.f
        with f.store.transaction():
            short,_=self.history(1);long,_=self.history(128)
        sql=_canonical_query('L2')+' AND a.id=?'
        def measured(key):
            args=(f.scope,key)
            plan=[r[3] for r in f.store.db.execute('EXPLAIN QUERY PLAN '+sql,args)]
            self.assertTrue(any('COVERING INDEX review_assertion_revision' in item and 'assertion_revision=?' in item for item in plan))
            # Exclude one-time statement preparation after fixture DDL from the
            # row-work comparison; both queries still execute all result rows.
            list(f.store.db.execute(sql,args))
            steps=[0]
            def tick():steps[0]+=1;return 0
            f.store.db.set_progress_handler(tick,1)
            try:rows=list(f.store.db.execute(sql,args))
            finally:f.store.db.set_progress_handler(None,0)
            self.assertEqual(len(rows),1);self.assertIsNone(rows[0]['reviewed_revision'])
            return steps[0]
        self.assertLessEqual(measured(long['assertion_id']),measured(short['assertion_id'])+10)
        with closing(f.store.open_reader()) as reader:
            result=Retrieval(reader).search(f.agent,f.scope,query='memory')
            self.assertEqual(result['total'],2)
            self.assertTrue(all(row['review_status']=='unassessed' for row in result['items']))
            self.assertEqual(reader.db.total_changes,0)

    def test_latest_review_is_selected_per_assertion_revision_and_matches_unindexed_query(self):
        f=self.f;claim,source=self.history(8)
        self.review.assess(f.admin,f.scope,claim['assertion_id'],assertion_revision=2,
            expected_review_revision=8,status='verified',confidence=.9,
            evidence=[{'source_id':source['source_id'],'source_revision':1}],reason='Synthetic current review',operation_id='current-review')
        sql=_canonical_query('L2')+' AND a.id=?';args=(f.scope,claim['assertion_id'])
        actual=[dict(r) for r in f.store.db.execute(sql,args)]
        reference=sql.replace('review_revisions rv WHERE','review_revisions rv NOT INDEXED WHERE')
        self.assertEqual(actual,[dict(r) for r in f.store.db.execute(reference,args)])
        self.assertEqual((actual[0]['reviewed_revision'],actual[0]['review_status'],actual[0]['confidence']),(2,'verified',.9))
        old=sql.replace('r.revision=a.current_revision','r.revision=1')
        self.assertEqual([dict(r) for r in f.store.db.execute(old,args)][0]['review_status'],'rejected')

    def test_nonempty63_upgrade_preserves_all_business_rows_and_reopens_without_changes(self):
        path,claim,source=self.historical63();before=self.snapshot(path);inode=path.stat().st_ino;f=self.f
        with closing(PlatformStore(path)) as upgraded:
            assert_current_schema(self,upgraded);assert_empty_alias_table(self,upgraded);self.assertEqual(path.stat().st_ino,inode)
            for table in RECALL_TABLES:
                self.assertEqual(upgraded.db.execute('SELECT count(*) FROM '+table).fetchone()[0],0)
            after=self.snapshot(path)
            excluded={'scope_mutation_epochs','platform_meta','read_mutation_events','sqlite_sequence','read_evidence_meta','read_evidence_generation'}|REDIRECT_TABLES|IDENTITY_REVIEW_TABLES|EVIDENCE_IDENTITY_TABLES|NOTE_SELECTION_TABLES|INTERPRETATION_TABLES|ALIAS_TABLES|ASSERTION_IDENTITY_TABLES|COALESCENCE_EVIDENCE_TABLES|COALESCENCE_ADOPTION_TABLES|COALESCENCE_ADOPTION_STATE_TABLES|COALESCENCE_EXTENSION_TABLES|EVIDENCE_APPEND_SCAN_TABLES|set(INSTANCE_TABLES)|{'extraction_job_events'}|set(RECALL_TABLES)
            self.assertEqual({k:v for k,v in before[1].items() if k not in excluded},
                             {k:v for k,v in after[1].items() if k not in excluded})
            self.assertEqual(upgraded.db.execute('SELECT state FROM read_evidence_meta').fetchone()[0],'building')
            # Existing Core63 tracking also records the migration receipt and
            # schema-version updates for Core64 through the current declared target. Business rows stay put.
            with closing(sqlite3.connect(path)) as db:
                new_events=[tuple(r) for r in db.execute('SELECT table_name,operation FROM read_mutation_events ORDER BY sequence DESC LIMIT 2')]
                self.assertEqual(new_events,[('platform_meta','UPDATE'),('platform_meta','INSERT')])
                # Each declared Core64+ migration records digest/version; Core68 and Core86 reset evidence state.
                versions=int(PlatformStore.SCHEMA_VERSION)-63
                resets=sum(n<=int(PlatformStore.SCHEMA_VERSION) for n in (68,86))
                event_count=2*versions+3*resets
                self.assertEqual(len(after[1]['read_mutation_events']),len(before[1]['read_mutation_events'])+event_count)
                events=[tuple(r) for r in db.execute('SELECT table_name,operation FROM read_mutation_events ORDER BY sequence DESC LIMIT ?',(event_count,))]
                self.assertEqual(Counter(events),Counter({('platform_meta','INSERT'):versions,('platform_meta','UPDATE'):versions,
                    ('read_evidence_generation','UPDATE'):resets,('read_evidence_meta','UPDATE'):2*resets}))
                self.assertEqual([r for r in before[1]['sqlite_sequence'] if "'read_mutation_events'" not in r],
                                 [r for r in after[1]['sqlite_sequence'] if "'read_mutation_events'" not in r])
            self.assertEqual({r[1] for r in after[0]}-{r[1] for r in before[0]},REVIEW_LOOKUP_OBJECTS|REDIRECT_OBJECTS|IDENTITY_REVIEW_OBJECTS|EVIDENCE_IDENTITY_OBJECTS|EVIDENCE_RUNTIME_OBJECTS|NOTE_SELECTION_OBJECTS|INTERPRETATION_OBJECTS|MAPPING_MULTIPLICITY_OBJECTS|{'endpoint_review_bindings','verification_resumption_events','verification_resumption_receipts'}|set(scope_objects())|ALIAS_OBJECTS|REFRESH_INDEX_OBJECTS|PARENT_LINK_OBJECTS|ASSERTION_IDENTITY_OBJECTS|COALESCENCE_EVIDENCE_OBJECTS|COALESCENCE_ADOPTION_OBJECTS|COALESCENCE_ADOPTION_STATE_OBJECTS|COALESCENCE_EXTENSION_OBJECTS|COALESCENCE_EXTENSION_LOOKUP_OBJECTS|EVIDENCE_APPEND_SCAN_OBJECTS|EVIDENCE_APPROVAL_LOOKUP_OBJECTS|SOURCE_REVIEW_HISTORY_OBJECTS|SCOPE_CURRENT_OBJECTS|INSTANCE_OBJECTS)
            self.assertEqual(upgraded.db.execute('PRAGMA foreign_key_check').fetchall(),[])
            self.assertEqual(upgraded.db.execute('PRAGMA integrity_check').fetchone()[0],'ok')
            self.assertEqual(upgraded.revise_assertion(f.admin,f.scope,claim['assertion_id'],body={'text':'memory current '+claim['assertion_id']},
                source_id=source['source_id'],source_revision=1,expected_revision=1,
                reason='Synthetic new revision',operation_id='revise-'+claim['assertion_id'])['revision'],2)
            with closing(upgraded.open_reader()) as reader:
                self.assertEqual(Retrieval(reader).search(f.agent,f.scope,query='memory')['total'],1)
                self.assertEqual(reader.db.total_changes,0)
        after=self.snapshot(path)
        with closing(PlatformStore(path)):pass
        self.assertEqual(self.snapshot(path),after)

    def test_partial64_migration_rolls_back_index_metadata_and_data(self):
        path,_,_=self.historical63();before=self.snapshot(path);read=Path.read_text
        def broken(file,*args,**kwargs):
            raw=read(file,*args,**kwargs)
            return raw+'\nCREATE TABLE incomplete(' if file.name=='migration_v64.sql' else raw
        with patch.object(Path,'read_text',broken),self.assertRaises(PlatformError):PlatformStore(path)
        self.assertEqual(self.snapshot(path),before)
        with closing(PlatformStore(path)):pass

    def test_missing_or_replaced_index_refuses_reopen_without_repair(self):
        for replacement in (False,True):
            with self.subTest(replacement=replacement):
                path=self.f.store.path.parent/('damaged-'+str(replacement)+'.db')
                with closing(sqlite3.connect(path)) as db:
                    self.f.store.db.backup(db);db.execute('DROP INDEX review_assertion_revision')
                    if replacement:db.execute('CREATE INDEX review_assertion_revision ON review_revisions(assertion_id,revision)')
                    db.commit()
                before=self.snapshot(path)
                with self.assertRaises(PlatformError) as error:PlatformStore(path)
                self.assertEqual(error.exception.code,'SCHEMA_VERSION');self.assertEqual(self.snapshot(path),before)
