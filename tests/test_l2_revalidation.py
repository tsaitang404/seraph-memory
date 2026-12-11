"""Bounded batch selectors retain all canonical native L2 eligibility gates."""
import unittest
import test_retrieval as fixtures
from seraph_platform import PlatformError
from seraph_platform.retrieval import Retrieval
from seraph_platform.core import request_authority


class L2RevalidationTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.RetrievalTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.items=[self.f.add('memory '+word)[0]['assertion_id'] for word in ('alpha','beta','gamma')]
        self.reader=self.f.store.open_reader();self.addCleanup(self.reader.close)
        self.api=Retrieval(self.reader)

    def records(self,ids=None,**kwargs):
        f=self.f
        return self.api._eligible(f.agent,f.scope,'L2',kwargs.pop('confidence',None),kwargs.pop('terms',['memory']),_assertion_ids=ids,**kwargs)

    def equivalent(self,ids,**kwargs):
        full=self.records(**kwargs);batch=self.records(ids,**kwargs)
        self.assertEqual(sorted(batch,key=lambda row:row['assertion_id']),sorted((record for record in full if record['assertion_id'] in ids),key=lambda row:row['assertion_id']))
        return batch

    def test_noncontiguous_selected_missing_empty_and_query_miss(self):
        with self.reader.transaction(read_only=True):
            self.assertEqual(len(self.equivalent((self.items[2],self.items[0],'missing'))),2)
            self.assertEqual(self.equivalent(()),[])
            self.assertEqual(self.equivalent(tuple(self.items),terms=['alpha'])[0]['assertion_id'],self.items[0])
        self.assertEqual(self.reader.db.total_changes,0)

    def test_source_revisions_and_review_retraction_are_rechecked(self):
        from seraph_platform.review import KnowledgeReview
        f=self.f
        f.store.record_source(f.admin,f.scope,system='test',external_id='1',content='Changed',expected_revision=1,operation_id='changed')
        KnowledgeReview(f.store).feedback(f.admin,f.scope,self.items[1],assertion_revision=1,kind='uncertain',reason='Synthetic review',operation_id='review')
        f.store.accept(f.admin,f.scope,self.items[2],assertion_revision=1,expected_assertion_revision=1,expected_acceptance_revision=0,status='retracted',reason='Synthetic withdrawal',operation_id='withdraw')
        with self.reader.transaction(read_only=True):
            batch=self.equivalent(tuple(self.items));self.assertNotIn(self.items[0],{row['assertion_id'] for row in batch})
            self.assertNotIn(self.items[2],{row['assertion_id'] for row in batch})
            self.assertEqual(self.equivalent(tuple(self.items),confidence=.9),[])

    def test_time_windows_and_prepared_fallback_still_use_native_rules(self):
        from datetime import datetime,timezone
        f=self.f;now=[1800000000.0];self.reader.clock=lambda:now[0]
        expiry=datetime.fromtimestamp(now[0]+1,timezone.utc).isoformat()
        item,_=f.add('memory temporary',valid_until=expiry);ids=(item['assertion_id'],)
        self.api=Retrieval(self.reader,prepared_bodies=True)
        with self.reader.transaction(read_only=True):
            windows=[];self.assertEqual(len(self.equivalent(ids,_time_windows=windows)),1);self.assertTrue(windows)
            now[0]+=1;self.assertEqual(self.equivalent(ids),[])

    def test_validation_requires_read_transaction_bounded_tuple_and_supported_layer(self):
        with self.assertRaises(ValueError):self.records(tuple(self.items))
        with self.reader.transaction(read_only=True):
            for ids in ([self.items[0]],(self.items[0],self.items[0]),('',),(None,),('x'*801,)):
                with self.assertRaises(ValueError):self.records(ids)
            with self.assertRaises(ValueError):self.records(tuple(self.items),_assertion_id=self.items[0])
            with self.assertRaises(ValueError):self.api._eligible(self.f.agent,self.f.scope,'L1',None,['memory'],_assertion_ids=tuple(self.items))
        with self.f.store.transaction(read_only=True),self.assertRaises(ValueError):
            Retrieval(self.f.store)._eligible(self.f.agent,self.f.scope,'L2',None,['memory'],_assertion_ids=tuple(self.items))

    def test_authorization_precedes_selection_and_is_never_bypassed(self):
        f=self.f
        with self.reader.transaction(read_only=True):
            with request_authority([f.scope],[]),self.assertRaises(PlatformError):self.records(tuple(self.items))
        f.store.set_grants(f.admin,f.agent.principal_id,f.scope,[])
        with self.reader.transaction(read_only=True),self.assertRaises(PlatformError):self.records(())

    def test_batch_does_not_run_single_assertion_loop(self):
        statements=[];self.reader.db.set_trace_callback(statements.append);self.addCleanup(self.reader.db.set_trace_callback,None)
        with self.reader.transaction(read_only=True):self.records(tuple(self.items))
        selections=[sql for sql in statements if 'a.id IN (SELECT value FROM json_each(' in sql]
        self.assertEqual(len(selections),1)

    def test_json_selection_avoids_variable_limit_without_truncation(self):
        ids=tuple('synthetic-missing-'+str(i) for i in range(1200))+tuple(self.items)
        with self.reader.transaction(read_only=True):
            self.assertEqual(len(self.equivalent(ids)),3)
            large=tuple(str(i).zfill(5)+'x'*795 for i in range(1400))
            with self.assertRaises(ValueError):self.records(large)

    def test_certified_prepared_body_and_evidence_keep_subset_equivalence(self):
        from seraph_platform.read_payload_index import ReadPayloadIndex
        from seraph_platform.read_evidence_index import ReadEvidenceIndex
        f=self.f
        self.assertTrue(ReadPayloadIndex(f.store).rebuild()['certified'])
        self.assertTrue(ReadEvidenceIndex(f.store).rebuild()['certified'])
        self.api=Retrieval(self.reader,prepared_bodies=True)
        with self.reader.transaction(read_only=True):
            self.assertTrue(ReadPayloadIndex(self.reader).ready_in_snapshot())
            self.assertTrue(ReadEvidenceIndex(self.reader).ready_in_snapshot())
            self.assertEqual(len(self.equivalent(tuple(self.items))),3)
        f.store.record_source(f.admin,f.scope,system='test',external_id='1',content='Changed source',expected_revision=1,operation_id='prepared-changed')
        with self.reader.transaction(read_only=True):
            self.assertTrue(ReadEvidenceIndex(self.reader).ready_in_snapshot())
            self.assertEqual(len(self.equivalent(tuple(self.items))),2)

    def test_authorized_foreign_scope_ids_do_not_leak_records(self):
        f=self.f;scope=f.store.create_scope(f.admin,'Other')
        f.store.set_grants(f.admin,f.agent.principal_id,scope,['read'])
        source=f.store.record_source(f.admin,scope,system='test',external_id='foreign',content='memory private',operation_id='foreign-source')
        item=f.store.create_assertion(f.admin,scope,body={'text':'memory private'},source_id=source['source_id'],source_revision=1,operation_id='foreign-fact')
        with self.reader.transaction(read_only=True):
            self.assertEqual(self.equivalent((item['assertion_id'],)),[])
