"""Preparation preserves active edge identities without making truth decisions."""
from dataclasses import FrozenInstanceError
import unittest
from seraph_platform.read_evidence_metadata import EvidenceMetadata,prepare_evidence_metadata
from seraph_platform.retrieval import Retrieval
import test_retrieval as fixtures
import test_evidence_withdrawals as withdrawals


class EvidenceMetadataTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.RetrievalTests();self.f.setUp();self.addCleanup(self.f.doCleanups)

    def prepare(self,store=None):
        store=store or self.f.store;before=store.db.total_changes
        with store.transaction(read_only=True):result=list(prepare_evidence_metadata(store))
        self.assertEqual(store.db.total_changes,before)
        return {(row.assertion_id,row.assertion_revision):row for row in result}

    def test_single_shared_command_and_multi_source_edges_count_physical_active_identities(self):
        f=self.f;a,one=f.add('memory alpha');b,two=f.add('memory beta')
        f.store.create_assertion(f.admin,f.scope,body={'text':'memory alpha'},source_id=one['source_id'],source_revision=1,operation_id='metadata-shared-command')
        first=self.prepare()[(a['assertion_id'],1)]
        self.assertEqual((first.edge_count,first.source_id,first.source_revision),(1,one['source_id'],1))
        f.store.create_assertion(f.admin,f.scope,body={'text':'memory alpha'},source_id=two['source_id'],source_revision=1,operation_id='metadata-second-source')
        current=self.prepare()
        self.assertEqual(current[(a['assertion_id'],1)],EvidenceMetadata(f.scope,a['assertion_id'],1,2,None,None))
        self.assertEqual(current[(b['assertion_id'],1)].source_id,two['source_id'])
        self.assertEqual(len(current),2)
        with self.assertRaises(FrozenInstanceError):first.edge_count=0

    def test_source_head_change_is_not_mistaken_for_edge_identity_or_eligibility(self):
        f=self.f;a,source=f.add('memory retained')
        before=self.prepare()
        f.store.record_source(f.admin,f.scope,system='test',external_id='1',content='Synthetic changed source',expected_revision=1,operation_id='metadata-source-change')
        self.assertEqual(self.prepare(),before)
        self.assertEqual(Retrieval(f.store).search(f.agent,f.scope,query='memory')['total'],0)
        self.assertEqual(before[(a['assertion_id'],1)].source_revision,1)

    def test_same_source_id_at_two_revisions_is_not_collapsed_to_one_edge(self):
        f=self.f;a,source=f.add('memory same identity')
        updated=f.store.record_source(f.admin,f.scope,system='test',external_id='1',content='Synthetic newer source',expected_revision=1,operation_id='metadata-next-source')
        f.store.create_assertion(f.admin,f.scope,body={'text':'memory same identity'},source_id=updated['source_id'],source_revision=2,operation_id='metadata-new-edge-version')
        row=self.prepare()[(a['assertion_id'],1)]
        self.assertEqual(row,EvidenceMetadata(f.scope,a['assertion_id'],1,2,None,None))
        result=Retrieval(f.store).search(f.agent,f.scope,query='memory')
        self.assertEqual(result['items'][0]['evidence'],[{'source_id':source['source_id'],'source_revision':2}])

    def test_current_and_historical_assertion_revisions_are_both_prepared(self):
        f=self.f;a,source=f.add('memory old')
        f.store.revise_assertion(f.admin,f.scope,a['assertion_id'],body={'text':'memory new'},source_id=source['source_id'],source_revision=1,expected_revision=1,reason='Synthetic revision',operation_id='metadata-revise')
        rows=self.prepare();self.assertEqual(set(rows),{(a['assertion_id'],1),(a['assertion_id'],2)})
        self.assertTrue(all(row.edge_count==1 and row.source_id==source['source_id'] for row in rows.values()))
        reader=f.store.open_reader();self.addCleanup(reader.close);self.assertEqual(self.prepare(reader),rows)

    def test_withdrawn_last_contribution_keeps_zero_edge_revision_without_retained_identity(self):
        w=withdrawals.WithdrawalTests();w.setUp();self.addCleanup(w.doCleanups)
        _,key,contribution=w.auto()
        before=self.prepare(w.f.store)[(key,1)];self.assertEqual(before.edge_count,1)
        w.apply(contribution)
        after=self.prepare(w.f.store)[(key,1)]
        self.assertEqual(after,EvidenceMetadata(w.f.scope,key,1,0,None,None))
        self.assertEqual(w.f.store.db.execute('SELECT count(*) FROM assertion_evidence WHERE assertion_id=?',(key,)).fetchone()[0],1)

    def test_generator_cannot_start_or_resume_outside_its_managed_snapshot(self):
        f=self.f;f.add('memory one');f.add('memory two')
        with self.assertRaises(ValueError):next(prepare_evidence_metadata(f.store))
        with f.store.transaction(read_only=True):
            iterator=prepare_evidence_metadata(f.store);next(iterator)
        with f.store.transaction(read_only=True):
            with self.assertRaises(ValueError):next(iterator)

    def test_invalid_identity_shape_fails_without_including_source_content(self):
        for count,source,version in ((True,'source',1),(1,None,1),(1,'source',True),(0,'source',1),(2,'source',1)):
            with self.assertRaisesRegex(ValueError,'^Invalid prepared evidence identity.$'):
                EvidenceMetadata('scope','assertion',1,count,source,version)
