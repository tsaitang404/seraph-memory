"""Optional block facts never replace native eligibility or raw digest checks."""
from dataclasses import replace
from unittest.mock import patch
import json,unittest
import test_read_result_merge as fixtures
from seraph_platform.read_result_proofs import ResultBlockProofs
from seraph_platform.read_result_merge import merge_revalidated
from seraph_platform.retrieval_projection import ProjectionUnavailable
from seraph_platform.retrieval import results_digest


class ResultProofTests(unittest.TestCase):
    def setUp(self):self.f=fixtures.ResultMergeTests();self.rows=self.f.rows();self.old=self.f.projection(self.rows,'zlib')

    def test_owned_unchanged_blocks_skip_json_decode_and_retain_digest(self):
        facts=ResultBlockProofs.capture(self.old);self.assertIsNotNone(facts)
        with patch('seraph_platform.read_result_merge.json.loads',side_effect=AssertionError('Unchanged blocks need no JSON decode')):
            merged=merge_revalidated(self.old,(),[],max_bytes=1024*1024,block_proofs=facts)
        self.assertEqual(merged.result_hash,self.old.result_hash);self.assertTrue(facts.matches(merged) is False)
        refreshed=ResultBlockProofs.capture(merged,previous=facts)
        self.assertIsNotNone(refreshed)
        for a,b in zip(facts.blocks,refreshed.blocks):self.assertIs(a,b)

    def test_selected_delete_and_new_insertion_match_complete_records(self):
        facts=ResultBlockProofs.capture(self.old)
        selected=('0000','0064','new');new=[{'assertion_id':'new','score':2,'body':{'text':'Newly eligible'}}]
        expected=sorted([row for row in self.rows if row['assertion_id'] not in selected]+new,key=lambda row:(-row['score'],row['assertion_id']))
        native=json.loads
        with patch('seraph_platform.read_result_merge.json.loads',wraps=native) as decode:
            merged=merge_revalidated(self.old,selected,new,max_bytes=1024*1024,block_proofs=facts)
        self.assertLess(decode.call_count,len(self.old.batches));self.assertEqual(merged.page(0,200),expected)
        self.assertEqual(merged.result_hash,results_digest(expected))
        self.assertIsNotNone(ResultBlockProofs.capture(merged,previous=facts))

    def test_mismatched_facts_fall_back_and_corruption_is_still_rejected(self):
        facts=ResultBlockProofs.capture(self.old)
        other=self.f.projection(self.rows,'zlib');self.assertFalse(facts.matches(other))
        native=json.loads
        with patch('seraph_platform.read_result_merge.json.loads',wraps=native) as decode:
            merged=merge_revalidated(other,(),[],max_bytes=1024*1024,block_proofs=facts)
        self.assertEqual(decode.call_count,len(other.batches));self.assertEqual(merged.result_hash,other.result_hash)
        for bad in (replace(self.old,result_hash='0'*64),replace(self.old,batches=(b'invalid',*self.old.batches[1:]))):
            with self.assertRaises(ProjectionUnavailable):merge_revalidated(bad,(),[],max_bytes=1024*1024,block_proofs=facts)
            with self.assertRaises(ProjectionUnavailable):ResultBlockProofs.capture(bad,previous=facts)

    def test_collision_budgets_and_invalid_order_disable_optional_facts(self):
        with patch('seraph_platform.read_result_proofs.identifier_fingerprint',return_value=42):self.assertIsNone(ResultBlockProofs.capture(self.old))
        self.assertIsNone(ResultBlockProofs.capture(self.old,max_bytes=512));self.assertIsNone(ResultBlockProofs.capture(self.old,max_work_bytes=512))
        for kwargs in ({'max_bytes':True},{'max_work_bytes':511}):
            with self.assertRaises(ValueError):ResultBlockProofs.capture(self.old,**kwargs)
        with self.assertRaises(ProjectionUnavailable):ResultBlockProofs.capture(self.f.projection(list(reversed(self.rows))))
        duplicate=[self.rows[0],{**self.rows[0],'score':0}]
        self.assertIsNone(ResultBlockProofs.capture(self.f.projection(duplicate)))

    def test_fast_path_order_moves_and_empty_all_removed_are_complete(self):
        facts=ResultBlockProofs.capture(self.old)
        for selected,new in ((tuple(row['assertion_id'] for row in self.rows),[]),(('0129',),[{'assertion_id':'0129','score':99}]),(('new',),[{'assertion_id':'new','score':0}])):
            merged=merge_revalidated(self.old,selected,new,max_bytes=1024*1024,block_proofs=facts)
            expected=sorted([row for row in self.rows if row['assertion_id'] not in selected]+new,key=lambda row:(-row['score'],row['assertion_id']))
            self.assertEqual(merged.page(0,200),expected);self.assertEqual(merged.result_hash,results_digest(expected))
            self.assertIsNotNone(ResultBlockProofs.capture(merged,previous=facts))
