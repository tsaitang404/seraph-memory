"""File/version/funnel drilldown uses the dashboard's complete evidence fence."""
import json

from test_platform_core import PlatformCase
from seraph_platform.cache import MemoryCache
from seraph_platform.observability import snapshot
from seraph_platform.queue import JobQueue


class ObservabilityLineageTests(PlatformCase):
    def setUp(self):
        super().setUp()
        self.cache = MemoryCache(self.store)
        self.cid = self.cache.create(self.admin, self.scope, name='synthetic.md',
            content='abc', auto_compress=False, operation_id=self.op())['cache_id']
        self.sid = self.store.db.execute('SELECT source_id FROM memory_caches WHERE id=?',
                                         (self.cid,)).fetchone()[0]

    def read(self, **kw):
        return snapshot(self.store, self.admin, self.scope, **kw)

    def task(self, revision, *, state='queued', report=None):
        job = JobQueue(self.store)._enqueue(self.scope, kind='knowledge.extract',
            dedupe_key=self.op(), payload={'source_id':self.sid,'source_revision':revision}, input_versions=[])
        if state != 'queued':
            self.store.db.execute('UPDATE jobs SET state=?,result_json=?,completion_digest=? WHERE id=?',
                (state, json.dumps(report) if report is not None else None,
                 'synthetic-completion' if report is not None else None, job['id']))
        return job['id']

    def test_file_lifecycle_size_deltas_policy_revisions_and_unknown_ownership(self):
        self.clock.now += 10
        self.cache.write(self.admin,self.scope,self.cid,content='abcdefgh',expected_revision=1,
                         reason='synthetic growth',operation_id=self.op())
        self.clock.now += 10
        self.cache.write(self.admin,self.scope,self.cid,content='ab',expected_revision=2,
                         reason='synthetic shrink',operation_id=self.op())
        self.cache.configure(self.admin,self.scope,self.cid,capacity_chars=9000,auto_compress=False,
            compress_at=.8,compression_mode='abstractive',expected_revision=3,
            reason='synthetic policy only',operation_id=self.op())
        data = self.read()
        files = data['file_activity']
        self.assertEqual((files['created_files'],files['modified_files'],files['source_version_events']), (1,1,3))
        self.assertEqual((files['size_increase_characters'],files['size_decrease_characters']), (8,6))
        self.assertIsNone(files['removed_files'])
        self.assertEqual(files['unattributed_operation_events'],3)
        self.assertEqual(data['files'][0]['last_source_change_at'],self.clock())
        self.assertEqual(data['files'][0]['period_source_versions'],3)
        self.assertEqual([c['change'] for c in data['source_changes']],['created','modified','modified'])
        self.assertTrue(all(c['operation_instance_id'] is None for c in data['source_changes']))
        later = self.read(start=self.clock(),end=self.clock()+1)['file_activity']
        self.assertEqual((later['created_files'],later['modified_files'],later['source_version_events']), (0,1,1))
        self.assertEqual((later['size_increase_characters'],later['size_decrease_characters']), (0,6))
        self.assertNotIn('abcdefgh', str(data))

    def test_source_version_funnel_deduplicates_tasks_and_exposes_safe_linkage(self):
        aid = self.store.create_assertion(self.admin,self.scope,body={'text':'synthetic candidate'},
            source_id=self.sid,source_revision=1,operation_id=self.op())['assertion_id']
        one = self.task(1)
        two = self.task(1, state='succeeded', report={'ingested':[{'assertion_id':aid}], 'review':[]})
        for job in (one,two):
            self.store.db.execute('INSERT INTO extraction_claims VALUES (?,?,?,?,?,?,?,?,?,?)',
                (job,0,self.scope,aid,1,self.sid,1,0,3,'synthetic-digest'))
        self.clock.now += 10
        self.cache.write(self.admin,self.scope,self.cid,content='new',expected_revision=1,
                         reason='synthetic second version',operation_id=self.op())
        empty = self.task(2, state='succeeded', report={'ingested':[],'review':[]})
        self.task(2, state='failed')
        data = self.read()
        funnel = data['extraction_funnel']
        self.assertEqual((funnel['source_versions'],funnel['triggered_versions'],funnel['untriggered_versions']), (2,2,0))
        self.assertEqual(funnel['job_state_counts'], {'superseded':1,'succeeded':2,'failed':1})
        self.assertEqual(funnel['distinct_candidates'],1)
        self.assertEqual(funnel['empty_successful_jobs'],1)
        self.assertEqual(len(funnel['versions']),2)
        self.assertEqual(funnel['versions'][0]['candidate_ids'],[aid])
        self.assertEqual(set(funnel['versions'][0]['job_ids']),{one,two})
        self.assertIn(empty,funnel['versions'][1]['job_ids'])
        self.assertEqual(data['source_changes'][0]['candidate_ids'],[aid])
        state = data['candidate_states'][0]
        self.assertEqual(state['assertion_id'],aid)
        self.assertEqual(state['review_status'],'unassessed')
        self.assertEqual(state['acceptance_status'],'not_accepted')
        self.assertIn('REVIEW_REQUIRED',state['known_promotion_blockers'])
        self.assertNotIn('synthetic candidate',str(data))

    def test_hidden_candidate_report_never_becomes_empty_or_a_disclosed_count(self):
        # Reuse the real two-owner fixture rather than weakening any fence.
        from test_recall_observations import RecallObservationTests
        fixture=RecallObservationTests();self.addCleanup(fixture.doCleanups);fixture.setUp()
        store=fixture.store
        store.db.execute('INSERT INTO assertion_evidence VALUES (?,?,?,?,?)',
            (fixture.alpha,1,fixture.scope,fixture.private_source,1))
        job=JobQueue(store)._enqueue(fixture.scope,kind='knowledge.extract',dedupe_key=fixture.op(),
            payload={'source_id':fixture.shared,'source_revision':1},input_versions=[])
        store.db.execute('UPDATE jobs SET state=\'succeeded\',result_json=?,completion_digest=? WHERE id=?',
            (json.dumps({'ingested':[{'assertion_id':fixture.alpha}], 'review':[]}), 'synthetic',job['id']))
        store.db.execute('INSERT INTO extraction_claims VALUES (?,?,?,?,?,?,?,?,?,?)',
            (job['id'],0,fixture.scope,fixture.alpha,1,fixture.shared,1,0,3,'synthetic'))
        data=snapshot(store,fixture.agent,fixture.scope,instance_id=fixture.first)
        self.assertNotIn(fixture.alpha,str(data));self.assertNotIn(fixture.hidden,str(data))
        self.assertNotIn(fixture.private_source,str(data))
        self.assertEqual(data['extraction_funnel']['empty_successful_jobs'],0)
        row=next(row for row in data['extraction_jobs'] if row['job_id']==job['id'])
        self.assertIsNone(row['ingested_count']);self.assertIsNone(row['review_count'])
        self.assertEqual(row['outcome'],'unclassified')
        self.assertNotIn(fixture.alpha, [item['assertion_id'] for item in data['candidate_states']])
