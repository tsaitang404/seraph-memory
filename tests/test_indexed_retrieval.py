"""Explicit index injection, compared byte-for-byte with canonical retrieval."""
import unittest
from unittest.mock import patch, ANY
import test_retrieval as fixtures
from seraph_platform import PlatformError
from seraph_platform.lexical_canonical import CanonicalLexicalIndex
from seraph_platform.retrieval import Retrieval


class IndexedRetrievalTests(unittest.TestCase):
    add=fixtures.RetrievalTests.add

    def setUp(self):
        fixtures.RetrievalTests.setUp(self)
        self.index=CanonicalLexicalIndex(self.store)
        self.index.initialize()
        self.fast=Retrieval(self.store,candidate_index=self.index)

    def compare(self, query, **options):
        before=self.store.db.total_changes
        expected=self.retrieval.search(self.agent,self.scope,query=query,**options)
        actual=self.fast.search(self.agent,self.scope,query=query,**options)
        self.assertEqual(actual,expected)
        self.assertEqual(self.store.db.total_changes,before)
        return actual

    def test_unicode_short_mixed_and_literal_queries_preserve_results(self):
        self.add('记忆平台 ＡＢＣＤ substring prefix "a:b"')
        self.add('prefix other 中文')
        self.index.rebuild()
        for query in ('文记忆','记忆','bcd','prefix 中','"a:b"','abc missing','中','substring'):
            with self.subTest(query=query):self.compare(query)

    def test_selective_index_only_decodes_matched_canonical_body(self):
        import json
        self.add('unique-needle')
        for i in range(20):self.add('unrelated phrase '+str(i))
        self.index.rebuild()
        with patch('seraph_platform.retrieval.json.loads',wraps=json.loads) as decode:
            self.assertEqual(self.fast.search(self.agent,self.scope,query='unique-needle')['total'],1)
            self.assertEqual(decode.call_count,1)

    def test_more_than_sqlite_variable_budget_keeps_all_results_and_cross_compatible_cursors(self):
        for i in range(1005):self.add('memory common '+str(i))
        self.index.rebuild()
        first=self.compare('common',limit=100)
        self.assertEqual(first['total'],1005)
        second=self.compare('common',limit=100,cursor=first['next_cursor'])
        self.assertEqual(len(second['items']),100)
        self.assertFalse({r['assertion_id'] for r in first['items']} & {r['assertion_id'] for r in second['items']})
        bounded=CanonicalLexicalIndex(self.store,candidate_budget=5)
        with self.store.transaction(read_only=True):self.assertIsNone(bounded.candidates(self.scope,'common'))
        self.fast=Retrieval(self.store,candidate_index=bounded)
        self.assertEqual(self.compare('common',limit=100),first)

    def test_current_l2_and_historical_l3_use_exact_index_revision(self):
        fact,source=self.add('original phrase')
        self.store.accept(self.admin,self.scope,fact['assertion_id'],assertion_revision=1,
            expected_assertion_revision=1,expected_acceptance_revision=0,reason='Synthetic',operation_id='accepted')
        self.store.revise_assertion(self.admin,self.scope,fact['assertion_id'],body={'text':'replacement phrase'},
            source_id=source['source_id'],source_revision=1,expected_revision=1,reason='Synthetic',operation_id='revised')
        self.index.rebuild()
        self.assertEqual(self.compare('original',layer='L2')['total'],0)
        self.assertEqual(self.compare('original',layer='L3')['items'][0]['revision'],1)
        self.assertEqual(self.compare('replacement',layer='L2')['items'][0]['revision'],2)
        self.assertEqual(self.compare('replacement',layer='L3')['total'],0)

    def test_index_candidates_cannot_bypass_privacy_time_or_confidence(self):
        good,_=self.add('needle valid')
        self.add('needle password: synthetic-placeholder-only')
        self.add('needle expired',valid_until='2026-01-01T00:00:00Z')
        self.add('needle future',valid_from='2099-01-01T00:00:00Z')
        self.index.rebuild()
        self.assertEqual([r['assertion_id'] for r in self.compare('needle')['items']],[good['assertion_id']])
        self.assertEqual(self.compare('needle',min_confidence=.5)['total'],0)

    def test_source_change_remains_filtered_without_index_invalidation(self):
        self.add('original phrase');self.index.rebuild()
        self.store.record_source(self.admin,self.scope,system='test',external_id='1',content='changed evidence',
            expected_revision=1,operation_id='changed-source')
        self.assertTrue(self.index.audit()['checkpoint_current'])
        self.assertEqual(self.compare('original')['total'],0)

    def test_disputed_manual_acceptance_still_excluded(self):
        fact,_=self.add('original phrase')
        self.store.accept(self.admin,self.scope,fact['assertion_id'],assertion_revision=1,
            expected_assertion_revision=1,expected_acceptance_revision=0,reason='Synthetic dispute',
            status='disputed',operation_id='disputed')
        self.index.rebuild()
        self.assertEqual(self.compare('original')['total'],0)
        self.assertEqual(self.compare('original',layer='L3')['total'],0)

    def test_managed_acceptance_still_requires_promotion_gate_after_index_match(self):
        fact,_=self.add('managed phrase')
        self.store.accept(self.admin,self.scope,fact['assertion_id'],assertion_revision=1,
            expected_assertion_revision=1,expected_acceptance_revision=0,reason='Synthetic',operation_id='accepted')
        with self.store.transaction():
            self.store.db.execute('INSERT INTO promotion_records VALUES (?,?,?,?,?,?,?,?,?)',
                ('synthetic-record',self.scope,fact['assertion_id'],1,1,'accepted',1,'{}',1800000000))
        self.index.rebuild()
        with patch('seraph_platform.promotion.Promotion.check',return_value={'ready':False}):
            self.assertEqual(self.compare('managed',layer='L3')['total'],0)
        with patch('seraph_platform.promotion.Promotion.check',return_value={'ready':True}):
            self.assertEqual(self.compare('managed',layer='L3')['total'],1)

    def test_managed_scan_checks_only_matching_records_and_keeps_exact_revision(self):
        facts=[]
        for number in range(12):
            fact,source=self.add('unique-target' if number==0 else 'unrelated '+str(number))
            self.store.accept(self.admin,self.scope,fact['assertion_id'],assertion_revision=1,
                expected_assertion_revision=1,expected_acceptance_revision=0,
                reason='Synthetic',operation_id='managed-accept-'+str(number))
            with self.store.transaction():
                self.store.db.execute('INSERT INTO promotion_records VALUES (?,?,?,?,?,?,?,?,?)',
                    ('managed-'+str(number),self.scope,fact['assertion_id'],1,1,'accepted',1,'{}',1800000000))
            facts.append((fact,source))
        fact,source=facts[0]
        self.store.revise_assertion(self.admin,self.scope,fact['assertion_id'],body={'text':'replacement'},
            source_id=source['source_id'],source_revision=1,expected_revision=1,
            reason='Synthetic',operation_id='managed-revise')
        before=self.store.db.total_changes
        # Both an uninitialized index and no index must retain the cheap gate.
        for api in (self.retrieval,self.fast):
            with self.subTest(api=api), patch('seraph_platform.promotion.Promotion.check',return_value={'ready':True}) as check:
                result=api.search(self.agent,self.scope,query='unique-target',layer='L3')
                self.assertEqual(result['total'],1)
                self.assertEqual(result['items'][0]['revision'],1)
                check.assert_called_once_with(self.agent,self.scope,fact['assertion_id'],assertion_revision=1,_source_checks=ANY,_source_provenance=ANY,_policy_snapshot=ANY,_structural_rows=ANY,_read_record=ANY)
            with patch('seraph_platform.promotion.Promotion.check',side_effect=AssertionError('Miss checked')):
                self.assertEqual(api.search(self.agent,self.scope,query='absent',layer='L3')['total'],0)
            with patch('seraph_platform.promotion.Promotion.check',return_value={'ready':False}) as check:
                self.assertEqual(api.search(self.agent,self.scope,query='unique-target',layer='L3')['total'],0)
                self.assertEqual(check.call_count,1)
        self.assertEqual(self.store.db.total_changes,before)

    def test_structural_scan_does_not_read_unused_promotion_ownership(self):
        import sqlite3
        host=self.store.create_entity(self.admin,self.scope,namespace='structural',external_key='host',
            type_key='host',name='Synthetic host',operation_id='structural-lookup-host')['entity_id']
        fact,_=self.add('managed structural lookup',subject_id=host,predicate='online',object_value={'type':'boolean','value':True})
        self.store.accept(self.admin,self.scope,fact['assertion_id'],assertion_revision=1,
            expected_assertion_revision=1,expected_acceptance_revision=0,reason='Synthetic',operation_id='structural-lookup-accept')
        self.store.db.execute('INSERT INTO promotion_records VALUES (?,?,?,?,?,?,?,?,?)',
            ('lookup-managed',self.scope,fact['assertion_id'],1,1,'accepted',1,'{}',1800000000))
        def deny_ownership(action,table,*args):
            return sqlite3.SQLITE_DENY if action==sqlite3.SQLITE_READ and table=='promotion_records' else sqlite3.SQLITE_OK
        with self.store.transaction(read_only=True):
            self.store.db.set_authorizer(deny_ownership)
            try:
                actual=self.retrieval._eligible(self.agent,self.scope,'L3',None,
                    _promotion_conflicts=True,_subject_id=host)
                # Ordinary recall must still read this marker and run the gate.
                with self.assertRaises(sqlite3.DatabaseError):
                    self.retrieval._eligible(self.agent,self.scope,'L3',None)
            finally:self.store.db.set_authorizer(None)
            expected=self.retrieval._eligible(self.agent,self.scope,'L3',None,
                _promotion_conflicts=True,_subject_id=host)
            self.assertEqual(actual,expected)
            self.assertEqual([r['assertion_id'] for r in actual],[fact['assertion_id']])

    def test_stale_index_falls_back_to_new_entity_name_without_rebuilding_on_read(self):
        entity=self.store.create_entity(self.admin,self.scope,namespace='test',external_key='host',type_key='host',
            name='previous hostname',operation_id='host')['entity_id']
        self.add('host property',subject_id=entity,predicate='online',object_value={'type':'boolean','value':True})
        self.index.rebuild()
        self.store.revise_entity(self.admin,self.scope,entity,name='current hostname',description='',
            expected_revision=1,reason='Synthetic rename',operation_id='renamed')
        self.assertEqual(self.compare('current')['total'],1)
        self.assertEqual(self.compare('previous')['total'],0)
        self.assertFalse(self.index.audit()['checkpoint_current'])
        self.index.rebuild()
        self.assertEqual(self.compare('current')['total'],1)

    def test_missing_fts_table_falls_back_without_self_repair(self):
        self.add('original phrase');self.index.rebuild()
        with self.store.transaction():self.store.db.execute('DROP TABLE lexical_fts')
        self.assertEqual(self.compare('original')['total'],1)
        self.assertFalse(self.store.db.execute("SELECT name FROM sqlite_master WHERE name='lexical_fts'").fetchone())

    def test_expanding_normalization_preserves_valid_long_query(self):
        text='ﬃ'*200;self.add(text);self.index.rebuild()
        with patch.object(self.index,'candidates',side_effect=AssertionError('expanded query must scan')):
            self.assertEqual(self.compare(text)['total'],1)

    def test_unauthorized_scope_never_reaches_index(self):
        private=self.store.create_scope(self.admin,'Private')
        with patch.object(self.index,'candidates',side_effect=AssertionError('must authorize first')):
            with self.assertRaises(PlatformError):self.fast.search(self.agent,private,query='original')

    def test_semantic_eligibility_does_not_use_lexical_candidates(self):
        self.add('original phrase');self.index.rebuild()
        with patch.object(self.index,'candidates',side_effect=AssertionError('semantic path must not narrow')):
            with self.store.transaction(read_only=True):
                self.assertEqual(len(self.fast._eligible(self.agent,self.scope,'L2',None)),1)

    def test_structural_counterpart_need_not_match_lexical_query(self):
        host=self.store.create_entity(self.admin,self.scope,namespace='test',external_key='structural',
            type_key='host',name='structural host',operation_id='structural-host')['entity_id']
        fields={'subject_id':host,'predicate':'online','object_value':{'type':'boolean','value':True}}
        positive,_=self.add('positive-only',**fields)
        self.add('negative-only',polarity='negative',**fields)
        self.store.accept(self.admin,self.scope,positive['assertion_id'],assertion_revision=1,
            expected_assertion_revision=1,expected_acceptance_revision=0,reason='Synthetic',operation_id='positive-accept')
        self.index.rebuild()
        result=self.compare('positive-only',layer='L3')
        self.assertTrue(result['items'][0]['requires_conflict_review'])
        report=result['items'][0]['structural_conflicts']
        self.assertTrue(report['complete']);self.assertEqual(report['conflicting_counterpart_count'],1)
        self.assertEqual(report['conflicts'][0]['reason'],'opposite_polarity_same_structured_claim')

    def test_subject_index_preserves_scan_limit_and_full_fallback(self):
        host=self.store.create_entity(self.admin,self.scope,namespace='test',external_key='budget-host',
            type_key='host',name='budget host',operation_id='budget-host')['entity_id']
        for i in range(501):
            fact,_=self.add('cap-target' if i==0 else 'counterpart '+str(i),subject_id=host,
                predicate='value',object_value={'type':'number','value':i})
            if i==0:target=fact['assertion_id']
        self.store.accept(self.admin,self.scope,target,assertion_revision=1,expected_assertion_revision=1,
            expected_acceptance_revision=0,reason='Synthetic',operation_id='cap-accept')
        self.index.rebuild()
        result=self.compare('cap-target',layer='L3')
        report=result['items'][0]['structural_conflicts']
        self.assertFalse(report['complete']);self.assertEqual(report['blocker'],'PROMOTION_CONFLICT_SCAN_LIMIT')
        self.fast=Retrieval(self.store,candidate_index=CanonicalLexicalIndex(self.store,candidate_budget=1))
        self.assertEqual(self.compare('cap-target',layer='L3'),result)

    def test_index_from_another_store_is_rejected(self):
        class Wrong:
            store=object()
        with self.assertRaises(ValueError):Retrieval(self.store,candidate_index=Wrong())

    def test_candidate_names_include_both_canonical_references_without_unrelated_entities(self):
        import json
        def entity(key,name):
            return self.store.create_entity(self.admin,self.scope,namespace='name-test',external_key=key,
                type_key='host',name=name,operation_id='entity-'+key)['entity_id']
        subject=entity('subject','路由host');target=entity('target','目标node')
        fact,_=self.add('unique-name-proof',subject_id=subject,predicate='connects',object_entity_id=target)
        selected=json.dumps([[fact['assertion_id'],1]])
        def measured():
            steps=[0]
            def tick():steps[0]+=1;return 0
            self.store.db.set_progress_handler(tick,1)
            try:names=self.fast._entity_names(self.scope,selected)
            finally:self.store.db.set_progress_handler(None,0)
            return names,steps[0]
        names,before=measured();self.assertEqual(names,{subject:'路由host',target:'目标node'})
        for number in range(300):entity('unrelated-'+str(number),'unrelated '+str(number))
        names,after=measured();self.assertEqual(set(names),{subject,target})
        self.assertLessEqual(after,before+50)
        self.assertEqual(len(self.fast._entity_names(self.scope)),302)
        self.index.rebuild();self.assertEqual(self.compare('路由host 目标node')['total'],1)
        other=self.store.create_scope(self.admin,'Other namespace')
        self.assertEqual(self.fast._entity_names(other,selected),{})

    def test_candidate_names_use_exact_assertion_revision_and_current_entity_head(self):
        import json
        original=self.store.create_entity(self.admin,self.scope,namespace='name-test',external_key='old',type_key='host',name='old subject',operation_id='old-entity')['entity_id']
        current=self.store.create_entity(self.admin,self.scope,namespace='name-test',external_key='new',type_key='host',name='new subject',operation_id='new-entity')['entity_id']
        fact,source=self.add('old-proof',subject_id=original,predicate='online',object_value={'type':'boolean','value':True})
        self.store.accept(self.admin,self.scope,fact['assertion_id'],assertion_revision=1,expected_assertion_revision=1,
            expected_acceptance_revision=0,reason='Synthetic old knowledge',operation_id='accept-name-old')
        self.store.revise_assertion(self.admin,self.scope,fact['assertion_id'],body={'text':'new-proof','subject_id':current,'predicate':'online','object_value':{'type':'boolean','value':True}},
            source_id=source['source_id'],source_revision=1,expected_revision=1,reason='Synthetic new subject',operation_id='revise-name')
        self.store.revise_entity(self.admin,self.scope,original,name='renamed subject',description='',expected_revision=1,
            reason='Synthetic current name',operation_id='rename-name')
        self.index.rebuild()
        self.assertEqual(self.fast._entity_names(self.scope,json.dumps([[fact['assertion_id'],1]])),{original:'renamed subject'})
        self.assertEqual(self.fast._entity_names(self.scope,json.dumps([[fact['assertion_id'],2]])),{current:'new subject'})
        self.assertEqual(self.compare('renamed',layer='L3')['items'][0]['revision'],1)
        self.assertEqual(self.compare('new-proof',layer='L2')['items'][0]['revision'],2)
        self.assertEqual(self.compare('renamed',layer='L2')['total'],0)
        self.assertEqual(self.fast._entity_names(self.scope,'[]'),{})

    def test_nonlexical_and_structural_scans_do_not_load_or_normalize_entity_names(self):
        subject=self.store.create_entity(self.admin,self.scope,namespace='name-test',external_key='structural',
            type_key='host',name='Current structural name',operation_id='structural-entity')['entity_id']
        fact,_=self.add('canonical evidence',subject_id=subject,predicate='online',object_value={'type':'boolean','value':True})
        self.store.accept(self.admin,self.scope,fact['assertion_id'],assertion_revision=1,
            expected_assertion_revision=1,expected_acceptance_revision=0,reason='Synthetic acceptance',operation_id='structural-accept')
        expected={}
        with self.store.transaction(read_only=True):
            for layer in ('L2','L3'):
                expected[layer]=self.fast._eligible(self.agent,self.scope,layer,None)
            before=self.store.db.total_changes
            with patch.object(Retrieval,'_entity_names',side_effect=AssertionError('Nonlexical scan read entity names')), \
                 patch('seraph_platform.retrieval.normalized',side_effect=AssertionError('Nonlexical scan built search text')):
                for layer in ('L2','L3'):
                    self.assertEqual(self.fast._eligible(self.agent,self.scope,layer,None),expected[layer])
                    rows=self.fast._eligible(self.agent,self.scope,layer,None,
                        _promotion_conflicts=True,_subject_id=subject)
                    self.assertEqual([r['assertion_id'] for r in rows],[fact['assertion_id']])
                    self.assertEqual(rows[0]['score'],0)
            self.assertEqual(self.store.db.total_changes,before)
