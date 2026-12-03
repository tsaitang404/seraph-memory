"""Only a matching immutable complete-result anchor can skip unchanged bytes."""
from dataclasses import replace
from unittest.mock import patch
import sys,unittest
import test_read_result_merge as fixtures
import test_read_l2_source_refresh as native
from seraph_platform import read_result_codec as codec
from seraph_platform.read_result_merge import merge_revalidated
from seraph_platform.read_result_proofs import ResultBlockProofs,identifier_fingerprint
from seraph_platform.retrieval_projection import _Projection,L2ResultProjections,ProjectionUnavailable
from seraph_platform.retrieval import results_digest
from seraph_platform.read_l2_source_refresh import L2SourceRefresh


class UnchangedMergeTests(unittest.TestCase):
    def setUp(self):self.f=fixtures.ResultMergeTests();self.rows=self.f.rows()

    def projection(self,name):
        prior=self.f.projection(self.rows,'json' if name=='zstd' else name)
        if name=='zstd':prior=replace(prior,codec='zstd',batches=tuple(codec.zstd_compress(data,b'') for data in prior.batches))
        return prior

    def test_disjoint_or_empty_selection_skips_all_decode_and_keeps_old_authority(self):
        for name in ('json','zlib',*(('zstd',) if codec.preferred_codec()=='zstd' else ())):
            prior=self.projection(name);proofs=ResultBlockProofs.capture(prior)
            for selected in ((),('absent',)):
                with self.subTest(codec=name,selected=selected):
                    with patch.object(_Projection,'raw_block',side_effect=AssertionError('Unchanged bytes need no decode')), \
                         patch('seraph_platform.read_result_merge.hashlib.sha256',side_effect=AssertionError('Unchanged anchored digest needs no rehash')):
                        result=merge_revalidated(prior,selected,[],max_bytes=1024*1024,block_proofs=proofs,_with_facts=True)
                    merged=result.projection
                    self.assertIs(merged.version,prior.version);self.assertIs(merged.evaluated_at,prior.evaluated_at)
                    self.assertIs(merged.next_transition,prior.next_transition)
                    self.assertEqual(merged.page(0,200),self.rows);self.assertEqual(merged.result_hash,results_digest(self.rows))
                    self.assertTrue(all(a is b for a,b in zip(merged.batches,prior.batches)))
                    self.assertFalse(proofs.matches(merged));self.assertTrue(result.block_proofs.matches(merged))
                    self.assertEqual(result.block_proofs.blocks,ResultBlockProofs.capture(merged).blocks)

    def test_actual_cost_is_recounted_even_when_advisory_fields_are_forged(self):
        prior=replace(self.projection('zlib'),cost=0);proofs=ResultBlockProofs.capture(prior)
        actual=512+sys.getsizeof(prior.dictionary)+sum(L2ResultProjections._cost(data,size) for data,size in zip(prior.batches,prior.raw_lengths))
        self.assertIsNone(merge_revalidated(prior,(),[],max_bytes=actual-1,block_proofs=proofs))
        result=merge_revalidated(prior,(),[],max_bytes=actual,block_proofs=replace(proofs,accounted_bytes=0),_with_facts=True)
        self.assertEqual(result.projection.cost,actual)
        self.assertEqual(result.block_proofs.accounted_bytes,ResultBlockProofs.capture(result.projection).accounted_bytes)
        self.assertIsNone(merge_revalidated(prior,(),[],max_bytes=actual,block_proofs=proofs,max_work_bytes=512))

    def test_missing_or_mismatched_anchors_still_detect_corrupt_digest(self):
        prior=self.projection('zlib');proofs=ResultBlockProofs.capture(prior)
        bad=replace(prior,result_hash='0'*64)
        for supplied in (None,proofs):
            with self.assertRaises(ProjectionUnavailable):merge_revalidated(bad,(),[],max_bytes=1024*1024,block_proofs=supplied)
        prior.__dict__['batches']=(b'invalid',*prior.batches[1:])
        with self.assertRaises(ProjectionUnavailable):merge_revalidated(prior,(),[],max_bytes=1024*1024,block_proofs=proofs)

    def test_fingerprint_false_positive_falls_back_without_deleting_another_id(self):
        prior=self.projection('zlib');proofs=ResultBlockProofs.capture(prior)
        import json
        with patch('seraph_platform.read_result_proofs.identifier_fingerprint',return_value=identifier_fingerprint(self.rows[0]['assertion_id'])), \
             patch('seraph_platform.read_result_merge.json.loads',wraps=json.loads) as decode:
            merged=merge_revalidated(prior,('absent',),[],max_bytes=1024*1024,block_proofs=proofs)
        self.assertGreater(decode.call_count,0);self.assertEqual(merged.page(0,200),self.rows)

    def test_real_delete_and_new_insertion_do_not_take_unchanged_branch(self):
        prior=self.projection('zlib');proofs=ResultBlockProofs.capture(prior)
        for selected,records in (((self.rows[0]['assertion_id'],),[]),(('new',),[{'assertion_id':'new','score':99,'body':{'text':'Synthetic insertion'}}])):
            result=merge_revalidated(prior,selected,records,max_bytes=1024*1024,block_proofs=proofs)
            expected=sorted([r for r in self.rows if r['assertion_id'] not in selected]+records,key=lambda r:(-r['score'],r['assertion_id']))
            self.assertEqual(result.page(0,200),expected);self.assertEqual(result.result_hash,results_digest(expected))
            self.assertNotEqual(result.result_hash,prior.result_hash)

    def test_seeded_mixed_empty_disjoint_and_changed_cases_match_full_reference(self):
        import random
        rng=random.Random(83)
        for iteration in range(40):
            rows=self.f.rows(rng.randrange(0,160));ids=[r['assertion_id'] for r in rows]+['new-a','new-b']
            selected=tuple(rng.sample(ids,min(len(ids),rng.randrange(0,7))))
            records=[{'assertion_id':key,'score':rng.randrange(0,8),'body':{'text':'Synthetic '+str(iteration)}} for key in selected if rng.randrange(3)==0]
            expected=sorted([r for r in rows if r['assertion_id'] not in selected]+records,key=lambda r:(-r['score'],r['assertion_id']))
            for name in ('json','zlib',*(('zstd',) if codec.preferred_codec()=='zstd' else ())):
                prior=self.f.projection(rows,'json' if name=='zstd' else name)
                if name=='zstd':prior=replace(prior,codec='zstd',batches=tuple(codec.zstd_compress(data,b'') for data in prior.batches))
                proof=ResultBlockProofs.capture(prior)
                merged=merge_revalidated(prior,selected,records,max_bytes=1024*1024,block_proofs=proof,_with_facts=True)
                self.assertEqual(merged.projection.page(0,200),expected);self.assertEqual(merged.projection.result_hash,results_digest(expected))
                self.assertTrue(merged.block_proofs.matches(merged.projection))

    def test_native_unrelated_source_change_revalidates_before_rebinding(self):
        h=native.L2SourceRefreshTests();h.setUp();self.addCleanup(h.doCleanups)
        with h.reader.transaction(read_only=True):old=L2SourceRefresh.capture(h.api,h.f.agent,h.f.scope,query='alpha')
        h.advance(2)
        with h.reader.transaction(read_only=True):
            with patch.object(h.api,'_eligible',wraps=h.api._eligible) as gate, \
                 patch.object(_Projection,'raw_block',side_effect=AssertionError('No query-result bytes changed')):
                current=old.refresh(h.f.agent)
            self.assertIsNotNone(current);self.assertEqual(gate.call_count,1)
            self.assertTrue(gate.call_args.kwargs['_assertion_ids'])
            self.assertEqual(current.projection.result_hash,old.projection.result_hash)
            self.assertNotEqual(current.projection.version.data_version,old.projection.version.data_version)
            expected=h.api.search(h.f.agent,h.f.scope,query='alpha')['items']
            self.assertEqual(current.projection.page(0,100),expected)
            self.assertTrue(current.block_proofs.matches(current.projection))
        self.assertEqual(h.reader.db.total_changes,0)
