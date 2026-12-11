"""Synthetic end-to-end reads retain revision meaning across identity changes."""
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch
from seraph_platform import PlatformError
from seraph_platform.core import digest
from seraph_platform.assertion_interpretation import AssertionInterpretation
from seraph_platform.entity_redirects import EntityRedirects
from seraph_platform.retrieval import Retrieval
from seraph_platform.knowledge_views import KnowledgeViews
from seraph_platform.promotion_conflicts import PromotionConflicts
from seraph_platform.context import MemoryContext
import test_entity_split_history as fixtures


class InterpretationReaderTests(unittest.TestCase):
    def setUp(self):
        self.h=fixtures.SplitHistoryTests();self.h.setUp();self.addCleanup(self.h.doCleanups)
        self.f=self.h.f;self.ids=self.h.ids;self.aid=self.h.claim['assertion_id']

    def capture(self, aid=None):
        aid=aid or self.aid
        record=self.f.store.get_assertion(self.f.admin,self.f.scope,aid,1)
        with self.f.store.transaction():
            return AssertionInterpretation(self.f.store)._capture_in_transaction(self.f.admin,self.f.scope,
                assertion_id=aid,assertion_revision=1,expected_body_fingerprint=digest(record['body']),
                basis_digest='synthetic-reader-partition',operation_id='capture-'+aid)

    def release(self):
        with self.f.store.transaction():
            EntityRedirects(self.f.store)._append_in_transaction(self.f.admin,self.f.scope,
                source_id=self.ids['b'],target_id=None,state='released',expected_redirect_revision=1,
                expected_source_revision=1,expected_target_revision=None,reason='Synthetic split',operation_id='release-reader')

    def redirect_retained(self):
        with self.f.store.transaction():
            EntityRedirects(self.f.store)._append_in_transaction(self.f.admin,self.f.scope,
                source_id=self.ids['root'],target_id=self.ids['target'],state='active',expected_redirect_revision=0,
                expected_source_revision=1,expected_target_revision=1,reason='Synthetic subsequent merge',operation_id='merge-retained')

    def old(self, api=None, **options):
        result=(api or self.f.retrieval).search(self.f.agent,self.f.scope,query='historical',layer='L3',**options)
        return next(item for item in result['items'] if item['assertion_id']==self.aid)

    def test_lexical_returns_bound_meaning_and_original_evidence(self):
        original=self.f.store.get_assertion(self.f.admin,self.f.scope,self.aid,1)
        self.capture();self.release();before=self.f.store.db.total_changes
        item=self.old();endpoint=item['entity_resolution']['endpoints']['subject_id']
        self.assertEqual(endpoint['canonical_id'],self.ids['root'])
        self.assertEqual(endpoint['live_canonical_id'],self.ids['b']);self.assertTrue(endpoint['pinned'])
        self.assertEqual(item['body'],original['body']);self.assertEqual(item['evidence'],original['evidence'])
        self.assertEqual(item['revision'],1);self.assertEqual(item['current_revision'],2)
        self.assertFalse(item['entity_resolution']['identity_verification_transferred'])
        self.assertEqual(before,self.f.store.db.total_changes)

    def test_retained_name_search_uses_bound_endpoint(self):
        self.capture();self.release()
        self.assertEqual(self.f.search('root',layer='L3')['total'],1)
        with self.f.store.transaction():
            # Rename the stored endpoint to a word absent from the original body.
            self.f.store.revise_entity(self.f.admin,self.f.scope,self.ids['a'],name='unrelated-alias-name',
                description='',expected_revision=1,reason='Synthetic rename',operation_id='rename-alias')
        self.assertEqual(self.f.search('unrelated-alias-name',layer='L3')['total'],0)

    def test_old_l3_pin_does_not_pin_current_l2_draft(self):
        self.capture();self.release();self.redirect_retained()
        self.assertEqual(self.old()['entity_resolution']['endpoints']['subject_id']['canonical_id'],self.ids['root'])
        current=next(i for i in self.f.search('historical')['items'] if i['assertion_id']==self.aid)
        endpoint=current['entity_resolution']['endpoints']['subject_id']
        self.assertEqual(endpoint['canonical_id'],self.ids['target']);self.assertNotIn('pinned',endpoint)

    def test_cursor_invalidated_by_capture_without_outbox_event(self):
        page=self.f.search('private',limit=1);self.assertTrue(page['next_cursor'])
        self.capture();current=self.f.search('private',limit=1)
        self.assertEqual(current['watermark'],page['watermark'])
        with self.assertRaises(PlatformError) as error:self.f.search('private',limit=1,cursor=page['next_cursor'])
        self.assertEqual(error.exception.code,'CURSOR_STALE')

    def test_projection_results_get_fresh_pins_and_detached_copies(self):
        reader=self.f.store.open_reader();self.addCleanup(reader.close)
        api=Retrieval(reader,result_projection=True,l3_projection=True,prepared_bodies=True)
        self.old(api);self.capture();self.release()
        first=self.old(api);first['entity_resolution']['endpoints']['subject_id']['canonical_id']='caller mutation'
        second=self.old(api)
        self.assertEqual(second['entity_resolution']['endpoints']['subject_id']['canonical_id'],self.ids['root'])
        self.assertEqual(reader.db.total_changes,0)

    def test_raw_subject_indexes_and_refresh_shortcuts_cannot_drop_bound_matches(self):
        self.capture();self.release();reader=self.f.store.open_reader();self.addCleanup(reader.close)
        index=SimpleNamespace(store=reader,candidates=Mock(side_effect=AssertionError('raw index used')),
                              subject_candidates=Mock(side_effect=AssertionError('raw structural index used')))
        api=Retrieval(reader,candidate_index=index,prepared_bodies=True)
        self.assertEqual(api.search(self.f.agent,self.f.scope,query='root',layer='L3'),self.f.search('root',layer='L3'))
        fast=Retrieval(reader,source_refresh=True,l3_source_refresh=True,prepared_bodies=True)
        with patch('seraph_platform.read_l2_refresh_slot.SourceRefreshSlot.get',side_effect=AssertionError('L2 slot reused')),\
             patch('seraph_platform.read_l3_refresh_slot.L3RefreshSlot.get',side_effect=AssertionError('L3 slot reused')):
            for layer in ('L2','L3'):
                self.assertEqual(fast.search(self.f.agent,self.f.scope,query='root',layer=layer),self.f.search('root',layer=layer))

    def test_graph_recreates_retained_alias_node_and_literal_relationship(self):
        incoming=self.h.incoming['assertion_id'];self.capture(incoming);self.release();self.redirect_retained()
        before=self.f.store.db.total_changes
        graph=KnowledgeViews(self.f.store).graph(self.f.agent,self.f.scope)
        edge=next(e for e in graph['edges'] if e['assertion_id']==incoming)
        self.assertEqual((edge['subject'],edge['target']),(self.ids['target'],self.ids['root']))
        self.assertEqual(edge['endpoint_projection'],'revision-bound/1');self.assertEqual(edge['layer'],'L2')
        node=next(n for n in graph['nodes'] if n['id']==self.ids['root'])
        self.assertTrue(node['has_revision_bound_references']);self.assertEqual(node['current_canonical_id'],self.ids['target'])
        self.assertEqual(graph['accepted_relationships'],0);self.assertEqual(before,self.f.store.db.total_changes)
        detail=KnowledgeViews(self.f.store).detail(self.f.agent,self.f.scope,assertion_id=incoming)
        self.assertEqual(edge['identity_interpretation'],detail['identity_interpretation'])

    def test_graph_does_not_promote_pinned_candidate(self):
        self.capture(self.h.incoming['assertion_id']);self.release()
        self.assertEqual(KnowledgeViews(self.f.store).graph(self.f.agent,self.f.scope,include_candidates=False)['edges'],[])

    def test_graph_keeps_old_accepted_relationship_separate_from_current_candidate(self):
        f=self.f;aid=self.h.incoming['assertion_id'];self.capture(aid)
        f.store.accept(f.admin,f.scope,aid,assertion_revision=1,expected_assertion_revision=1,
            expected_acceptance_revision=0,reason='Synthetic old relationship',operation_id='accept-incoming')
        self.release()
        body=dict(f.store.get_assertion(f.admin,f.scope,aid)['body'],object_entity_id=self.ids['b'])
        evidence=f.store.get_assertion(f.admin,f.scope,aid)['evidence'][0]
        f.store.revise_assertion(f.admin,f.scope,aid,body=body,source_id=evidence['source_id'],source_revision=evidence['source_revision'],
            expected_revision=1,reason='Synthetic new candidate',operation_id='revise-incoming')
        graph=KnowledgeViews(f.store).graph(f.agent,f.scope)
        edges={e['revision']:e for e in graph['edges'] if e['assertion_id']==aid}
        self.assertEqual((edges[1]['layer'],edges[1]['target']),('L3',self.ids['root']))
        self.assertEqual((edges[2]['layer'],edges[2]['target']),('L2',self.ids['b']))
        accepted=KnowledgeViews(f.store).graph(f.agent,f.scope,include_candidates=False)
        self.assertEqual([e['revision'] for e in accepted['edges'] if e['assertion_id']==aid],[1])

    def test_structural_scan_finds_pinned_historical_subject_outside_live_aliases(self):
        self.capture();self.release()
        claim,_=self.f.add('negative root claim',subject_id=self.ids['root'],predicate='state',
            object_value={'type':'string','value':'ready'},polarity='negative')
        record=self.f.store.get_assertion(self.f.agent,self.f.scope,claim['assertion_id'])
        result=PromotionConflicts(self.f.store).check(self.f.agent,self.f.scope,record)
        self.assertTrue(result['complete'])
        self.assertIn(dict(assertion_id=self.aid,assertion_revision=1,reason='opposite_polarity_same_structured_claim'),result['conflicts'])

    def test_structural_scan_does_not_move_old_l3_to_released_group(self):
        self.capture();self.release()
        claim,_=self.f.add('negative released group',subject_id=self.ids['b'],predicate='state',
            object_value={'type':'string','value':'ready'},polarity='negative')
        record=self.f.store.get_assertion(self.f.agent,self.f.scope,claim['assertion_id'])
        result=PromotionConflicts(self.f.store).check(self.f.agent,self.f.scope,record)
        self.assertTrue(result['complete']);self.assertEqual(result['conflicting_counterpart_count'],0)

    def test_structural_target_comparison_uses_retained_object(self):
        incoming=self.h.incoming['assertion_id'];self.capture(incoming);self.release()
        for name,expected in (('root',1),('b',0)):
            claim,_=self.f.add('negative target '+name,subject_id=self.ids['target'],predicate='uses',
                object_entity_id=self.ids[name],polarity='negative')
            record=self.f.store.get_assertion(self.f.agent,self.f.scope,claim['assertion_id'])
            result=PromotionConflicts(self.f.store).check(self.f.agent,self.f.scope,record)
            matches=[r for r in result['conflicts'] if r['assertion_id']==incoming]
            self.assertEqual(len(matches),expected)

    def test_anchored_structural_scan_keeps_combined_raw_budget(self):
        self.capture();self.release()
        with self.f.store.transaction():
            for n in range(500):
                self.f.add('future structural '+str(n),subject_id=self.ids['root'],predicate='state',
                    object_value=dict(type='number',value=n),valid_from='2099-01-01T00:00:00Z')
        record=self.f.store.get_assertion(self.f.agent,self.f.scope,self.aid,1)
        result=PromotionConflicts(self.f.store).check(self.f.agent,self.f.scope,record)
        self.assertFalse(result['complete']);self.assertEqual(result['blocker'],'PROMOTION_CONFLICT_SCAN_LIMIT')

    def test_interpretation_only_scope_invalidates_cursor_and_annotates_without_redirects(self):
        f=self.f;scope=f.store.create_scope(f.admin,'No redirects')
        f.store.set_grants(f.admin,f.agent.principal_id,scope,['read'])
        entity=f.store.create_entity(f.admin,scope,namespace='plain',external_key='host',type_key='host',name='Literal host',operation_id='plain-host')['entity_id']
        source=f.store.record_source(f.admin,scope,system='plain',external_id='source',content='plain facts',operation_id='plain-source')
        claims=[f.store.create_assertion(f.admin,scope,body=dict(text='plain '+str(n),subject_id=entity,predicate='number',
            object_value=dict(type='number',value=n)),source_id=source['source_id'],source_revision=1,operation_id='plain-'+str(n)) for n in (1,2)]
        api=Retrieval(f.store);page=api.search(f.agent,scope,query='plain',limit=1)
        body=f.store.get_assertion(f.admin,scope,claims[0]['assertion_id'])['body']
        with f.store.transaction():
            AssertionInterpretation(f.store)._capture_in_transaction(f.admin,scope,assertion_id=claims[0]['assertion_id'],
                assertion_revision=1,expected_body_fingerprint=digest(body),basis_digest='synthetic-no-redirect',operation_id='capture-plain')
        result=api.search(f.agent,scope,query='plain')
        pinned=next(i for i in result['items'] if i['assertion_id']==claims[0]['assertion_id'])
        self.assertEqual(pinned['entity_resolution']['endpoints']['subject_id']['canonical_id'],entity)
        self.assertEqual(page['watermark'],result['watermark'])
        with self.assertRaises(PlatformError) as error:api.search(f.agent,scope,query='plain',limit=1,cursor=page['next_cursor'])
        self.assertEqual(error.exception.code,'CURSOR_STALE')

    def test_context_keeps_the_same_bound_endpoint(self):
        self.capture();self.release()
        context=MemoryContext(self.f.store).build(self.f.agent,self.f.scope,task='historical',
            include_profile=False,include_pins=False)
        item=next(i for i in context['items'] if i['ref'].get('assertion_id')==self.aid)
        self.assertEqual(item['entity_resolution']['endpoints']['subject_id']['canonical_id'],self.ids['root'])
        self.assertTrue(item['needs_verification']);self.assertEqual(item['ref']['revision'],1)

    def test_stale_original_source_is_still_excluded(self):
        self.capture();self.release()
        source=self.f.store.db.execute('SELECT system,external_id FROM sources WHERE id=? AND scope_id=?',
            (self.h.evidence['source_id'],self.f.scope)).fetchone()
        self.f.store.record_source(self.f.admin,self.f.scope,system=source['system'],external_id=source['external_id'],
            content='changed source',expected_revision=1,operation_id='stale-original')
        self.assertEqual(self.f.search('historical',layer='L3')['total'],0)

    def test_scope_revocation_precedes_pin_metadata(self):
        self.capture();self.release();self.f.store.set_grants(self.f.admin,self.f.agent.principal_id,self.f.scope,[])
        for call in (lambda:self.old(),lambda:KnowledgeViews(self.f.store).graph(self.f.agent,self.f.scope)):
            with self.assertRaises(PlatformError):call()

    def test_missing_interpretation_tracking_is_not_a_valid_cursor_proof(self):
        self.capture()
        with self.f.store.transaction():self.f.store.db.execute('DROP TRIGGER read_mutation_track_assertion_interpretations_insert')
        with self.assertRaises(PlatformError) as error:self.old()
        self.assertEqual(error.exception.code,'ENTITY_REDIRECT_INTEGRITY')

    def test_mismatched_anchor_fails_in_search_and_graph(self):
        self.capture(self.h.incoming['assertion_id'])
        with self.f.store.transaction():
            self.f.store.db.execute('DROP TRIGGER assertion_interpretation_no_update')
            self.f.store.db.execute("UPDATE assertion_interpretations SET body_fingerprint='corrupt'")
        for call in (lambda:self.f.search('incoming'),lambda:KnowledgeViews(self.f.store).graph(self.f.agent,self.f.scope)):
            with self.assertRaises(PlatformError) as error:call()
            self.assertEqual(error.exception.code,'MAPPING_INTEGRITY')


class InterpretationSemanticTests(unittest.TestCase):
    def test_semantic_hybrid_and_pinned_context_preserve_identity_without_reembedding(self):
        from test_semantic_context_identity import SemanticContextIdentityTests
        from seraph_platform.context_pins import ContextPins
        h=SemanticContextIdentityTests();h.setUp();self.addCleanup(h.doCleanups);f=h.f
        ref=h.accept_and_pin();h.redirect()
        body=f.store.get_assertion(f.admin,f.scope,h.claim['assertion_id'],1)['body']
        with f.store.transaction():
            AssertionInterpretation(f.store)._capture_in_transaction(f.admin,f.scope,assertion_id=h.claim['assertion_id'],
                assertion_revision=1,expected_body_fingerprint=digest(body),basis_digest='synthetic-semantic',operation_id='capture-semantic')
            f.store.db.execute('INSERT INTO entity_redirect_revisions VALUES (?,?,2,NULL,?,?,?,?)',
                (h.ids[0],f.scope,'released','Synthetic','release-semantic',0))
            f.store.db.execute('UPDATE entity_redirect_heads SET revision=2 WHERE source_id=?',(h.ids[0],))
        vector_rows=f.store.db.execute('SELECT count(*) FROM assertion_vectors').fetchone()[0]
        for hybrid in (False,True):
            result=(f.index.hybrid_search(f.agent,f.scope,query='puppy',layer='L3',use_semantic=True,candidate_limit=20)
                    if hybrid else f.index.search(f.agent,f.scope,query='puppy',layer='L3'))
            item=next(i for i in result['items'] if i['assertion_id']==h.claim['assertion_id'])
            self.assertEqual(item['entity_resolution']['endpoints']['subject_id']['canonical_id'],h.ids[1])
            self.assertEqual(item['body'],body)
        resolved=ContextPins(f.store).resolve(f.agent,f.scope)
        self.assertEqual(resolved['items'][0]['entity_resolution']['endpoints']['subject_id']['canonical_id'],h.ids[1])
        self.assertEqual(ref['assertion_revision'],resolved['items'][0]['revision'])
        self.assertEqual(f.store.db.execute('SELECT count(*) FROM assertion_vectors').fetchone()[0],vector_rows)
