"""Prepared L2 body reads retain native current eligibility and exact responses."""
from datetime import datetime, timezone
from unittest.mock import patch
import unittest
from seraph_platform import PlatformError
from seraph_platform.read_payload_index import ReadPayloadIndex
from seraph_platform.retrieval import Retrieval
import test_retrieval as fixtures


class PreparedRetrievalTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.RetrievalTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.claim,self.source=self.f.add('memory alpha')
        self.f.add('memory beta',qualifiers={'note':'preserve unknown nested fields'})
        self.f.add('memory private',qualifiers={'password':'synthetic-only'})
        self.index=ReadPayloadIndex(self.f.store);self.index.rebuild()
        self.reader=self.f.store.open_reader();self.addCleanup(self.reader.close)
        self.fast=Retrieval(self.reader,prepared_bodies=True);self.reference=Retrieval(self.reader)

    def read(self, api=None, **kw):
        return (api or self.fast).search(self.f.agent,self.f.scope,query=kw.pop('query','memory'),**kw)

    def equal(self, **kw):
        before=self.reader.db.total_changes
        actual=self.read(**kw);self.assertEqual(actual,self.read(self.reference,**kw))
        self.assertEqual(self.reader.db.total_changes,before)
        return actual

    def test_exact_bodies_scores_cursor_and_all_pages_without_privacy_rescan(self):
        with patch('seraph_platform.retrieval.credential_like_json',side_effect=AssertionError('prepared privacy must be reused')):
            first=self.read(limit=1);second=self.read(limit=1,cursor=first['next_cursor'])
        self.assertEqual(first,self.read(self.reference,limit=1))
        self.assertEqual(second,self.read(self.reference,limit=1,cursor=first['next_cursor']))
        self.assertEqual(first['total'],2)
        self.equal(query='absent')

    def test_source_changes_keep_preparation_but_remove_obsolete_evidence(self):
        first=self.equal(limit=1)
        self.f.store.record_source(self.f.admin,self.f.scope,system='test',external_id='1',content='New content',expected_revision=1,operation_id='prepared-source')
        self.assertTrue(self.index.audit()['certified'])
        self.assertEqual(self.equal()['total'],1)
        with self.assertRaises(PlatformError):self.read(limit=1,cursor=first['next_cursor'])

    def test_revision_invalidates_preparation_and_falls_back_until_rebuilt(self):
        self.f.store.revise_assertion(self.f.admin,self.f.scope,self.claim['assertion_id'],body={'text':'memory revised'},source_id=self.source['source_id'],source_revision=1,expected_revision=1,reason='Synthetic revision',operation_id='prepared-revision')
        with patch('seraph_platform.retrieval.credential_like_json',wraps=__import__('seraph_platform.privacy',fromlist=['credential_like_json']).credential_like_json) as privacy:
            self.equal();self.assertGreater(privacy.call_count,0)
        self.index.rebuild();self.equal()

    def test_review_and_grant_revocation_still_gate_prepared_reads(self):
        from seraph_platform.review import KnowledgeReview
        KnowledgeReview(self.f.store).feedback(self.f.admin,self.f.scope,self.claim['assertion_id'],assertion_revision=1,kind='uncertain',reason='Verify synthetic evidence',operation_id='prepared-review')
        self.assertEqual(self.equal()['total'],1)
        self.f.store.set_grants(self.f.admin,self.f.agent.principal_id,self.f.scope,[])
        with patch.object(ReadPayloadIndex,'ready_in_snapshot',side_effect=AssertionError('authorization first')):
            with self.assertRaises(PlatformError):self.read()

    def test_time_boundaries_and_rewind_still_use_live_clock(self):
        now=[1800000000.0];self.f.store.clock=lambda:now[0];self.reader.clock=lambda:now[0]
        iso=lambda t:datetime.fromtimestamp(t,timezone.utc).isoformat()
        self.f.add('memory scheduled',valid_from=iso(now[0]+.25),valid_until=iso(now[0]+.5))
        self.index.rebuild()
        for delta,total in [(0,2),(.25,3),(.5,2),(-.1,2)]:
            now[0]=1800000000+delta;self.assertEqual(self.equal()['total'],total)

    def test_missing_prepared_row_or_tracking_falls_back_without_losing_results(self):
        self.f.store.db.execute('DELETE FROM read_body_payloads WHERE assertion_id=?',(self.claim['assertion_id'],))
        self.assertEqual(self.equal()['total'],2)
        self.index.rebuild()
        self.f.store.db.execute('DROP TRIGGER read_payload_update_dirty')
        self.equal()

    def test_unicode_entity_names_and_returned_body_mutation_match_canonical(self):
        entity=self.f.store.create_entity(self.f.admin,self.f.scope,namespace='synthetic',external_key='host',type_key='host',name='Ｍｅｍｏｒｙ 主机',operation_id='prepared-entity')
        self.f.add('Straße  mixed\t spacing',predicate='uses',subject_id=entity['entity_id'],object_entity_id=entity['entity_id'])
        self.index.rebuild()
        for query in ('STRASSE','memory 主机','mixed spacing','uses'):
            self.equal(query=query)
        result=self.read();result['items'][0]['body']['text']='Caller mutation'
        self.equal()

    def test_result_projection_composes_with_prepared_cold_read_and_live_invalidation(self):
        combined=Retrieval(self.reader,prepared_bodies=True,result_projection=True)
        expected=self.read(self.reference,limit=1)
        self.assertEqual(self.read(combined,limit=1),expected)
        self.assertEqual(self.read(combined,limit=1),expected)
        self.f.store.record_source(self.f.admin,self.f.scope,system='test',external_id='1',content='Changed synthetic source',expected_revision=1,operation_id='prepared-projection-source')
        self.assertEqual(self.read(combined),self.read(self.reference))

    def test_l3_never_uses_l2_body_preparation(self):
        with patch.object(ReadPayloadIndex,'ready_in_snapshot',side_effect=AssertionError('L2 only')):
            self.equal(layer='L3')

    def test_sql_filter_excludes_nonmatches_before_python_but_keeps_name_matches(self):
        observed=[];original=self.fast._candidate_evidence
        def record(*args,**kwargs):
            for row,sources in original(*args,**kwargs):
                observed.append(row['id']);yield row,sources
        with patch.object(self.fast,'_candidate_evidence',side_effect=record):
            self.equal(query='alpha');self.assertEqual(observed,[self.claim['assertion_id']])
            observed.clear();self.equal(query='absent');self.assertEqual(observed,[])
        entity=self.f.store.create_entity(self.f.admin,self.f.scope,namespace='filter',external_key='host',type_key='host',name='Ｍｅｍｏｒｙ 主机',operation_id='filter-entity')
        claim,_=self.f.add('ordinary body',predicate='runs',subject_id=entity['entity_id'],object_entity_id=entity['entity_id'])
        self.index.rebuild()
        self.assertEqual(self.equal(query='memory 主机 runs')['items'][0]['assertion_id'],claim['assertion_id'])

    def test_existing_candidate_index_composes_with_sql_filter_and_fallback(self):
        from seraph_platform.lexical_canonical import CanonicalLexicalIndex
        CanonicalLexicalIndex(self.f.store).initialize()
        for budget in (1,4096):
            api=Retrieval(self.reader,prepared_bodies=True,candidate_index=CanonicalLexicalIndex(self.reader,candidate_budget=budget))
            for query in ('memory','alpha','absent'):
                self.assertEqual(self.read(api,query=query),self.read(self.reference,query=query))

    def test_only_returned_page_bodies_are_materialized_for_prepared_search(self):
        from seraph_platform.read_result_encoding import PreparedResultBody
        calls=[];original=PreparedResultBody.decode
        def decode(body):calls.append(body);return original(body)
        with patch.object(PreparedResultBody,'decode',new=decode):
            first=self.read(limit=1)
        self.assertEqual(len(calls),1);self.assertEqual(first,self.read(self.reference,limit=1))
        with self.reader.transaction(read_only=True):
            rows=self.fast._eligible(self.f.agent,self.f.scope,'L2',None,['memory'])
        self.assertTrue(all(type(row['body']) is dict for row in rows))

    def test_projection_budget_fallback_still_materializes_only_normal_results(self):
        from seraph_platform.retrieval_projection import L2ResultProjections
        api=Retrieval(self.reader,prepared_bodies=True,result_projection=True)
        api._projection=L2ResultProjections(max_bytes=1)
        actual=self.read(api,limit=1);self.assertEqual(actual,self.read(self.reference,limit=1))
        self.assertTrue(all(type(record['body']) is dict for record in actual['items']))
        self.assertEqual(api._projection.statistics()['oversized'],1)

    def test_prepared_l2_select_omits_only_unused_metadata_columns(self):
        from seraph_platform.retrieval import _canonical_query
        with self.reader.transaction(read_only=True):
            args=(self.f.scope,self.claim['assertion_id'])
            full=dict(self.reader.db.execute(_canonical_query('L2')+' AND a.id=?',args).fetchone())
            slim=dict(self.reader.db.execute(_canonical_query('L2',prepared=True)+' AND a.id=?',args).fetchone())
        self.assertEqual(full.keys()-slim.keys(),{'accepted_revision','review_revision','managed'})
        for key in full.keys()&slim.keys():self.assertEqual(full[key],slim[key],key)

    def test_names_normalize_once_per_snapshot_and_renames_never_reuse_old_values(self):
        import seraph_platform.retrieval as module
        name='Ｍｅｍｏｒｙ    Host'
        entity=self.f.store.create_entity(self.f.admin,self.f.scope,namespace='slim',external_key='host',type_key='host',name=name,operation_id='slim-host')
        for number in range(30):
            self.f.add('observation '+str(number),subject_id=entity['entity_id'],predicate='observed',object_value={'type':'number','value':number})
        self.index.rebuild()
        with patch.object(module,'normalized',wraps=module.normalized) as normalize:
            actual=self.read(query='memory host')
            self.assertEqual(sum(call.args==(name,) for call in normalize.call_args_list),1)
        self.assertEqual(actual,self.read(self.reference,query='memory host'));self.assertEqual(actual['total'],30)
        self.f.store.revise_entity(self.f.admin,self.f.scope,entity['entity_id'],name='Renamed host',description='',expected_revision=1,reason='Synthetic rename',operation_id='slim-rename')
        self.index.rebuild()
        self.assertEqual(self.equal(query='memory host')['total'],0)
        self.assertEqual(self.equal(query='renamed host')['total'],30)

    def test_sql_rejection_matches_native_review_acceptance_and_confidence_gates(self):
        from seraph_platform.review import KnowledgeReview
        review=KnowledgeReview(self.f.store)
        for number,(status,confidence) in enumerate((('verified',.49),('verified',.5),('verified',1),('rejected',.9),('needs_review',.8))):
            claim,source=self.f.add('memory assessed '+str(number))
            review.assess(self.f.admin,self.f.scope,claim['assertion_id'],assertion_revision=1,expected_review_revision=0,status=status,confidence=confidence,
                evidence=[{'source_id':source['source_id'],'source_revision':1}],reason='Synthetic gate',operation_id='sql-review-'+str(number))
        for status in ('retracted','disputed'):
            claim,_=self.f.add('memory '+status)
            self.f.store.accept(self.f.admin,self.f.scope,claim['assertion_id'],assertion_revision=1,expected_assertion_revision=1,expected_acceptance_revision=0,status=status,reason='Synthetic acceptance',operation_id='sql-accept-'+status)
        self.index.rebuild()
        for threshold in (None,0,.49,.5,.75,1):self.equal(min_confidence=threshold)
        observed=[];original=self.fast._candidate_evidence
        def record(*args,**kwargs):
            for row,sources in original(*args,**kwargs):observed.append(row);yield row,sources
        with patch.object(self.fast,'_candidate_evidence',side_effect=record):
            # Native automation returns the two low-score reviews to needs_review.
            self.assertEqual(self.read(min_confidence=.5)['total'],1)
        self.assertEqual(len(observed),1)

    def test_unassessed_confidence_filter_fetches_no_bodies_and_new_revision_is_unassessed(self):
        from seraph_platform.review import KnowledgeReview
        observed=[];original=self.fast._candidate_evidence
        def record(*args,**kwargs):
            for row,sources in original(*args,**kwargs):observed.append(row);yield row,sources
        with patch.object(self.fast,'_candidate_evidence',side_effect=record):
            self.assertEqual(self.read(min_confidence=0)['total'],0)
        self.assertEqual(observed,[]);self.equal(min_confidence=0)
        KnowledgeReview(self.f.store).assess(self.f.admin,self.f.scope,self.claim['assertion_id'],assertion_revision=1,expected_review_revision=0,status='verified',confidence=.9,
            evidence=[{'source_id':self.source['source_id'],'source_revision':1}],reason='Synthetic prior review',operation_id='sql-prior-review')
        self.f.store.revise_assertion(self.f.admin,self.f.scope,self.claim['assertion_id'],body={'text':'memory new revision'},source_id=self.source['source_id'],source_revision=1,expected_revision=1,reason='Synthetic revision',operation_id='sql-unreviewed-revision')
        self.index.rebuild();self.assertEqual(self.equal(min_confidence=.5)['total'],0)
        self.assertEqual(self.equal()['total'],2)

    def test_opt_in_rejects_writers_and_nonboolean_values(self):
        for value in (True,1,'yes'):
            with self.assertRaises(ValueError):Retrieval(self.f.store,prepared_bodies=value)
        with self.assertRaises(ValueError):Retrieval(self.reader,prepared_bodies=1)

    def test_key_ordered_scan_keeps_score_ranking_exact_cursors_and_pages(self):
        strongest,_=self.f.add('memory memory memory')
        self.f.add('memory secondary memory');self.index.rebuild()
        with patch.object(self.fast,'_candidate_evidence',wraps=self.fast._candidate_evidence) as scan:
            first=self.equal(limit=1)
        self.assertEqual(first['items'][0]['assertion_id'],strongest['assertion_id'])
        sql,params,_=scan.call_args.args
        self.assertTrue(sql.endswith(' ORDER BY a.id'))
        with self.reader.transaction(read_only=True):
            plan=[row[3] for row in self.reader.db.execute('EXPLAIN QUERY PLAN '+sql,params)]
        self.assertTrue(any('a USING INDEX' in item or 'a USING COVERING INDEX' in item for item in plan),plan)
        self.assertFalse(any('TEMP B-TREE FOR ORDER BY' in item for item in plan),plan)
        seen=[first['items'][0]['assertion_id']];cursor=first['next_cursor']
        while cursor:
            page=self.equal(limit=1,cursor=cursor);seen.extend(row['assertion_id'] for row in page['items']);cursor=page['next_cursor']
        self.assertEqual(len(seen),first['total']);self.assertEqual(len(set(seen)),len(seen))

    def test_unready_and_l3_scans_keep_their_original_sql_ordering(self):
        with patch.object(self.fast,'_candidate_evidence',wraps=self.fast._candidate_evidence) as scan:
            self.equal(layer='L3')
        self.assertFalse(scan.call_args.args[0].endswith(' ORDER BY a.id'))
        self.f.store.revise_assertion(self.f.admin,self.f.scope,self.claim['assertion_id'],
            body={'text':'memory revised for fallback'},source_id=self.source['source_id'],source_revision=1,
            expected_revision=1,reason='Synthetic invalidation',operation_id='ordered-fallback')
        with patch.object(self.fast,'_candidate_evidence',wraps=self.fast._candidate_evidence) as scan:
            self.equal()
        self.assertFalse(scan.call_args.args[0].endswith(' ORDER BY a.id'))

    def test_bounded_id_and_index_candidate_reads_do_not_add_a_sort(self):
        from seraph_platform.lexical_canonical import CanonicalLexicalIndex
        with self.reader.transaction(read_only=True):
            with patch.object(self.fast,'_candidate_evidence',wraps=self.fast._candidate_evidence) as scan:
                actual=self.fast._eligible(self.f.agent,self.f.scope,'L2',None,['memory'],_assertion_ids=(self.claim['assertion_id'],))
            expected=self.reference._eligible(self.f.agent,self.f.scope,'L2',None,['memory'],_assertion_ids=(self.claim['assertion_id'],))
        self.assertEqual(actual,expected);self.assertFalse(scan.call_args.args[0].endswith(' ORDER BY a.id'))
        CanonicalLexicalIndex(self.f.store).rebuild()
        api=Retrieval(self.reader,prepared_bodies=True,candidate_index=CanonicalLexicalIndex(self.reader))
        with patch.object(api,'_candidate_evidence',wraps=api._candidate_evidence) as scan:
            actual=self.read(api)
        self.assertEqual(actual,self.read(self.reference));self.assertEqual(self.reader.db.total_changes,0)
        self.assertIn('a.id,r.revision) IN',scan.call_args.args[0])
        self.assertFalse(scan.call_args.args[0].endswith(' ORDER BY a.id'))


class PreparedSQLFilterTests(unittest.TestCase):
    def test_differential_substring_filter_handles_unicode_nul_and_split_terms(self):
        import random,sqlite3
        from seraph_platform.retrieval import _prepared_term_filter,normalized
        rng=random.Random(19);tokens=['Straße','ＭＥＭＯＲＹ','主机','a\x00b','x%y','quote\'','ordinary','ｅ́']
        db=sqlite3.connect(':memory:')
        try:
            for _ in range(400):
                text='  '.join(rng.choices(tokens,k=3));subject=' '.join(rng.choices(tokens,k=2));target=' '.join(rng.choices(tokens,k=2))
                names={'subject':subject,'target':target}
                terms=normalized(' '.join(rng.choices(tokens,k=2))).split()
                condition,params=_prepared_term_filter(terms,names)
                body=normalized(text+' predicate')
                sql="SELECT 1 FROM (SELECT 0 credential_content,? body_lexical_text,'subject' subject_id,'target' object_entity_id) pb WHERE 1=1"+condition
                accepted=db.execute(sql,(body,*params)).fetchone() is not None
                expected=all(term in normalized(text+' predicate '+subject+' '+target) for term in terms)
                self.assertEqual(accepted,expected)
        finally:db.close()

    def test_large_name_bindings_fall_back_without_partial_filtering(self):
        from seraph_platform.retrieval import _prepared_term_filter
        self.assertEqual(_prepared_term_filter(['match'],{str(i):'match' for i in range(4097)}),('',()))
        self.assertEqual(_prepared_term_filter(['match'],{str(i)+'x'*400:'match' for i in range(2000)}),('',()))
