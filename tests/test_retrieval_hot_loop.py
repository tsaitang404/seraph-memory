"""Single-term specialization retains full general matching/count semantics."""
from unittest.mock import patch
import unittest
from seraph_platform import PlatformError
from seraph_platform.retrieval import Retrieval,results_digest
from seraph_platform.read_payload_index import ReadPayloadIndex
from seraph_platform.read_evidence_index import ReadEvidenceIndex
import test_retrieval as fixtures


class GeneralTerms(list):pass


class RetrievalHotLoopTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.RetrievalTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        f=self.f
        self.claim,self.source=f.add('memory aaaaaa Straße 中文 a\0b')
        self.second=f.store.create_assertion(f.admin,f.scope,body={'text':'memory aa 中文 a\0b'},source_id=self.source['source_id'],source_revision=1,operation_id='shared-evidence')
        other=f.store.record_source(f.admin,f.scope,system='other',external_id='one',content='Synthetic secondary source',operation_id='other-source')
        f.store.create_assertion(f.admin,f.scope,body={'text':'memory aaaaaa Straße 中文 a\0b'},source_id=other['source_id'],source_revision=1,operation_id='other-evidence')
        f.add('memory protected',qualifiers={'password':'synthetic-only'})
        ReadPayloadIndex(f.store).rebuild();ReadEvidenceIndex(f.store).rebuild()
        self.reader=f.store.open_reader();self.addCleanup(self.reader.close)

    def test_single_term_and_general_iterable_produce_identical_complete_records(self):
        f=self.f
        for prepared in (False,True):
            api=Retrieval(self.reader,prepared_bodies=prepared)
            with self.reader.transaction(read_only=True):
                for term in ('memory','aa','ss','中文','a\0b','\0','absent',''):
                    expected=api._eligible(f.agent,f.scope,'L2',None,GeneralTerms([term]))
                    for terms in ([term],(term,)):
                        with self.subTest(prepared=prepared,term=term,container=type(terms).__name__):
                            actual=api._eligible(f.agent,f.scope,'L2',None,terms)
                            self.assertEqual(actual,expected);self.assertEqual(results_digest(actual),results_digest(expected))
                actual=api._eligible(f.agent,f.scope,'L2',None,['aa'])
                row=next(r for r in actual if r['assertion_id']==self.claim['assertion_id'])
                self.assertEqual(row['score'],3)
        self.assertEqual(self.reader.db.total_changes,0)

    def test_evidence_order_and_caller_mutation_do_not_alias_another_row_or_read(self):
        f=self.f;api=Retrieval(self.reader,prepared_bodies=True)
        first=api.search(f.agent,f.scope,query='memory',limit=50)
        before=api.search(f.agent,f.scope,query='memory',limit=50)
        multi=next(r for r in first['items'] if r['assertion_id']==self.claim['assertion_id'])
        self.assertEqual(len(multi['evidence']),2)
        self.assertEqual(multi['evidence'],sorted(multi['evidence'],key=lambda e:(e['source_id'],e['source_revision'])))
        single=next(r for r in first['items'] if r['assertion_id']==self.second['assertion_id'])
        self.assertIsNot(single['evidence'],multi['evidence'])
        self.assertIsNot(single['evidence'][0],next(e for e in multi['evidence'] if e['source_id']==self.source['source_id']))
        single['evidence'][0]['source_revision']=999;single['evidence'].append({'source_id':'caller-only','source_revision':1})
        self.assertEqual(len(multi['evidence']),2)
        self.assertEqual(api.search(f.agent,f.scope,query='memory',limit=50),before)
        self.assertEqual(self.reader.db.total_changes,0)

    def test_multiterm_empty_and_nonlexical_paths_keep_general_behavior(self):
        f=self.f;api=Retrieval(self.reader)
        with self.reader.transaction(read_only=True):
            for terms in ([],['memory','aa'],['absent','memory']):
                self.assertEqual(api._eligible(f.agent,f.scope,'L2',None,terms),api._eligible(f.agent,f.scope,'L2',None,GeneralTerms(terms)))
            self.assertTrue(all(r['score']==0 for r in api._eligible(f.agent,f.scope,'L2',None,None)))
        f.store.set_grants(f.admin,f.agent.principal_id,f.scope,[])
        with self.reader.transaction(read_only=True),patch.object(api,'_entity_names',side_effect=AssertionError('Authorize first')):
            with self.assertRaises(PlatformError) as error:api._eligible(f.agent,f.scope,'L2',None,['memory'])
        self.assertEqual(error.exception.code,'NOT_FOUND')
