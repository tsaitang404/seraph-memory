"""Differential exact-revision vector reads across bounded batches."""
import unittest
from unittest.mock import patch
from test_vector_index import VectorTests
from seraph_platform.vectors import VectorIndex


def individual_rows(index, scope, records, generation):
    for record in records:
        row=index.store.db.execute(
            'SELECT * FROM assertion_vectors WHERE scope_id=? AND assertion_id=? '
            'AND assertion_revision=? AND embedding_generation=?',
            (scope,record['assertion_id'],record['revision'],generation)).fetchone()
        yield record,row


class VectorBatchReadTests(unittest.TestCase):
    def setUp(self):
        self.f=VectorTests()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)

    def test_full_native_rankings_match_individual_reads_across_batches(self):
        f=self.f
        facts=[f.dog,f.cat]+[f.add('dog companion '+str(i))[0] for i in range(65)]
        for number,fact in enumerate(facts):
            f.build(fact,operation='batch-vector-'+str(number))
            f.store.accept(f.admin,f.scope,fact['assertion_id'],assertion_revision=1,
                           expected_assertion_revision=1,expected_acceptance_revision=0,
                           reason='Synthetic fixture',operation_id='batch-accept-'+str(number))
        before=f.store.db.total_changes
        for layer in ('L2','L3'):
            for hybrid in (False,True):
                def search():
                    if hybrid:
                        return f.index.hybrid_search(f.agent,f.scope,query='dog',layer=layer,
                                                     limit=50,candidate_limit=60,use_semantic=True)
                    return f.index.search(f.agent,f.scope,query='dog',layer=layer,limit=50)
                with patch.object(VectorIndex,'_vector_rows',individual_rows):
                    expected=search()
                statements=[]
                f.store.db.set_trace_callback(statements.append)
                try:
                    self.assertEqual(search(),expected)
                finally:
                    f.store.db.set_trace_callback(None)
                self.assertEqual(sum('JOIN assertion_vectors v' in sql for sql in statements),2)
                self.assertEqual(f.store.db.total_changes,before)

    def test_empty_missing_revision_generation_and_scope_match_old_lookup(self):
        f=self.f;f.build()
        other_scope=f.store.create_scope(f.admin,'Other synthetic scope')
        records=[{'assertion_id':f.dog['assertion_id'],'revision':1},
                 {'assertion_id':f.dog['assertion_id'],'revision':2},
                 {'assertion_id':f.cat['assertion_id'],'revision':1}]
        before=f.store.db.total_changes
        for scope in (f.scope,other_scope):
            for generation in (1,2):
                for batch in ([],records):
                    def materialize(iterator):
                        return [(record,dict(row) if row is not None else None) for record,row in iterator]
                    self.assertEqual(materialize(f.index._vector_rows(scope,batch,generation)),
                                     materialize(individual_rows(f.index,scope,batch,generation)))
        self.assertEqual(f.store.db.total_changes,before)


def load_tests(loader,tests,pattern):
    return loader.loadTestsFromTestCase(VectorBatchReadTests)
