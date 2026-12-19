"""Optional native byte facts cannot replace authority or expand budgets."""
from dataclasses import replace
import json
import unittest
import uuid
from seraph_platform.read_result_proofs import EncodedBlockFacts,ResultBlockProofs
from seraph_platform.retrieval_projection import L2ResultProjections, ProjectionUnavailable
from seraph_platform.reader_version import ReaderDatabaseVersion
from seraph_platform.retrieval_time import TemporalEligibility
from seraph_platform.read_result_encoding import PreparedResultBody,materialize_record
from seraph_platform.read_result_codec import preferred_codec
from seraph_platform.read_result_merge import merge_revalidated
from seraph_platform.retrieval import results_digest
import test_retrieval_projection as fixtures


class EncodedRecordBlockFactsTests(unittest.TestCase):
    def setUp(self):
        self.h=fixtures.ProjectionTests();self.h.setUp();self.addCleanup(self.h.doCleanups)
        self.reader=self.h.reader
        self.rows=[{'assertion_id':str(uuid.UUID(int=i+1)), 'score':1,
                    'body':{'text':'Synthetic 中文 '+str(i), 'nested':{'body':None}}}
                   for i in range(64)]

    def capture(self,*,enabled=False,budget=4*1024*1024,work_budget=16*1024*1024,rows=None,codec='zlib'):
        builder=EncodedBlockFacts(encoded_records=enabled,max_bytes=budget,max_work_bytes=work_budget)
        cache=L2ResultProjections(max_bytes=1024*1024,compression_codec=codec)
        with self.reader.transaction(read_only=True):
            projection=cache.put('record-facts',ReaderDatabaseVersion.capture(self.reader),
                                 TemporalEligibility(self.reader.clock()),self.rows if rows is None else rows,
                                 _block_facts=builder)
        return projection,builder.finish(projection)

    def test_default_disabled_and_optional_records_equal_full_decode(self):
        old,ordinary=self.capture();projection,facts=self.capture(enabled=True)
        self.assertIsNotNone(ordinary);self.assertIsNotNone(facts)
        self.assertIsNone(ordinary.record_views(old,0,old.raw_block(0)))
        views=facts.record_views(projection,0,projection.raw_block(0))
        self.assertEqual([json.loads(view.tobytes()) for _,view in views],self.rows)
        self.assertTrue(all(view.readonly for _,view in views))
        self.assertEqual(old.result_hash,projection.result_hash)
        for anchor in (None,[]):
            changed=replace(facts,record_anchors=anchor)
            self.assertFalse(changed.matches(projection))
        self.assertLessEqual(facts.accounted_bytes,4*1024*1024)
        independent=ResultBlockProofs.capture(projection,previous=facts)
        self.assertIsNotNone(independent)
        self.assertEqual([json.loads(view.tobytes()) for _,view in independent.record_views(projection,0,projection.raw_block(0))],self.rows)
        self.assertEqual(self.reader.db.total_changes,0)

    def test_optional_table_declines_before_evicting_existing_block_proof(self):
        old,ordinary=self.capture()
        projection,facts=self.capture(enabled=True,budget=ordinary.accounted_bytes)
        self.assertIsNotNone(facts)
        self.assertLessEqual(facts.accounted_bytes,ordinary.accounted_bytes)
        self.assertIsNone(facts.blocks[0].encoded_records)
        self.assertIsNone(facts.record_views(projection,0,projection.raw_block(0)))
        self.assertEqual(projection.result_hash,old.result_hash)

    def test_small_work_budget_keeps_full_block_facts_without_optional_capture(self):
        projection,facts=self.capture(enabled=True,work_budget=65536)
        self.assertIsNotNone(facts);self.assertTrue(facts.matches(projection))
        self.assertIsNone(facts.blocks[0].encoded_records)
        self.assertEqual(projection.page(0,64),self.rows)

    def test_mutated_table_and_wrong_raw_block_fail_closed(self):
        projection,facts=self.capture(enabled=True);raw=projection.raw_block(0)
        with self.assertRaises(ProjectionUnavailable):facts.record_views(projection,0,raw[:-1]+b'x')
        with self.assertRaises(ProjectionUnavailable):facts._record_atoms(facts.blocks[0],raw[:-1]+b'x')
        fact=facts.blocks[0]
        object.__setattr__(fact,'encoded_records',b'x'*len(fact.encoded_records))
        self.assertFalse(facts.matches(projection))
        with self.assertRaises(ProjectionUnavailable):facts.record_views(projection,0,raw)
        rebuilt=ResultBlockProofs.capture(projection,previous=facts)
        self.assertIsNotNone(rebuilt);self.assertTrue(rebuilt.matches(projection))
        self.assertIsNone(rebuilt.record_views(projection,0,raw))
        self.assertEqual(projection.page(0,64),self.rows)

    def test_anchored_survivors_keep_identity_fingerprints_without_reparsing(self):
        from unittest.mock import patch
        from seraph_platform import read_result_proofs as proof_module
        projection,facts=self.capture(enabled=True)
        selected=(self.rows[20]['assertion_id'],)
        with patch('seraph_platform.read_result_merge.uuid.UUID',side_effect=AssertionError('No survivor UUID parsing')):
            with patch.object(proof_module,'identifier_fingerprint',wraps=proof_module.identifier_fingerprint) as fingerprint:
                result=merge_revalidated(projection,selected,[],max_bytes=1024*1024,block_proofs=facts,_with_facts=True)
                self.assertEqual(fingerprint.call_count,1)  # Only the requested impact selector.
        expected=[row for row in self.rows if row['assertion_id'] not in selected]
        self.assertEqual(result.projection.page(0,64),expected)
        self.assertEqual(result.projection.result_hash,results_digest(expected))
        independent=ResultBlockProofs.capture(result.projection)
        for actual,reference in zip(result.block_proofs.blocks,independent.blocks):
            self.assertEqual((actual.first,actual.last,actual.count,actual.raw_digest,actual.fingerprints),
                             (reference.first,reference.last,reference.count,reference.raw_digest,reference.fingerprints))
        self.assertIsNotNone(result.block_proofs.record_views(result.projection,0,result.projection.raw_block(0)))

    def test_compact_atom_fingerprint_shape_corruption_is_not_used(self):
        projection,facts=self.capture(enabled=True);fact=facts.blocks[0]
        for value in (None,b'x',bytearray(fact.fingerprints)):
            broken=replace(fact,fingerprints=value)
            with self.assertRaises(ProjectionUnavailable):facts._record_atoms(broken,projection.raw_block(0))

    def test_legacy_ids_unsupported_scores_and_false_indices_never_guess(self):
        for change in ({'assertion_id':'legacy-id'},{'score':65536}):
            rows=[{**self.rows[0],**change}]
            projection,facts=self.capture(enabled=True,rows=rows)
            self.assertIsNotNone(facts)
            self.assertIsNone(facts.record_views(projection,0,projection.raw_block(0)))
            self.assertEqual(projection.page(0,1),[materialize_record(row) for row in rows])
        projection,facts=self.capture(enabled=True)
        for index in (True,-1,1):
            with self.assertRaises(ValueError):facts.record_views(projection,index,projection.raw_block(0))
        with self.assertRaises(ValueError):EncodedBlockFacts(encoded_records=1)

    def test_native_encoding_records_boundaries_once_including_compound_metadata(self):
        from unittest.mock import patch
        from seraph_platform import read_result_encoding as encoding
        rows=[{**row,'aaa_metadata':{'body':None},
               'body':PreparedResultBody(json.dumps(row['body'],ensure_ascii=False,sort_keys=True,separators=(',',':')))}
              for row in self.rows]
        expected=[materialize_record(row) for row in rows]
        with patch('seraph_platform.read_encoded_records.PackedRecordSlices.capture',side_effect=AssertionError('No second encoding')):
            with patch.object(encoding,'encode_result_batch',wraps=encoding.encode_result_batch) as encode:
                projection,facts=self.capture(enabled=True,rows=rows)
        self.assertEqual(encode.call_count,len(rows))
        self.assertEqual(projection.page(0,64),expected)
        self.assertEqual(projection.result_hash,results_digest(expected))
        self.assertEqual([json.loads(view.tobytes()) for _,view in facts.record_views(projection,0,projection.raw_block(0))],expected)

    def test_one_pass_encoder_retains_single_use_and_canonical_constraints(self):
        encoder=json.JSONEncoder(ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False)
        builder=EncodedBlockFacts(encoded_records=True)
        with self.assertRaises(ValueError):builder.encode_and_observe(self.rows,encoder)
        builder._begin()
        for rows,enc in (([],encoder),(self.rows*2,encoder),(self.rows,json.JSONEncoder())):
            with self.assertRaises(ValueError):builder.encode_and_observe(rows,enc)
        raw=builder.encode_and_observe(self.rows,encoder)
        self.assertEqual(json.loads(raw),self.rows)
        self.assertEqual(len(builder._facts),1)
        self.assertIsNone(builder.finish(None))
        with self.assertRaises(ValueError):builder.encode_and_observe(self.rows,encoder)

    def test_encoded_merge_deletes_updates_inserts_without_body_decode(self):
        from unittest.mock import patch
        rows=[{**self.rows[i%64],'assertion_id':str(uuid.UUID(int=i+1))} for i in range(150)]
        projection,facts=self.capture(enabled=True,rows=rows)
        selected=(rows[0]['assertion_id'],rows[70]['assertion_id'],rows[149]['assertion_id'],str(uuid.UUID(int=1000)))
        replacements=[{**rows[70],'score':3,'body':{'text':'changed'}},
                      {'assertion_id':selected[-1],'score':0,'body':{'text':'inserted'}}]
        expected=sorted([r for r in rows if r['assertion_id'] not in selected]+replacements,
                        key=lambda r:(-r['score'],r['assertion_id']))
        with patch('seraph_platform.read_result_merge.json.loads',side_effect=AssertionError('No body decoding')):
            result=merge_revalidated(projection,selected,replacements,max_bytes=1024*1024,block_proofs=facts,_with_facts=True)
        self.assertEqual(result.projection.page(0,200),expected)
        self.assertEqual(result.projection.result_hash,results_digest(expected))
        self.assertTrue(result.block_proofs.matches(result.projection))
        for index in range(len(result.projection.batches)):
            views=result.block_proofs.record_views(result.projection,index,result.projection.raw_block(index))
            self.assertIsNotNone(views)
            self.assertEqual([json.loads(view.tobytes()) for _,view in views],
                             json.loads(result.projection.raw_block(index)))
        next_selected=(expected[30]['assertion_id'],)
        with patch('seraph_platform.read_result_merge.json.loads',side_effect=AssertionError('Still no body decoding')):
            again=merge_revalidated(result.projection,next_selected,[],max_bytes=1024*1024,
                                    block_proofs=result.block_proofs,_with_facts=True)
        self.assertEqual(again.projection.page(0,200),[r for r in expected if r['assertion_id'] not in next_selected])
        independent=ResultBlockProofs.capture(result.projection)
        self.assertIsNotNone(independent)
        self.assertIs(result.projection.version,projection.version)
        self.assertEqual(self.reader.db.total_changes,0)

    def test_encoded_merge_seeded_differential_and_small_work_fallback(self):
        import random
        rng=random.Random(93)
        for case in range(20):
            rows=[{'assertion_id':str(uuid.UUID(int=i+1)),'score':rng.randrange(8),
                   'body':{'text':'Unicode 中文 \\"body\\" '+str(i),'nested':[None,{'body':i}]}}
                  for i in range(130)]
            rows.sort(key=lambda r:(-r['score'],r['assertion_id']))
            selected=tuple(r['assertion_id'] for r in rows if rng.randrange(4)==0)+(str(uuid.UUID(int=1000)),)
            replacements=[{'assertion_id':key,'score':rng.randrange(10),'body':{'text':'replacement'}}
                          for key in selected if rng.randrange(3)]
            expected=sorted([r for r in rows if r['assertion_id'] not in selected]+replacements,
                            key=lambda r:(-r['score'],r['assertion_id']))
            projection,facts=self.capture(enabled=True,rows=rows,codec=preferred_codec() if case%2 else 'zlib')
            for work in (65536,16*1024*1024):
                result=merge_revalidated(projection,selected,replacements,max_bytes=1024*1024,
                                         max_work_bytes=work,block_proofs=facts,_with_facts=True)
                self.assertIsNotNone(result)
                self.assertEqual(result.projection.page(0,200),expected)
                self.assertEqual(result.projection.result_hash,results_digest(expected))

    def test_encoded_merge_all_deleted_and_legacy_replacement_declines_only_optional_table(self):
        projection,facts=self.capture(enabled=True)
        selected=tuple(row['assertion_id'] for row in self.rows)
        empty=merge_revalidated(projection,selected,[],max_bytes=1024*1024,block_proofs=facts,_with_facts=True)
        self.assertEqual(empty.projection.page(0,100),[])
        self.assertEqual(empty.projection.result_hash,results_digest([]))
        replacement={'assertion_id':'legacy-new','score':1,'body':{'text':'retained'}}
        result=merge_revalidated(projection,(*selected,'legacy-new'),[replacement],max_bytes=1024*1024,
                                 block_proofs=facts,_with_facts=True)
        self.assertEqual(result.projection.page(0,100),[replacement])
        self.assertIsNotNone(result.block_proofs)
        self.assertIsNone(result.block_proofs.blocks[0].encoded_records)
