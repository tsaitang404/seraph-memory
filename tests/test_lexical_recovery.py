"""Explicit derived recovery with original owner queue and transaction guards."""
from contextlib import closing
import sqlite3
import json
import unittest
from unittest.mock import patch
import test_lexical_jobs as fixtures
from seraph_platform import PlatformStore, PlatformError
from seraph_platform.lexical_canonical import CanonicalLexicalIndex
from seraph_platform.lexical_jobs import KIND
from seraph_platform.retrieval import Retrieval


class LexicalRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.h=fixtures.LexicalJobTests();self.h.setUp();self.addCleanup(self.h.doCleanups)
        h=self.h;self.fact,self.source=h.add('original searchable observation');h.api.rebuild()
        with h.store.transaction():
            h.store.db.execute("INSERT INTO lexical_fts(lexical_fts) VALUES('delete-all')")
        with closing(PlatformStore(h.store.path)) as reopened:
            self.assertEqual(reopened.lexical_startup_status['state'],'quarantined')

    def snapshot(self,*,include_mutation_log=True):
        db=self.h.store.db
        tables=[row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' AND name NOT LIKE 'lexical_%'")]
        return {name:sorted(repr(tuple(row)) for row in db.execute('SELECT * FROM "'+name+'"')) for name in tables if include_mutation_log or name not in ('read_mutation_events','scope_mutation_epochs')}

    def assert_unrecovered(self):
        h=self.h
        self.assertEqual(h.store.db.execute('SELECT state FROM lexical_index_meta').fetchone()[0],'building')
        self.assertEqual(h.store.db.execute("SELECT count(*) FROM lexical_fts WHERE lexical_fts MATCH 'searchable'").fetchone()[0],0)
        with h.store.transaction(read_only=True):self.assertIsNone(h.api.candidates(h.scope,'searchable'))
        self.assertEqual(Retrieval(h.store).search(h.owner,h.scope,query='searchable')['total'],1)

    def test_explicit_rebuild_recovers_postings_and_preserves_all_business_rows(self):
        h=self.h;before=self.snapshot(include_mutation_log=False)
        journal_before=h.store.db.execute('SELECT max(sequence) FROM read_mutation_events').fetchone()[0]
        report=h.api.rebuild()
        self.assertTrue(report['postings_recovered']);self.assertTrue(report['coverage_matches'])
        self.assertTrue(report['fts_postings_checked']);self.assertEqual(self.snapshot(include_mutation_log=False),before)
        self.assertGreater(h.store.db.execute('SELECT max(sequence) FROM read_mutation_events').fetchone()[0],journal_before)
        with closing(PlatformStore(h.store.path)) as reopened:
            self.assertEqual(reopened.lexical_startup_status['state'],'verified')
            with reopened.transaction(read_only=True):
                self.assertEqual(CanonicalLexicalIndex(reopened).candidates(h.scope,'searchable'),{(self.fact['assertion_id'],1)})
        self.assertFalse(h.api.rebuild()['postings_recovered'])

    def test_failure_after_postings_repair_rolls_back_to_quarantined_snapshot(self):
        h=self.h;before=self.snapshot()
        with patch.object(h.api.index,'rebuild',side_effect=RuntimeError('synthetic interrupted replacement')):
            with self.assertRaises(RuntimeError):h.api.rebuild()
        self.assertEqual(self.snapshot(),before);self.assert_unrecovered()

    def test_failed_sqlite_repair_returns_safe_error_and_preserves_state(self):
        h=self.h;before=self.snapshot();connection=h.store.db
        class FailedRepair:
            def execute(self,sql,*args):
                if "VALUES('rebuild')" in sql:raise sqlite3.DatabaseError('private diagnostic')
                return connection.execute(sql,*args)
        with patch.object(h.api,'db',FailedRepair()):
            with self.assertRaises(PlatformError) as error:h.api.rebuild()
        self.assertEqual(error.exception.code,'LEXICAL_INDEX_RECOVERY')
        self.assertNotIn('private',str(error.exception));self.assertEqual(self.snapshot(),before)
        self.assert_unrecovered()

    def test_original_queue_rebuild_completes_without_new_scope_or_duplicate_job(self):
        h=self.h;job=h.enqueue(mode='rebuild')
        self.assertEqual(h.enqueue('repeat-request',mode='rebuild')['id'],job['id'])
        done=h.jobs.run_one(h.owner,h.scope)
        self.assertEqual(done['id'],job['id']);self.assertEqual(done['state'],'succeeded')
        self.assertEqual(h.store.db.execute('SELECT count(*) FROM scopes').fetchone()[0],1)
        with h.store.transaction(read_only=True):self.assertIsNotNone(h.api.candidates(h.scope,'searchable'))

    def test_expired_lease_after_repair_rolls_back_postings_and_completion(self):
        h=self.h;job=h.enqueue(mode='rebuild')
        claim=h.jobs.queue.claim(h.owner,h.scope,kinds=[KIND],lease_seconds=1)
        rebuild=h.jobs.index.rebuild
        def slow():
            report=rebuild();h.now+=2;return report
        with patch.object(h.jobs.index,'rebuild',side_effect=slow):
            with self.assertRaises(PlatformError) as error:
                h.jobs.complete(h.owner,h.scope,job['id'],claim['fencing_token'])
        self.assertEqual(error.exception.code,'STALE_LEASE');self.assert_unrecovered()
        self.assertEqual(h.jobs.queue.get(h.owner,h.scope,job['id'])['state'],'running')

    def test_refresh_does_not_implicitly_recover_missing_postings(self):
        h=self.h
        with self.assertRaises(PlatformError) as error:h.api.refresh()
        self.assertEqual(error.exception.code,'LEXICAL_INDEX_INTEGRITY');self.assert_unrecovered()

    def test_repeated_damage_reuses_completed_rebuild_and_keeps_original_receipts(self):
        h=self.h;job=h.enqueue(mode='rebuild');done=h.jobs.run_one(h.owner,h.scope)
        before=h.store.db.total_changes
        with self.assertRaises(PlatformError):
            h.jobs.recover_completed_rebuild(h.owner,h.scope,job['id'],expected_fencing_token=done['fencing_token'],
                reason='Synthetic recovery',operation_id='unneeded')
        self.assertEqual(h.store.db.total_changes,before)
        with h.store.transaction():h.store.db.execute("INSERT INTO lexical_fts(lexical_fts) VALUES('delete-all')")
        with closing(PlatformStore(h.store.path)):pass
        requested=h.jobs.recover_completed_rebuild(h.owner,h.scope,job['id'],expected_fencing_token=done['fencing_token'],
            reason='Synthetic recovery',operation_id='recover')
        self.assertEqual(requested['restart']['previous'],done)
        self.assertEqual(requested['id'],job['id'])
        with self.assertRaises(PlatformError) as error:
            h.jobs.complete(h.owner,h.scope,job['id'],done['fencing_token'])
        self.assertEqual(error.exception.code,'STALE_LEASE')
        self.assertEqual(h.jobs.run_one(h.owner,h.scope)['state'],'succeeded')
        self.assertEqual(h.jobs.recover_completed_rebuild(h.owner,h.scope,job['id'],expected_fencing_token=done['fencing_token'],
            reason='Synthetic recovery',operation_id='recover'),requested)
        self.assertEqual(h.enqueue(mode='rebuild'),job)
        self.assertEqual(h.store.db.execute('SELECT count(*) FROM jobs WHERE kind=?',(KIND,)).fetchone()[0],1)

    def test_recovery_sql_failure_marks_original_job_failed_with_safe_code(self):
        h=self.h;job=h.enqueue(mode='rebuild');connection=h.store.db
        class FailedRepair:
            def execute(self,sql,*args):
                if "VALUES('rebuild')" in sql:raise sqlite3.DatabaseError('private diagnostic')
                return connection.execute(sql,*args)
        with patch.object(h.jobs.index,'db',FailedRepair()):done=h.jobs.run_one(h.owner,h.scope)
        self.assertEqual(done['id'],job['id']);self.assertEqual(done['state'],'failed')
        self.assertEqual(done['error_code'],'LEXICAL_INDEX_RECOVERY');self.assert_unrecovered()

    def test_recovered_index_preserves_historical_l3_and_current_l2(self):
        h=self.h
        h.store.accept(h.owner,h.scope,self.fact['assertion_id'],assertion_revision=1,
            expected_assertion_revision=1,expected_acceptance_revision=0,reason='Synthetic acceptance',operation_id='accept')
        h.store.revise_assertion(h.owner,h.scope,self.fact['assertion_id'],body={'text':'replacement observation'},
            source_id=self.source['source_id'],source_revision=1,expected_revision=1,reason='Synthetic revision',operation_id='revise')
        before=self.snapshot(include_mutation_log=False);h.api.rebuild();self.assertEqual(self.snapshot(include_mutation_log=False),before)
        retrieval=Retrieval(h.store,candidate_index=h.api)
        self.assertEqual(retrieval.search(h.owner,h.scope,query='searchable',layer='L3')['items'][0]['revision'],1)
        self.assertEqual(retrieval.search(h.owner,h.scope,query='replacement',layer='L2')['items'][0]['revision'],2)
        self.assertEqual(retrieval.search(h.owner,h.scope,query='searchable',layer='L2')['total'],0)

    def test_failed_final_certification_rolls_back_postings_recovery(self):
        h=self.h;before=self.snapshot()
        with patch.object(h.api,'_certify',side_effect=PlatformError('LEXICAL_INDEX_COVERAGE','Synthetic check failure')):
            with self.assertRaises(PlatformError):h.api.rebuild()
        self.assertEqual(self.snapshot(),before);self.assert_unrecovered()

    def test_completed_recovery_requires_exact_fence_and_same_input_generation(self):
        h=self.h;job=h.enqueue(mode='rebuild');done=h.jobs.run_one(h.owner,h.scope)
        with h.store.transaction():h.store.db.execute("INSERT INTO lexical_fts(lexical_fts) VALUES('delete-all')")
        with closing(PlatformStore(h.store.path)):pass
        before=h.store.db.total_changes
        with self.assertRaises(PlatformError) as error:
            h.jobs.recover_completed_rebuild(h.owner,h.scope,job['id'],expected_fencing_token=done['fencing_token']+1,
                reason='Synthetic recovery',operation_id='wrong-fence')
        self.assertEqual(error.exception.code,'STALE_LEASE');self.assertEqual(h.store.db.total_changes,before)
        h.add('new canonical input')
        with self.assertRaises(PlatformError) as error:
            h.jobs.recover_completed_rebuild(h.owner,h.scope,job['id'],expected_fencing_token=done['fencing_token'],
                reason='Synthetic recovery',operation_id='changed-generation')
        self.assertEqual(error.exception.code,'LEXICAL_INDEX_GENERATION')
        self.assertEqual(h.jobs.queue.get(h.owner,h.scope,job['id']),done)

    def test_completed_refresh_cannot_be_repurposed_as_rebuild(self):
        h=self.h;h.api.rebuild();job=h.enqueue();done=h.jobs.run_one(h.owner,h.scope)
        with h.store.transaction():h.store.db.execute("UPDATE lexical_index_meta SET state='building'")
        with self.assertRaises(PlatformError) as error:
            h.jobs.recover_completed_rebuild(h.owner,h.scope,job['id'],expected_fencing_token=done['fencing_token'],
                reason='Synthetic recovery',operation_id='wrong-mode')
        self.assertEqual(error.exception.code,'LEXICAL_INDEX_JOB_STATE')

    def test_malformed_recovery_receipt_is_rejected_without_type_error(self):
        h=self.h;job=h.enqueue(mode='rebuild')
        receipt={'id':job['id'],'input_digest':job['input_digest'],'restart':{'schema':[]}}
        connection=h.store.db
        class MalformedReceipt:
            def execute(self,sql,*args):
                if 'SELECT o.input_digest,o.result_json FROM operations o' in sql:return self
                return connection.execute(sql,*args)
            def fetchone(self):return ('invalid-command',json.dumps(receipt))
        with patch.object(h.store,'db',MalformedReceipt()):
            self.assertFalse(h.jobs._provenance(h.scope,job))
