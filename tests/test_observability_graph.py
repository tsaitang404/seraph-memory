"""Retained graph stock/difference: two-instance metadata-only acceptance tests."""
from test_platform_core import PlatformCase
from seraph_platform import HermesInstances
from seraph_platform.cache import MemoryCache
from seraph_platform.entity_redirects import EntityRedirects
from seraph_platform.observability import snapshot
from unittest.mock import patch


class GraphObservabilityTests(PlatformCase):
    def setUp(self):
        super().setUp()
        self.first = self.instance('first', self.agent)
        self.second = self.instance('second', self.worker)
        self.common = self.cache('common', [self.first, self.second])
        self.secret = self.cache('private', [self.second])
        self.a, self.b, self.c, self.hidden = [self.entity(external_key=key)['entity_id']
                                              for key in ('A', 'B', 'C', 'HIDDEN')]
        self.body = dict(kind='fact', text='SYNTHETIC GRAPH BODY', subject_id=self.a,
                         predicate='runs', object_entity_id=self.b)
        self.aid = self.relation(self.body, self.common)
        self.private = self.relation(dict(self.body, predicate='PRIVATE', object_entity_id=self.hidden), self.secret)
        self.initial = self.clock()

    def instance(self, name, owner):
        return HermesInstances(self.store).register(self.admin, self.scope, profile_id=name,
            home='/synthetic/'+name, principal_id=owner.principal_id, operation_id=self.op())

    def cache(self, name, instances):
        cid = MemoryCache(self.store).create(self.admin, self.scope, name=name, content='synthetic '+name,
            auto_compress=False, operation_id=self.op())['cache_id']
        sid = self.store.db.execute('SELECT source_id FROM memory_caches WHERE id=?', (cid,)).fetchone()[0]
        for instance in instances:
            self.store.db.execute('''INSERT INTO plugin_documents
                (id,scope_id,plugin_id,profile_id,relative_path,note_id,source_id,revision,cache_id,instance_id)
                VALUES (?,?,?,?,?,?,?,1,?,?)''',
                (self.op(), self.scope, 'hermes', instance['profile_id'], name+'.md', self.op(), sid, cid, instance['id']))
        return sid

    def relation(self, body, source):
        return self.store.create_assertion(self.admin, self.scope, body=body,
            source_id=source, source_revision=1, operation_id=self.op())['assertion_id']

    def read(self, **kw):
        return snapshot(self.store, self.agent, self.scope, instance_id=self.first['id'], **kw)['graph_changes']

    def accept(self, revision, status='accepted', previous=0):
        return self.store.accept(self.admin, self.scope, self.aid, assertion_revision=revision,
            expected_assertion_revision=revision, expected_acceptance_revision=previous,
            status=status, reason='synthetic', operation_id=self.op())

    def revise(self, revision, body):
        return self.store.revise_assertion(self.admin, self.scope, self.aid, body=body,
            source_id=self.common, source_revision=1, expected_revision=revision,
            reason='synthetic', operation_id=self.op())

    def test_snapshots_count_shared_ids_once_and_separate_accepted_version(self):
        self.accept(1)
        self.clock.now += 10
        self.revise(1, dict(self.body, predicate='serves', object_entity_id=self.c))
        self.store.retype_entity(self.admin, self.scope, self.a, type_key='service', expected_revision=1,
                                reason='synthetic', operation_id=self.op())
        graph = self.read(start=self.initial+1, end=self.clock()+1)
        left, right = graph['snapshots']['start']['layers'], graph['snapshots']['end']['layers']
        self.assertEqual((left['L2']['node_count'], left['L2']['edge_count']), (2, 1))
        self.assertEqual(right['L2']['edges'][0]['object_entity_id'], self.c)
        self.assertEqual(right['L3']['edges'][0]['object_entity_id'], self.b)
        self.assertEqual(right['L3']['edges'][0]['revision'], 1)
        self.assertEqual(right['L2']['node_type_counts'], [{'type':'host','count':1}, {'type':'service','count':1}])
        delta = graph['difference']['L2']
        self.assertEqual([item['id'] for item in delta['nodes']['removed']], [self.b])
        self.assertEqual([item['id'] for item in delta['nodes']['added']], [self.c])
        self.assertEqual([item['id'] for item in delta['nodes']['updated']], [self.a])
        self.assertEqual(delta['edges']['updated'][0]['id'], self.aid)
        self.assertEqual(delta['nodes']['net'], 0)
        self.assertIn(dict(kind='entity_revision', layer=None, type='service', change='updated', count=1),
                      graph['type_event_counts'])
        self.assertNotIn(self.private, str(graph)); self.assertNotIn(self.hidden, str(graph))
        self.assertNotIn('SYNTHETIC GRAPH BODY', str(graph))
        shared = snapshot(self.store, self.admin, self.scope)['graph_changes']
        self.assertEqual(shared['snapshots']['end']['layers']['L2']['edge_count'], 2)
        self.assertEqual(graph['snapshots']['end']['layers']['L2']['edge_count'], 1)
        # No period means current stock, but no invented starting inventory.
        self.assertIsNone(self.read()['difference'])
        self.assertIsNone(self.read()['snapshots']['start'])

    def test_half_open_boundaries_removal_retraction_and_no_future_projection(self):
        self.accept(1)
        self.clock.now += 10
        self.accept(1, 'retracted', previous=1)
        self.revise(1, {'kind':'fact', 'text':'now only an observation'})
        end = self.clock()
        before = self.read(start=self.initial, end=end)
        self.assertEqual(before['snapshots']['end']['layers']['L3']['edge_count'], 1)
        self.assertEqual(before['snapshots']['start']['layers']['L2']['edge_count'], 0)
        self.assertEqual(before['difference']['L3']['edges']['net'], 1)
        after = self.read(start=end, end=end+1)
        for layer in ('L2', 'L3'):
            self.assertEqual(after['snapshots']['end']['layers'][layer]['node_count'], 0)
            self.assertEqual(after['difference'][layer]['edges']['net'], -1)
            self.assertEqual([item['id'] for item in after['difference'][layer]['edges']['removed']], [self.aid])
        self.assertIn(dict(kind='relation_revision', change='removed', count=1), after['event_counts'])
        self.assertIn(dict(kind='relation_acceptance', change='retracted', count=1), after['event_counts'])
        future = self.read(start=end+10, end=end+20)
        self.assertEqual(future['events'], [])
        self.assertIsNone(future['difference'])
        self.assertEqual(future['snapshots']['end']['as_of'], end)
        self.assertFalse(future['snapshots']['end']['exclusive'])

    def test_hidden_mixed_candidates_do_not_consume_graph_quota(self):
        # The selected source touches many candidates, each with additional
        # private evidence. None belongs to this instance's visible population.
        for number in range(500):
            aid=self.relation({'text':'synthetic mixed '+str(number)},self.common)
            self.store.db.execute('INSERT INTO assertion_evidence VALUES (?,?,?,?,?)',
                (aid,1,self.scope,self.secret,1))
        graph=self.read()
        self.assertEqual(graph['snapshots']['end']['layers']['L2']['edge_count'],1)
        self.assertEqual([row['id'] for row in graph['snapshots']['end']['layers']['L2']['edges']],[self.aid])

    def test_candidate_budget_counts_only_wholly_visible_existing_ids(self):
        from seraph_platform.observability_quality import visible_candidate_ids
        population={self.aid,self.private}|{'synthetic-unavailable-'+str(i) for i in range(5001)}
        self.assertEqual(visible_candidate_ids(self.store,self.scope,population,{(self.common,1)}),{self.aid})

    def test_retraction_removes_l2_structure_without_rewriting_retained_body(self):
        self.accept(1)
        self.clock.now += 10
        self.accept(1, 'retracted', previous=1)
        graph = self.read(start=self.initial+1, end=self.clock()+1)
        for layer in ('L2', 'L3'):
            self.assertEqual(graph['snapshots']['end']['layers'][layer]['edge_count'], 0)
            self.assertEqual(graph['difference'][layer]['edges']['net'], -1)
        self.assertEqual(self.store.get_assertion(self.admin, self.scope, self.aid)['revision'], 1)

    def redirect(self, source, target, previous=0):
        with self.store.transaction():
            return EntityRedirects(self.store)._append_in_transaction(self.admin, self.scope,
                source_id=source, target_id=target, state='active' if target else 'released',
                expected_redirect_revision=previous, expected_source_revision=1,
                expected_target_revision=1 if target else None, reason='synthetic', operation_id=self.op())

    def test_redirect_events_require_both_endpoints_visible_and_preserve_original_ids(self):
        self.clock.now += 10
        self.redirect(self.a, self.b)
        self.clock.now += 10
        self.redirect(self.a, None, previous=1)
        self.redirect(self.b, self.hidden)
        graph = self.read(start=self.initial+1, end=self.clock()+1)
        redirects = [row for row in graph['events'] if row['kind'] == 'entity_redirect']
        self.assertEqual([row['change'] for row in redirects], ['active', 'released'])
        self.assertEqual([row['target_id'] for row in redirects], [self.b, self.b])
        self.assertNotIn(self.hidden, str(graph))
        self.assertEqual(graph['snapshots']['end']['layers']['L2']['edges'][0]['object_entity_id'], self.b)
        self.assertEqual(graph['difference']['L2']['edges']['net'], 0)
        self.assertEqual(graph['difference']['L2']['edges']['updated'], [])
        shared = snapshot(self.store, self.admin, self.scope)['graph_changes']
        self.assertEqual(len([row for row in shared['events'] if row['kind'] == 'entity_redirect']), 3)

    def test_native_graph_privacy_and_history_budget_fail_closed(self):
        protected = self.relation(dict(self.body, predicate='has_token', text='token=sk-'+('x'*40)), self.common)
        graph = self.read()
        self.assertNotIn(protected, str(graph))
        self.assertNotIn('sk-', str(graph))
        with patch('seraph_platform.observability_graph.MAX_REVISIONS', 1):
            self.clock.now += 1
            self.revise(1, dict(self.body, predicate='new'))
            self.assertEqual(self.read(), {'unavailable':'too_much_graph_history'})
