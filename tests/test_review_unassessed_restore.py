from test_schema_fixture import POST_84_TABLES
"""Append-only unknown assessment, strict migration and no automatic acceptance."""
from test_schema_fixture import assert_current_schema,assert_empty_alias_table,ALIAS_TABLES
import sqlite3,unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
from seraph_platform import PlatformError,PlatformStore
from seraph_platform.review import KnowledgeReview
from seraph_platform.queue import JobQueue
from seraph_platform.promotion import Promotion
import test_retrieval as fixtures


class UnassessedRestoreTests(unittest.TestCase):
    def setUp(self):
        self.h=fixtures.RetrievalTests();self.h.setUp();self.addCleanup(self.h.doCleanups)
        self.store=self.h.store;self.api=KnowledgeReview(self.store)
        self.claim,self.source=self.h.add('Synthetic unknown assessment restoration')
        self.aid=self.claim['assertion_id']
        self.feedback=self.api.feedback(self.h.admin,self.h.scope,self.aid,assertion_revision=1,kind='uncertain',reason='Synthetic pending check',operation_id='pending')

    def restore(self,**extra):
        args=dict(assertion_revision=1,expected_review_revision=self.api.get(self.h.admin,self.h.scope,self.aid)['review_revision'],
            reason='Synthetic compensation restores unknown assessment',operation_id='restore-unknown')
        args.update(extra)
        with self.store.transaction():return self.api._restore_unassessed_in_transaction(self.h.admin,self.h.scope,self.aid,**args)

    def snapshot(self):
        return {t:[tuple(r) for r in self.store.db.execute('SELECT * FROM '+t+' ORDER BY rowid')] for t in
            ('review_revisions','review_heads','jobs','operations','acceptances','acceptance_history','outbox')}

    def test_unknown_restoration_appends_history_and_never_promotes(self):
        before=self.snapshot();result=self.restore();review=self.api.get(self.h.admin,self.h.scope,self.aid)
        self.assertEqual(review['status'],'unassessed');self.assertIsNone(review['confidence'])
        self.assertEqual(len(self.snapshot()['review_revisions']),len(before['review_revisions'])+1)
        self.assertEqual(self.snapshot()['review_revisions'][:-1],before['review_revisions'])
        self.assertFalse(result['acceptance_changed']);self.assertEqual(self.snapshot()['acceptances'],before['acceptances'])
        self.assertIn('REVIEW_REQUIRED',Promotion(self.store).check(self.h.admin,self.h.scope,self.aid)['reasons'])
        self.assertFalse(Promotion(self.store).check(self.h.admin,self.h.scope,self.aid)['ready'])

    def test_restoration_fences_old_generation_without_reactivating_leases(self):
        queue=JobQueue(self.store);job=queue.claim(self.h.admin,self.h.scope,job_id=self.feedback['verification_job_id'])
        result=self.restore();after=queue.get(self.h.admin,self.h.scope,job['id'])
        self.assertEqual(result['fenced_jobs'],1);self.assertEqual(after['state'],'superseded')
        self.assertGreater(after['fencing_token'],job['fencing_token']);self.assertIsNone(after['lease_until'])
        with self.assertRaises(PlatformError):queue.complete(self.h.admin,self.h.scope,job['id'],job['fencing_token'],result={})

    def test_database_rejects_score_or_evidence_on_unknown_marker_and_keeps_immutability(self):
        before=self.snapshot()
        for score,evidence in ((.8,[]),(None,[{'source_id':self.source['source_id'],'source_revision':1}])):
            with self.assertRaises(sqlite3.IntegrityError):
                with self.store.transaction():self.api._write(self.h.admin,self.h.scope,self.aid,1,'unassessed',score,'Invalid unknown marker',evidence,'bad-marker')
            self.assertEqual(before,self.snapshot())
        self.restore()
        for sql in ('UPDATE review_revisions SET confidence=0','DELETE FROM review_revisions'):
            with self.assertRaises(sqlite3.IntegrityError):
                with self.store.transaction():self.store.db.execute(sql)

    def test_restore_requires_managed_write_admin_and_fresh_pending_state(self):
        with self.assertRaises(PlatformError):self.api._restore_unassessed_in_transaction(self.h.admin,self.h.scope,self.aid,
            assertion_revision=1,expected_review_revision=1,reason='Synthetic',operation_id='outside')
        with self.assertRaises(PlatformError):
            with self.store.transaction(read_only=True):self.restore()
        before=self.snapshot()
        with self.assertRaises(PlatformError) as error:self.restore(expected_review_revision=999)
        self.assertEqual(error.exception.code,'REVISION_CONFLICT');self.assertEqual(before,self.snapshot())
        self.restore()
        with self.assertRaises(PlatformError) as error:self.restore()
        self.assertEqual(error.exception.code,'REVIEW_RESTORE_STATE')

    def test_late_failure_rolls_back_marker_fence_and_audit(self):
        before=self.snapshot();event=self.store._event
        def injected(*args,**kwargs):
            if args[4]=='review.unassessed_restored':raise RuntimeError('Synthetic late restore failure')
            return event(*args,**kwargs)
        with patch.object(self.store,'_event',side_effect=injected):
            with self.assertRaises(RuntimeError):self.restore()
        self.assertEqual(before,self.snapshot())

    def test_public_assess_does_not_expose_internal_unknown_restoration(self):
        with self.assertRaises(PlatformError):self.api.assess(self.h.admin,self.h.scope,self.aid,assertion_revision=1,expected_review_revision=1,
            status='unassessed',confidence=0,evidence=[dict(source_id=self.source['source_id'],source_revision=1)],reason='Not a compensation',operation_id='public-reset')

    def test_nonadmin_cannot_restore_even_with_scope_permissions(self):
        self.store.set_grants(self.h.admin,self.h.agent.principal_id,self.h.scope,['read','write','accept'])
        before=self.snapshot()
        with self.assertRaises(PlatformError):
            with self.store.transaction():self.api._restore_unassessed_in_transaction(self.h.agent,self.h.scope,self.aid,
                assertion_revision=1,expected_review_revision=1,reason='Not administrator',operation_id='denied-reset')
        self.assertEqual(before,self.snapshot())

    def test_historical_unknown_does_not_replace_current_review_or_restore_acceptance(self):
        import test_entity_split_knowledge_prepare as prepared
        h=prepared.SplitKnowledgePreparationTests();h.setUp();self.addCleanup(h.doCleanups);h.approve();receipt=h.apply()
        old=receipt['pending_historical_reconciliation'][0];store=h.f.store;review=KnowledgeReview(store)
        current=review.get(h.f.admin,h.f.scope,old['assertion_id']);before=h.snapshot()
        with store.transaction():review._restore_unassessed_in_transaction(h.f.admin,h.f.scope,old['assertion_id'],
            assertion_revision=old['assertion_revision'],expected_review_revision=current['review_revision'],
            reason='Synthetic historical unknown restoration',operation_id='historical-reset')
        after=h.snapshot()
        for table in ('assertion_interpretations','assertion_revisions','acceptances','acceptance_history'):
            self.assertEqual(before[table],after[table])
        selected=review.get(h.f.admin,h.f.scope,old['assertion_id'],assertion_revision=old['assertion_revision'])
        self.assertEqual(selected['status'],'unassessed');self.assertIsNone(selected['confidence'])
        now=review.get(h.f.admin,h.f.scope,old['assertion_id'])
        self.assertEqual((now['status'],now['confidence']),(current['status'],current['confidence']))


class ReviewResetMigrationTests(unittest.TestCase):
    def setUp(self):UnassessedRestoreTests.setUp(self)
    def historical(self):
        from test_schema_fixture import without_review_reset_schema
        path=self.store.path.parent/'historical73-review.db'
        with closing(sqlite3.connect(path)) as db:
            self.store.db.backup(db);without_review_reset_schema(db)
            db.execute("UPDATE platform_meta SET value='73' WHERE key='schema_version'");db.commit()
        return path

    def database(self,path):
        with closing(sqlite3.connect(path)) as db:
            return ([tuple(r) for r in db.execute('SELECT type,name,sql FROM sqlite_master ORDER BY name')],
                {t:[tuple(r) for r in db.execute('SELECT * FROM "'+t+'"')] for t, in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchall()})

    def test_nonempty73_upgrade_keeps_every_business_row_and_inode(self):
        path=self.historical();before=self.database(path);inode=path.stat().st_ino
        with closing(PlatformStore(path,clock=self.store.clock)) as upgraded:
            assert_current_schema(self,upgraded);assert_empty_alias_table(self,upgraded);self.assertEqual(path.stat().st_ino,inode)
            after=self.database(path);excluded={'scope_mutation_epochs','platform_meta','read_mutation_events'}|ALIAS_TABLES|POST_84_TABLES|{'read_evidence_generation'}
            self.assertEqual(set(after[1])-set(before[1]),{'scope_mutation_epochs'}|ALIAS_TABLES|POST_84_TABLES)
            for table in POST_84_TABLES:self.assertEqual(after[1][table],[])
            self.assertEqual(after[1]['read_evidence_generation'],[(1,before[1]['read_evidence_generation'][0][1]+1)])  # Core86 invalidation
            self.assertEqual({k:v for k,v in before[1].items() if k not in excluded},{k:v for k,v in after[1].items() if k not in excluded})
            self.assertEqual(upgraded.db.execute('PRAGMA foreign_keys').fetchone()[0],1)
            self.assertFalse(upgraded.db.execute('PRAGMA foreign_key_check').fetchall())
            self.assertEqual(upgraded.db.execute('PRAGMA integrity_check').fetchone()[0],'ok')
        stable=self.database(path)
        with closing(PlatformStore(path,clock=self.store.clock)):pass
        self.assertEqual(stable,self.database(path))

    def test_late_migration_failure_restores_old_schema_rows_and_tracking(self):
        path=self.historical();before=self.database(path);original=Path.read_text
        def changed(p,*args,**kwargs):
            value=original(p,*args,**kwargs)
            return value+'\nCREATE TABLE incomplete(' if p.name=='migration_v74.sql' else value
        with patch.object(Path,'read_text',changed):
            with self.assertRaises((PlatformError,sqlite3.Error)):PlatformStore(path)
        self.assertEqual(before,self.database(path))

    def test_replaced_checksum_or_custom_dependency_is_rejected(self):
        path=self.historical()
        with closing(sqlite3.connect(path)) as db:db.execute('CREATE VIEW custom_review_view AS SELECT * FROM review_revisions');db.commit()
        before=self.database(path)
        with self.assertRaises(PlatformError):PlatformStore(path)
        self.assertEqual(before,self.database(path))
        original=Path.read_text
        def changed(p,*args,**kwargs):
            value=original(p,*args,**kwargs)
            return value+'\n-- replaced definition\n' if p.name=='migration_v74.sql' else value
        before=self.database(self.store.path)
        with patch.object(Path,'read_text',changed):
            with self.assertRaises(PlatformError):PlatformStore(self.store.path)
        self.assertEqual(before,self.database(self.store.path))

    def test_weakened_migration_constraint_cannot_certify_itself(self):
        path=self.historical();before=self.database(path);original=Path.read_text
        def changed(p,*args,**kwargs):
            value=original(p,*args,**kwargs)
            return value.replace("evidence_json='[]'","1=1") if p.name=='migration_v74.sql' else value
        with patch.object(Path,'read_text',changed):
            with self.assertRaises(PlatformError):PlatformStore(path)
        self.assertEqual(before,self.database(path))
