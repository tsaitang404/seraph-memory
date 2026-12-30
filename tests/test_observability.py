"""Synthetic scope and instance boundary checks for L1/L2 observability."""
from test_platform_core import PlatformCase
from seraph_platform import HermesInstances, PlatformError
from seraph_platform.cache import MemoryCache
from seraph_platform.observability import snapshot
from seraph_platform.queue import JobQueue
from seraph_platform.review import KnowledgeReview
from unittest.mock import patch


class ObservabilityTests(PlatformCase):
    def bind(self, cache_id, instance, suffix):
        source_id = self.store.db.execute('SELECT source_id FROM memory_caches WHERE id=?', (cache_id,)).fetchone()[0]
        self.store.db.execute('''INSERT INTO plugin_documents
            (id,scope_id,plugin_id,profile_id,relative_path,note_id,source_id,revision,cache_id,instance_id)
            VALUES (?,?,?,?,?,?,?,1,?,?)''',
            ('doc-'+suffix,self.scope,'hermes',instance['profile_id'],'memory-'+suffix+'.md','note-'+suffix,source_id,cache_id,instance['id']))

    def test_two_instances_shared_candidate_and_private_scope(self):
        first = HermesInstances(self.store).register(self.admin,self.scope,profile_id='first',home='/synthetic/first',
            principal_id=self.agent.principal_id,operation_id=self.op())
        second = HermesInstances(self.store).register(self.admin,self.scope,profile_id='second',home='/synthetic/second',
            principal_id=self.worker.principal_id,operation_id=self.op())
        cache = MemoryCache(self.store)
        common = cache.create(self.admin,self.scope,name='shared.md',content='first',auto_compress=False,operation_id=self.op())['cache_id']
        own = cache.create(self.admin,self.scope,name='second.md',content='other',auto_compress=False,operation_id=self.op())['cache_id']
        unbound = cache.create(self.admin,self.scope,name='unbound.md',content='alone',auto_compress=False,operation_id=self.op())['cache_id']
        self.bind(common,first,'first');self.bind(common,second,'common-second');self.bind(own,second,'second')
        cache.write(self.admin,self.scope,common,content='first update',expected_revision=1,reason='fixture',operation_id=self.op())
        cache.configure(self.admin,self.scope,common,capacity_chars=8001,auto_compress=False,
            compress_at=.8,compression_mode='abstractive',expected_revision=2,reason='policy',operation_id=self.op())
        source = self.store.db.execute('SELECT source_id FROM memory_caches WHERE id=?',(common,)).fetchone()[0]
        candidate = self.store.create_assertion(self.admin,self.scope,body={'text':'Synthetic common candidate'},
            source_id=source,source_revision=2,operation_id=self.op())
        # Two model runs for one visible source revision: the stable candidate
        # must not be multiplied by jobs or by two current instance bindings.
        for index in range(2):
            job = JobQueue(self.store)._enqueue(self.scope,kind='knowledge.extract',
                dedupe_key='synthetic-extract-'+str(index),
                payload={'source_id':source,'source_revision':2},input_versions=[])
            self.store.db.execute('''UPDATE jobs SET state='succeeded',attempts=?,
                result_json='{"ingested":[{}],"review":[]}' WHERE id=?''',(index+1,job['id']))
            self.store.db.execute('''INSERT INTO extraction_claims VALUES (?,?,?,?,?,?,?,?,?,?)''',
                (job['id'],0,self.scope,candidate['assertion_id'],1,source,2,0,5,'synthetic-digest'))
        own_source = self.store.db.execute('SELECT source_id FROM memory_caches WHERE id=?',(own,)).fetchone()[0]
        hidden_job = JobQueue(self.store)._enqueue(self.scope,kind='knowledge.extract',
            dedupe_key='synthetic-private-instance',payload={'source_id':own_source,'source_revision':1},input_versions=[])
        secret = MemoryCache(self.store).create(self.admin,self.private,name='private.md',content='SECRET_BODY',
            auto_compress=False,operation_id=self.op())['cache_id']
        a=snapshot(self.store,self.agent,self.scope,instance_id=first['id'])
        b=snapshot(self.store,self.worker,self.scope,instance_id=second['id'])
        shared=snapshot(self.store,self.admin,self.scope)
        self.assertEqual(a['summary'],{'l1_files':1,'source_change_events':2,'distinct_source_versions':2,
            'distinct_l2_candidates':1,'extraction_jobs':2,'extraction_claim_candidates':1})
        self.assertEqual(sorted(j['attempts_total'] for j in a['extraction_jobs']),[1,2])
        self.assertEqual({j['candidate_ids'][0] for j in a['extraction_jobs']},{candidate['assertion_id']})
        self.assertEqual([j['attempt_history_available'] for j in a['extraction_jobs']],[True,True])
        self.assertEqual(b['summary']['source_change_events'],3)
        self.assertEqual(shared['summary']['source_change_events'],4)
        self.assertEqual(shared['summary']['distinct_l2_candidates'],1)
        agent_scope=snapshot(self.store,self.agent,self.scope)
        self.assertEqual(agent_scope['summary']['l1_files'],2)  # common and unbound only
        self.assertEqual(agent_scope['available_instances'],[first['id']])
        self.assertEqual(set(shared['available_instances']),{first['id'],second['id']})
        self.assertNotIn(own,str(agent_scope))
        self.assertNotIn(hidden_job['id'],str(agent_scope))
        self.assertNotIn(second['id'],str(agent_scope))
        self.assertEqual(b['summary']['extraction_jobs'],3)
        self.assertEqual(shared['summary']['extraction_jobs'],3)
        self.assertEqual(len(a['l2_candidate_ids']),1)
        self.assertEqual([x['delta_characters'] for x in a['source_changes']],[5,7])
        self.assertEqual(shared['files'][next(i for i,x in enumerate(shared['files']) if x['cache_id']==unbound)]['attribution'],'unattributed')
        self.assertNotIn(secret,str(shared));self.assertNotIn('SECRET_BODY',str(shared))
        self.assertNotIn('first update',str(a))
        with self.assertRaises(PlatformError):snapshot(self.store,self.agent,self.scope,instance_id=second['id'])
        with self.assertRaises(PlatformError):snapshot(self.store,self.agent,self.private)
        self.assertEqual(snapshot(self.store,self.agent,self.scope,instance_id=first['id'],start=1e9)['summary']['source_change_events'],0)
        self.assertEqual(snapshot(self.store,self.admin,self.scope,instance_id=first['id'])['files'][0]['current_cache_revision'],3)

    def test_utc_trend_and_prior_period_share_instance_visibility(self):
        first = HermesInstances(self.store).register(self.admin,self.scope,profile_id='first',home='/synthetic/first',
            principal_id=self.agent.principal_id,operation_id=self.op())
        second = HermesInstances(self.store).register(self.admin,self.scope,profile_id='second',home='/synthetic/second',
            principal_id=self.worker.principal_id,operation_id=self.op())
        cache = MemoryCache(self.store)
        common = cache.create(self.admin,self.scope,name='common',content='a',auto_compress=False,operation_id=self.op())['cache_id']
        hidden = cache.create(self.admin,self.scope,name='hidden',content='b',auto_compress=False,operation_id=self.op())['cache_id']
        self.bind(common,first,'trend-first'); self.bind(common,second,'trend-second')
        self.bind(hidden,second,'trend-hidden')
        self.clock.now = 86400.0
        cache.write(self.admin,self.scope,common,content='abc',expected_revision=1,reason='fixture',operation_id=self.op())
        cache.write(self.admin,self.scope,hidden,content='bc',expected_revision=1,reason='fixture',operation_id=self.op())
        self.clock.now = 172800.0
        cache.write(self.admin,self.scope,common,content='abcd',expected_revision=2,reason='fixture',operation_id=self.op())
        one = snapshot(self.store,self.agent,self.scope,instance_id=first['id'],start=86400,end=172800)
        self.assertEqual(one['source_trend_utc'],[{'day_utc':'1970-01-02','file_events':1,'distinct_source_versions':1}])
        self.assertEqual(one['source_period_comparison']['previous_file_events'],1)
        self.assertEqual(one['source_period_comparison']['file_event_count_delta'],0)
        self.assertEqual(one['summary']['source_change_events'],1)
        self.assertNotIn(hidden,str(one))
        self.assertEqual(snapshot(self.store,self.admin,self.scope,start=86400,end=172800)['source_period_comparison']['file_event_count_delta'],0)
        self.assertEqual(snapshot(self.store,self.worker,self.scope,instance_id=second['id'],start=86400,end=172800)['source_trend_utc'][0]['file_events'],2)
        self.assertIsNone(snapshot(self.store,self.agent,self.scope,instance_id=first['id'])['source_period_comparison'])
        with self.assertRaises(PlatformError):
            snapshot(self.store,self.agent,self.scope,instance_id=first['id'],start=0,end=367*86400)

    def test_current_review_requires_complete_visible_evidence_and_current_revision(self):
        first = HermesInstances(self.store).register(self.admin,self.scope,profile_id='first',home='/synthetic/first',
            principal_id=self.agent.principal_id,operation_id=self.op())
        second = HermesInstances(self.store).register(self.admin,self.scope,profile_id='second',home='/synthetic/second',
            principal_id=self.worker.principal_id,operation_id=self.op())
        cache = MemoryCache(self.store)
        one = cache.create(self.admin,self.scope,name='one.md',content='one',auto_compress=False,operation_id=self.op())['cache_id']
        two = cache.create(self.admin,self.scope,name='two.md',content='two',auto_compress=False,operation_id=self.op())['cache_id']
        self.bind(one,first,'one'); self.bind(two,second,'two')
        source_one = self.store.db.execute('SELECT source_id FROM memory_caches WHERE id=?',(one,)).fetchone()[0]
        source_two = self.store.db.execute('SELECT source_id FROM memory_caches WHERE id=?',(two,)).fetchone()[0]
        original = self.store.create_assertion(self.admin,self.scope,body={'text':'shared synthetic candidate'},
            source_id=source_one,source_revision=1,operation_id=self.op())
        aid = original['assertion_id']
        review = KnowledgeReview(self.store)
        review.assess(self.admin,self.scope,aid,assertion_revision=1,expected_review_revision=0,
            status='verified',confidence=.8,evidence=[{'source_id':source_one,'source_revision':1}],
            reason='synthetic review',operation_id=self.op())
        initial = snapshot(self.store,self.agent,self.scope,instance_id=first['id'])['current_review']
        self.assertEqual(initial['cohort_count'],1)
        self.assertEqual(initial['confidence_buckets']['from_0_8_to_1'],1)
        self.assertEqual(initial['status_counts'],{'verified':1})
        # A new version has no assessment even if an older version was reviewed.
        self.store.revise_assertion(self.admin,self.scope,aid,body={'text':'revised synthetic candidate'},
            source_id=source_one,source_revision=1,expected_revision=1,reason='synthetic revision',operation_id=self.op())
        current = snapshot(self.store,self.agent,self.scope,instance_id=first['id'])['current_review']
        self.assertEqual(current['confidence_buckets']['unassessed'],1)
        self.assertEqual(current['status_counts'],{'unassessed':1})
        # A second current candidate has evidence from both instance sources.
        # The first instance may see its ID but not its review distribution.
        mixed = self.store.create_assertion(self.admin,self.scope,body={'text':'mixed synthetic candidate'},
            source_id=source_one,source_revision=1,operation_id=self.op())['assertion_id']
        self.store.db.execute('''INSERT INTO assertion_evidence
            (assertion_id,assertion_revision,scope_id,source_id,source_revision) VALUES (?,?,?,?,?)''',
            (mixed,1,self.scope,source_two,1))
        review.assess(self.admin,self.scope,mixed,assertion_revision=1,expected_review_revision=0,
            status='rejected',confidence=.2,evidence=[{'source_id':source_one,'source_revision':1},
                {'source_id':source_two,'source_revision':1}],reason='synthetic mixed review',operation_id=self.op())
        self.assertEqual(review.get(self.admin,self.scope,mixed)['status'],'rejected')
        only_first = snapshot(self.store,self.agent,self.scope,instance_id=first['id'])
        self.assertEqual(only_first['current_review']['cohort_count'],1)
        self.assertEqual(only_first['current_review']['confidence_buckets']['below_0_5'],0)
        all_visible = snapshot(self.store,self.admin,self.scope)
        self.assertEqual(all_visible['current_review']['confidence_buckets']['below_0_5'],1, all_visible)
        self.assertEqual(snapshot(self.store,self.worker,self.scope,instance_id=second['id'])['current_review']['cohort_count'],0)
        self.assertEqual(snapshot(self.store,self.agent,self.scope,instance_id=first['id'],start=1e9)['current_review']['cohort_count'],0)

    def test_extraction_attempt_events_are_scoped_and_retries_have_independent_durations(self):
        first = HermesInstances(self.store).register(self.admin,self.scope,profile_id='first',home='/synthetic/first',
            principal_id=self.agent.principal_id,operation_id=self.op())
        second = HermesInstances(self.store).register(self.admin,self.scope,profile_id='second',home='/synthetic/second',
            principal_id=self.worker.principal_id,operation_id=self.op())
        cache = MemoryCache(self.store)
        visible = cache.create(self.admin,self.scope,name='visible',content='a',auto_compress=False,operation_id=self.op())['cache_id']
        hidden = cache.create(self.admin,self.scope,name='hidden',content='b',auto_compress=False,operation_id=self.op())['cache_id']
        self.bind(visible,first,'event-visible'); self.bind(hidden,second,'event-hidden')
        source = self.store.db.execute('SELECT source_id FROM memory_caches WHERE id=?',(visible,)).fetchone()[0]
        hidden_source = self.store.db.execute('SELECT source_id FROM memory_caches WHERE id=?',(hidden,)).fetchone()[0]
        # Isolate the queue transition protocol from extraction's model configuration.
        with patch.object(JobQueue,'_input_current',return_value=True):
            job = self.queue.enqueue(self.admin,self.scope,kind='knowledge.extract',dedupe_key='visible-events',
                payload={'source_id':source,'source_revision':1},input_versions=[])
            private = self.queue.enqueue(self.admin,self.scope,kind='knowledge.extract',dedupe_key='hidden-events',
                payload={'source_id':hidden_source,'source_revision':1},input_versions=[])
            first_attempt = self.queue.claim(self.worker,self.scope,job_id=job['id'])
            self.clock.now += 3
            self.queue.heartbeat(self.worker,self.scope,job['id'],first_attempt['fencing_token'])
            self.clock.now += 2
            self.queue.retry(self.worker,self.scope,job['id'],first_attempt['fencing_token'],error_code='SYNTHETIC_FAILURE')
            self.clock.now += 5
            second_attempt = self.queue.claim(self.worker,self.scope,job_id=job['id'])
            self.clock.now += 7
            self.queue.complete(self.worker,self.scope,job['id'],second_attempt['fencing_token'],result={'ingested':[],'review':[]})
            self.queue.complete(self.worker,self.scope,job['id'],second_attempt['fencing_token'],result={'ingested':[],'review':[]})
        result = snapshot(self.store,self.agent,self.scope,instance_id=first['id'])
        self.assertNotIn(private['id'],str(result))
        history = result['extraction_jobs'][0]['attempt_history']
        self.assertEqual([event['event'] for event in history],['created','claim','retry_wait','claim','succeeded'])
        self.assertEqual([event.get('duration_seconds') for event in history],[None,None,5,None,7])
        self.assertEqual(history[2]['error_code'],'SYNTHETIC_FAILURE')
        self.assertEqual(result['extraction_jobs'][0]['attempts_total'],2)
        self.assertEqual(len(self.store.db.execute('SELECT * FROM extraction_job_events WHERE job_id=?',(job['id'],)).fetchall()),5)
        with self.assertRaisesRegex(Exception,'immutable record'):
            self.store.db.execute('DELETE FROM extraction_job_events WHERE job_id=?',(job['id'],))

    def test_expired_lease_reclaim_does_not_invent_end_or_duration(self):
        instance = HermesInstances(self.store).register(self.admin,self.scope,profile_id='reclaim',home='/synthetic/reclaim',
            principal_id=self.agent.principal_id,operation_id=self.op())
        cache = MemoryCache(self.store).create(self.admin,self.scope,name='reclaim',content='x',
            auto_compress=False,operation_id=self.op())['cache_id']
        self.bind(cache,instance,'reclaim')
        source = self.store.db.execute('SELECT source_id FROM memory_caches WHERE id=?',(cache,)).fetchone()[0]
        with patch.object(JobQueue,'_input_current',return_value=True):
            job = self.queue.enqueue(self.admin,self.scope,kind='knowledge.extract',dedupe_key='reclaim',
                payload={'source_id':source,'source_revision':1},input_versions=[])
            self.queue.claim(self.worker,self.scope,job_id=job['id'],lease_seconds=5)
            self.clock.now += 6
            second = self.queue.claim(self.worker,self.scope,job_id=job['id'],lease_seconds=5)
            self.clock.now += 2
            self.queue.complete(self.worker,self.scope,job['id'],second['fencing_token'],result={'ingested':[],'review':[]})
        history = snapshot(self.store,self.agent,self.scope,instance_id=instance['id'])['extraction_jobs'][0]['attempt_history']
        self.assertEqual([e['event'] for e in history],['created','claim','claim','succeeded'])
        self.assertFalse(history[1]['end_observed'])
        self.assertTrue(history[2]['end_observed'])
        self.assertEqual(history[3]['duration_seconds'],2)
