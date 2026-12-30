"""Synthetic scope and instance boundary checks for L1/L2 observability."""
from test_platform_core import PlatformCase
from seraph_platform import HermesInstances, PlatformError
from seraph_platform.cache import MemoryCache
from seraph_platform.observability import snapshot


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
        self.store.create_assertion(self.admin,self.scope,body={'text':'Synthetic common candidate'},
            source_id=source,source_revision=2,operation_id=self.op())
        secret = MemoryCache(self.store).create(self.admin,self.private,name='private.md',content='SECRET_BODY',
            auto_compress=False,operation_id=self.op())['cache_id']
        a=snapshot(self.store,self.agent,self.scope,instance_id=first['id'])
        b=snapshot(self.store,self.worker,self.scope,instance_id=second['id'])
        shared=snapshot(self.store,self.admin,self.scope)
        self.assertEqual(a['summary'],{'l1_files':1,'source_change_events':2,'distinct_source_versions':2,'distinct_l2_candidates':1})
        self.assertEqual(b['summary']['source_change_events'],3)
        self.assertEqual(shared['summary']['source_change_events'],4)
        self.assertEqual(shared['summary']['distinct_l2_candidates'],1)
        agent_scope=snapshot(self.store,self.agent,self.scope)
        self.assertEqual(agent_scope['summary']['l1_files'],2)  # common and unbound only
        self.assertNotIn(own,str(agent_scope))
        self.assertNotIn(second['id'],str(agent_scope))
        self.assertEqual(len(a['l2_candidate_ids']),1)
        self.assertEqual([x['delta_characters'] for x in a['source_changes']],[5,7])
        self.assertEqual(shared['files'][next(i for i,x in enumerate(shared['files']) if x['cache_id']==unbound)]['attribution'],'unattributed')
        self.assertNotIn(secret,str(shared));self.assertNotIn('SECRET_BODY',str(shared))
        self.assertNotIn('first update',str(a))
        with self.assertRaises(PlatformError):snapshot(self.store,self.agent,self.scope,instance_id=second['id'])
        with self.assertRaises(PlatformError):snapshot(self.store,self.agent,self.private)
        self.assertEqual(snapshot(self.store,self.agent,self.scope,instance_id=first['id'],start=1e9)['summary']['source_change_events'],0)
        self.assertEqual(snapshot(self.store,self.admin,self.scope,instance_id=first['id'])['files'][0]['current_cache_revision'],3)
