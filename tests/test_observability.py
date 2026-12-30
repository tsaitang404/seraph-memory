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
        coverage = snapshot(self.store,self.agent,self.scope,instance_id=first['id'])['recall_coverage']
        self.assertEqual(coverage['layers']['L2']['denominator'],1)
        self.assertIsNone(coverage['layers']['L3']['value'])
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
        self.assertNotIn(mixed, only_first['l2_candidate_ids'])
        self.assertEqual(only_first['summary']['distinct_l2_candidates'],1)
        self.assertEqual(only_first['recall_coverage']['layers']['L2']['denominator'],1)
        self.assertNotIn(mixed,str(only_first))
        admin_coverage = snapshot(self.store,self.admin,self.scope)['recall_coverage']['layers']['L2']
        self.assertEqual(admin_coverage['denominator'],2)
        self.assertEqual(admin_coverage['numerator'],1)  # Rejected current revision is not recallable.
        self.assertEqual(admin_coverage['excluded'],1)
        self.assertEqual(admin_coverage['excluded_reasons']['review_status'],1)
        self.assertEqual(sum(admin_coverage['excluded_reasons'].values()),admin_coverage['excluded'])
        self.assertEqual(only_first['recall_coverage']['layers']['L2']['excluded_reasons']['review_status'],0)
        self.assertIsNone(snapshot(self.store,self.agent,self.scope,instance_id=first['id'],
                                   start=0,end=self.clock()+1)['recall_coverage']['layers'])
        # A claim attached to the visible source must also hide a mixed ID.
        job = JobQueue(self.store)._enqueue(self.scope,kind='knowledge.extract',
            dedupe_key='mixed-claim',payload={'source_id':source_one,'source_revision':1},input_versions=[])
        self.store.db.execute('''INSERT INTO extraction_claims VALUES (?,?,?,?,?,?,?,?,?,?)''',
            (job['id'],0,self.scope,mixed,1,source_one,1,0,5,'mixed-digest'))
        only_first = snapshot(self.store,self.agent,self.scope,instance_id=first['id'])
        self.assertEqual(next(j for j in only_first['extraction_jobs'] if j['job_id']==job['id'])['candidate_ids'],[])
        self.assertEqual(only_first['summary']['extraction_claim_candidates'],0)
        self.assertNotIn(mixed, str(only_first))
        self.assertIsNone(next(j for j in only_first['extraction_jobs'] if j['job_id']==job['id'])['review_count'])
        all_visible = snapshot(self.store,self.admin,self.scope)
        self.assertIn(mixed, all_visible['l2_candidate_ids'])
        self.assertEqual(all_visible['current_review']['confidence_buckets']['below_0_5'],1, all_visible)
        self.assertEqual(snapshot(self.store,self.worker,self.scope,instance_id=second['id'])['current_review']['cohort_count'],0)
        # Current distribution is independent of the source-event time filter.
        future=snapshot(self.store,self.agent,self.scope,instance_id=first['id'],start=1e9)
        self.assertEqual(future['current_review']['cohort_count'],1)
        self.assertEqual(future['summary']['distinct_source_versions'],0)

    def test_recall_exclusion_source_head_is_counted_once(self):
        first = HermesInstances(self.store).register(self.admin,self.scope,profile_id='stale-source',
            home='/synthetic/stale',principal_id=self.agent.principal_id,operation_id=self.op())
        cache = MemoryCache(self.store)
        cid = cache.create(self.admin,self.scope,name='stale',content='old',
            auto_compress=False,operation_id=self.op())['cache_id']
        self.bind(cid,first,'stale-source')
        source = self.store.db.execute('SELECT source_id FROM memory_caches WHERE id=?',(cid,)).fetchone()[0]
        self.store.create_assertion(self.admin,self.scope,body={'text':'stale candidate'},
            source_id=source,source_revision=1,operation_id=self.op())
        cache.write(self.admin,self.scope,cid,content='new',expected_revision=1,
                    reason='synthetic update',operation_id=self.op())
        row = snapshot(self.store,self.agent,self.scope,instance_id=first['id'])['recall_coverage']['layers']['L2']
        self.assertEqual((row['numerator'],row['denominator'],row['excluded']), (0,1,1))
        self.assertEqual(row['excluded_reasons']['source_unavailable'],1)
        self.assertEqual(sum(row['excluded_reasons'].values()),row['excluded'])

    def test_review_trend_uses_historical_revision_and_complete_instance_visibility(self):
        first = HermesInstances(self.store).register(self.admin,self.scope,profile_id='trend-review-one',
            home='/synthetic/one',principal_id=self.agent.principal_id,operation_id=self.op())
        second = HermesInstances(self.store).register(self.admin,self.scope,profile_id='trend-review-two',
            home='/synthetic/two',principal_id=self.worker.principal_id,operation_id=self.op())
        cache = MemoryCache(self.store)
        one = cache.create(self.admin,self.scope,name='review-one',content='one',
            auto_compress=False,operation_id=self.op())['cache_id']
        two = cache.create(self.admin,self.scope,name='review-two',content='two',
            auto_compress=False,operation_id=self.op())['cache_id']
        self.bind(one,first,'trend-review-one'); self.bind(two,second,'trend-review-two')
        source_one = self.store.db.execute('SELECT source_id FROM memory_caches WHERE id=?',(one,)).fetchone()[0]
        source_two = self.store.db.execute('SELECT source_id FROM memory_caches WHERE id=?',(two,)).fetchone()[0]
        aid = self.store.create_assertion(self.admin,self.scope,body={'text':'visible'},
            source_id=source_one,source_revision=1,operation_id=self.op())['assertion_id']
        mixed = self.store.create_assertion(self.admin,self.scope,body={'text':'mixed'},
            source_id=source_one,source_revision=1,operation_id=self.op())['assertion_id']
        self.store.db.execute('INSERT INTO assertion_evidence VALUES (?,?,?,?,?)',
            (mixed,1,self.scope,source_two,1))
        self.clock.now = 86400 + 20
        KnowledgeReview(self.store).assess(self.admin,self.scope,aid,assertion_revision=1,
            expected_review_revision=0,status='verified',confidence=.8,
            evidence=[{'source_id':source_one,'source_revision':1}],reason='synthetic review',operation_id=self.op())
        self.clock.now = 2*86400 + 20
        self.store.revise_assertion(self.admin,self.scope,aid,body={'text':'new revision'},
            source_id=source_one,source_revision=1,expected_revision=1,
            reason='synthetic revision',operation_id=self.op())
        self.clock.now = 3*86400 + 20
        view = snapshot(self.store,self.agent,self.scope,instance_id=first['id'],start=0,end=3*86400)
        trend = view['review_trend_utc']
        self.assertEqual([p['cohort_count'] for p in trend],[1,1,1])
        self.assertEqual([p['confidence_buckets']['from_0_8_to_1'] for p in trend],[0,1,0])
        self.assertEqual([p['confidence_buckets']['unassessed'] for p in trend],[1,0,1])
        self.assertNotIn(mixed,str(view))
        admin = snapshot(self.store,self.admin,self.scope,start=0,end=3*86400)
        self.assertEqual([p['cohort_count'] for p in admin['review_trend_utc']],[2,2,2])
        self.assertIsNone(snapshot(self.store,self.agent,self.scope,instance_id=first['id'])['review_trend_utc'])
        self.assertEqual(snapshot(self.store,self.agent,self.scope,instance_id=first['id'],
            start=4*86400,end=5*86400)['review_trend_utc'],[])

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

    def test_promotion_cohort_uses_first_l2_time_ever_accepted_ids_and_visible_history(self):
        first = HermesInstances(self.store).register(self.admin,self.scope,profile_id='cohort-one',home='/synthetic/one',
            principal_id=self.agent.principal_id,operation_id=self.op())
        second = HermesInstances(self.store).register(self.admin,self.scope,profile_id='cohort-two',home='/synthetic/two',
            principal_id=self.worker.principal_id,operation_id=self.op())
        cache = MemoryCache(self.store)
        common = cache.create(self.admin,self.scope,name='cohort',content='common',auto_compress=False,operation_id=self.op())['cache_id']
        private = cache.create(self.admin,self.scope,name='other',content='private',auto_compress=False,operation_id=self.op())['cache_id']
        self.bind(common,first,'cohort-one'); self.bind(common,second,'cohort-common-two'); self.bind(private,second,'cohort-private')
        source = self.store.db.execute('SELECT source_id FROM memory_caches WHERE id=?',(common,)).fetchone()[0]
        hidden_source = self.store.db.execute('SELECT source_id FROM memory_caches WHERE id=?',(private,)).fetchone()[0]
        self.clock.now += 20
        born = self.clock()
        ids = [self.store.create_assertion(self.admin,self.scope,body={'text':'candidate '+str(i)},
               source_id=source,source_revision=1,operation_id=self.op())['assertion_id'] for i in range(4)]
        # A shared stable ID with later private evidence is omitted from this
        # instance's history and denominator, not silently counted as pending.
        self.store.db.execute('INSERT INTO assertion_evidence VALUES (?,?,?,?,?)',(ids[3],1,self.scope,hidden_source,1))
        self.clock.now += 7
        for i, aid in enumerate(ids[:2]):
            self.store.accept(self.admin,self.scope,aid,assertion_revision=1,expected_assertion_revision=1,
                expected_acceptance_revision=0,reason='synthetic acceptance',operation_id=self.op())
        self.store.db.execute("INSERT INTO promotion_records VALUES (?,?,?,?,?,'accepted',0,'{}',?)",
            ('synthetic-promotion',self.scope,ids[1],1,1,self.clock()))
        cutoff = self.clock()+1
        self.clock.now += 5
        self.store.accept(self.admin,self.scope,ids[0],assertion_revision=1,expected_assertion_revision=1,
            expected_acceptance_revision=1,status='retracted',reason='synthetic withdrawal',operation_id=self.op())
        current = snapshot(self.store,self.agent,self.scope,instance_id=first['id'],start=born,end=self.clock()+1)
        metric = current['promotion']
        self.assertEqual(metric['denominator'],3)
        self.assertEqual(metric['numerator'],2)
        self.assertEqual(metric['value'],2/3)
        coverage = snapshot(self.store,self.agent,self.scope,instance_id=first['id'])['recall_coverage']
        self.assertEqual(coverage['layers']['L2']['denominator'],3)
        self.assertEqual(coverage['layers']['L3']['denominator'],1)  # Retracted acceptance is absent.
        self.assertEqual(coverage['layers']['L3']['numerator'],0)  # Synthetic automatic record fails native promotion readiness.
        self.assertEqual(coverage['layers']['L3']['excluded_reasons']['other_native_gate'],1)
        self.assertEqual(coverage['layers']['L2']['excluded_reasons']['acceptance_status'],1)
        self.assertEqual(metric['first_promotion_methods'],{'automatic':1,'direct_or_legacy':1})
        self.assertEqual(metric['pending_review'],1)
        self.assertEqual(sorted(x['duration_seconds'] for x in metric['items'] if x['ever_promoted']),[7,7])
        self.assertNotIn(ids[3],str(metric))
        self.assertEqual(current['summary']['source_change_events'],0)  # Sources predate L2 cohort.
        self.assertEqual(snapshot(self.store,self.admin,self.scope,start=born)['promotion']['denominator'],4)
        self.assertEqual(snapshot(self.store,self.agent,self.scope,start=born,end=born+1)['promotion']['numerator'],0)
        self.assertEqual(snapshot(self.store,self.agent,self.scope,start=born,end=cutoff)['promotion']['numerator'],2)
        self.assertIsNone(snapshot(self.store,self.agent,self.scope,start=born+100)['promotion']['value'])
        # Historical cutoffs cannot disclose a stable ID after a later revision
        # links it to evidence private to the other instance.
        later = self.store.create_assertion(self.admin,self.scope,body={'text':'later mixed'},
            source_id=source,source_revision=1,operation_id=self.op())['assertion_id']
        historical_cutoff = self.clock() + 1
        self.clock.now += 2
        self.store.revise_assertion(self.admin,self.scope,later,body={'text':'later private'},
            source_id=hidden_source,source_revision=1,expected_revision=1,
            reason='synthetic private revision',operation_id=self.op())
        old_view = snapshot(self.store,self.agent,self.scope,instance_id=first['id'],
            start=born,end=historical_cutoff)['promotion']
        self.assertNotIn(later,str(old_view))
        self.assertEqual(old_view['denominator'],3)

    def test_projection_results_conflicts_and_retries_use_the_same_instance_fence(self):
        first = HermesInstances(self.store).register(self.admin,self.scope,profile_id='sync-one',home='/synthetic/one',
            principal_id=self.agent.principal_id,operation_id=self.op())
        second = HermesInstances(self.store).register(self.admin,self.scope,profile_id='sync-two',home='/synthetic/two',
            principal_id=self.worker.principal_id,operation_id=self.op())
        cache = MemoryCache(self.store).create(self.admin,self.scope,name='projected',content='visible-source',
            auto_compress=False,operation_id=self.op())['cache_id']
        self.bind(cache,first,'sync-one'); self.bind(cache,second,'sync-two')
        docs = ['doc-sync-one','doc-sync-two']
        # An unbound projection on the shared cache is not owned by either
        # instance; selecting one must not expose its history or metadata.
        self.store.db.execute('''INSERT INTO plugin_documents
            (id,scope_id,plugin_id,profile_id,relative_path,note_id,source_id,revision,cache_id,instance_id)
            SELECT 'doc-sync-unbound',scope_id,plugin_id,profile_id,'unbound.md','note-unbound',
                   source_id,1,cache_id,NULL FROM plugin_documents WHERE id=?''',(docs[0],))
        self.store.db.execute("""INSERT INTO plugin_document_baselines VALUES
            ('doc-sync-unbound',?,1,'PRIVATE_BASE','PRIVATE_LOCAL','PRIVATE_REMOTE','private-blob','conflict',?,?,?)""",
            (self.scope,self.admin.principal_id,self.op(),self.clock()))
        for doc, owner in zip(docs,[first,second]):
            self.store.db.execute("""INSERT INTO plugin_document_baselines VALUES
                (?,?,1,'PRIVATE_BASE','PRIVATE_LOCAL','PRIVATE_REMOTE','private-blob','conflict',?,?,?)""",
                (doc,self.scope,self.admin.principal_id,self.op(),self.clock()))
            job = self.queue._enqueue(self.scope,kind='synthetic-projection',dedupe_key=doc,payload={},input_versions=[])
            self.store.db.execute("UPDATE jobs SET state='failed',attempts=3 WHERE id=?",(job['id'],))
            self.store.db.execute("""INSERT INTO plugin_sync_attempts
                (id,document_id,scope_id,document_revision,configuration_digest,target_content,local_content,
                 remote_content,remote_blob_id,platform_source_revision,principal_id,operation_id,created_at,job_id,instance_id)
                VALUES (?,?,?,1,'digest','SECRET_TARGET','SECRET_LOCAL','SECRET_REMOTE','secret-blob',1,?,?,?,?,?)""",
                ('attempt-'+doc,doc,self.scope,self.admin.principal_id,self.op(),self.clock(),job['id'],owner['id']))
        self.clock.now += 5
        # A reconciled result can succeed while the original exhausted job remains failed.
        self.store.db.execute("INSERT INTO plugin_sync_results VALUES (?,?,'synced',?,?,?)",
            ('attempt-'+docs[0],self.scope,'{"secret":"PRIVATE_RESULT"}',self.admin.principal_id,self.clock()))
        visible = snapshot(self.store,self.agent,self.scope,instance_id=first['id'])['projections']
        self.assertNotIn('doc-sync-unbound',str(visible))
        shared = snapshot(self.store,self.admin,self.scope)['projections']
        self.assertEqual(visible['summary'],{'documents':1,'baseline_events':1,'delivery_attempts':1,
            'synced':1,'failed':0,'pending':0,'conflict_documents':1})
        self.assertEqual(shared['summary']['delivery_attempts'],2)
        self.assertEqual(shared['summary']['failed'],1)
        self.assertEqual(shared['summary']['conflict_documents'],3)
        self.assertEqual(snapshot(self.store,self.worker,self.scope)['projections']['summary']['synced'],0)
        self.assertNotIn('doc-sync-unbound',str(snapshot(self.store,self.agent,self.scope)['projections']))
        serialized = str(visible)
        for hidden in (docs[1],second['id'],'PRIVATE_','SECRET_','secret-blob'):
            self.assertNotIn(hidden,serialized)
        delivery = next(e for e in visible['events'] if e['kind']=='projection_delivery')
        self.assertEqual(delivery['operation_instance_id'],first['id'])
        self.assertEqual(delivery['job_state'],'failed')
        period = snapshot(self.store,self.agent,self.scope,start=self.clock()-1,end=self.clock()+1)['projections']
        self.assertEqual(period['summary']['delivery_attempts'],1)
        self.assertEqual(period['summary']['baseline_events'],0)
        self.assertEqual(period['summary']['conflict_documents'],0)

    def test_upgrade_preserves_and_shows_only_observed_future_attempts(self):
        from contextlib import closing
        from seraph_platform import PlatformStore
        from test_schema_fixture import without_extraction_event_schema
        instance = HermesInstances(self.store).register(self.admin,self.scope,profile_id='old',home='/synthetic/old',
            principal_id=self.agent.principal_id,operation_id=self.op())
        cache = MemoryCache(self.store).create(self.admin,self.scope,name='old',content='x',
            auto_compress=False,operation_id=self.op())['cache_id']
        self.bind(cache,instance,'old')
        source = self.store.db.execute('SELECT source_id FROM memory_caches WHERE id=?',(cache,)).fetchone()[0]
        # Build an empty predecessor event schema before the historical job exists.
        without_extraction_event_schema(self.store.db)
        self.store.db.execute("UPDATE platform_meta SET value='100' WHERE key='schema_version'")
        with patch.object(JobQueue,'_input_current',return_value=True):
            job = self.queue.enqueue(self.admin,self.scope,kind='knowledge.extract',dedupe_key='old',
                payload={'source_id':source,'source_revision':1},input_versions=[])
            self.queue.claim(self.worker,self.scope,job_id=job['id'])
            self.queue.retry(self.worker,self.scope,job['id'],1,error_code='OLD_FAILURE',retryable=False)
        with closing(PlatformStore(self.store.path,clock=self.clock)) as upgraded:
            before = snapshot(upgraded,self.agent,self.scope)['extraction_jobs'][0]
            self.assertIsNone(before['attempt_history'])
            self.assertFalse(before['attempt_history_available'])
            self.assertFalse(before['attempt_history_complete'])
            upgraded.db.execute("UPDATE jobs SET state='queued',updated_at=? WHERE id=?",(self.clock(),job['id']))
            queue = JobQueue(upgraded)
            self.clock.now += 10  # Retry backoff is retained by the historical job.
            with patch.object(JobQueue,'_input_current',return_value=True):
                attempt = queue.claim(self.worker,self.scope,job_id=job['id'])
                self.clock.now += 4
                queue.complete(self.worker,self.scope,job['id'],attempt['fencing_token'],result={'ingested':[],'review':[]})
            current = snapshot(upgraded,self.agent,self.scope)['extraction_jobs'][0]
        self.assertTrue(current['attempt_history_available'])
        self.assertFalse(current['attempt_history_complete'])
        self.assertEqual([e['event'] for e in current['attempt_history']],['queued','claim','succeeded'])
        self.assertEqual(current['attempt_history'][-1]['duration_seconds'],4)
        self.assertEqual(current['attempts_total'],2)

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

    def test_graph_events_are_deduplicated_time_bounded_and_instance_fenced(self):
        first = HermesInstances(self.store).register(self.admin,self.scope,profile_id='graph-one',
            home='/synthetic/one',principal_id=self.agent.principal_id,operation_id=self.op())
        second = HermesInstances(self.store).register(self.admin,self.scope,profile_id='graph-two',
            home='/synthetic/two',principal_id=self.worker.principal_id,operation_id=self.op())
        cache = MemoryCache(self.store)
        common = cache.create(self.admin,self.scope,name='graph-common',content='common',
            auto_compress=False,operation_id=self.op())['cache_id']
        secret = cache.create(self.admin,self.scope,name='graph-secret',content='secret',
            auto_compress=False,operation_id=self.op())['cache_id']
        self.bind(common,first,'graph-first'); self.bind(common,second,'graph-shared')
        self.bind(secret,second,'graph-secret')
        source = self.store.db.execute('SELECT source_id FROM memory_caches WHERE id=?',(common,)).fetchone()[0]
        private_source = self.store.db.execute('SELECT source_id FROM memory_caches WHERE id=?',(secret,)).fetchone()[0]
        a = self.store.create_entity(self.admin,self.scope,namespace='test',external_key='graph-a',
            type_key='host',name='A',operation_id=self.op())['entity_id']
        b = self.store.create_entity(self.admin,self.scope,namespace='test',external_key='graph-b',
            type_key='service',name='B',operation_id=self.op())['entity_id']
        body = {'kind':'fact','text':'synthetic graph relation','subject_id':a,
                'predicate':'runs','object_entity_id':b}
        relation = self.store.create_assertion(self.admin,self.scope,body=body,
            source_id=source,source_revision=1,operation_id=self.op())['assertion_id']
        mixed = self.store.create_assertion(self.admin,self.scope,body=dict(body,text='mixed graph relation',predicate='serves'),
            source_id=source,source_revision=1,operation_id=self.op())['assertion_id']
        self.store.db.execute('INSERT INTO assertion_evidence VALUES (?,?,?,?,?)',
            (mixed,1,self.scope,private_source,1))
        initial_at = self.clock()
        self.clock.now += 10
        self.store.revise_entity(self.admin,self.scope,a,name='A2',description='updated',
            expected_revision=1,reason='synthetic',operation_id=self.op())
        self.store.revise_assertion(self.admin,self.scope,relation,body=dict(body,text='updated relation'),
            source_id=source,source_revision=1,expected_revision=1,reason='synthetic',operation_id=self.op())
        self.store.accept(self.admin,self.scope,relation,assertion_revision=2,expected_assertion_revision=2,
            expected_acceptance_revision=0,reason='synthetic',operation_id=self.op())
        result = snapshot(self.store,self.agent,self.scope,instance_id=first['id'])['graph_changes']
        self.assertEqual([(e['kind'],e['change']) for e in result['events']],
            [('entity_revision','added'),('entity_revision','added'),('relation_revision','added'),
             ('entity_revision','updated'),('relation_acceptance','accepted'),('relation_revision','updated')])
        self.assertNotIn(mixed,str(result)); self.assertNotIn(secret,str(result))
        self.assertEqual(len(snapshot(self.store,self.admin,self.scope)['graph_changes']['events']),7)
        later = snapshot(self.store,self.agent,self.scope,instance_id=first['id'],
                         start=initial_at+10,end=initial_at+11)['graph_changes']
        self.assertEqual(len(later['events']),3)
        self.assertEqual(len(snapshot(self.store,self.agent,self.scope,instance_id=first['id'],
                         start=initial_at+11,end=initial_at+12)['graph_changes']['events']),0)
        self.assertEqual(snapshot(self.store,self.worker,self.scope,instance_id=second['id'])
                         ['graph_changes']['event_counts'],snapshot(self.store,self.admin,self.scope)
                         ['graph_changes']['event_counts'])
