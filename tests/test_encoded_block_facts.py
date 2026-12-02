"""Facts minted by the canonical encoder equal independent full verification."""
from dataclasses import replace
from unittest.mock import patch
import json,unittest
import test_retrieval_projection as fixtures
from seraph_platform.reader_version import ReaderDatabaseVersion
from seraph_platform.retrieval_time import TemporalEligibility
from seraph_platform.retrieval_projection import L2ResultProjections
from seraph_platform.read_result_proofs import EncodedBlockFacts,ResultBlockProofs
from seraph_platform.read_result_encoding import PreparedResultBody,materialize_record


class EncodedFactsTests(unittest.TestCase):
    def setUp(self):
        self.h=fixtures.ProjectionTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.reader=self.h.reader

    def rows(self,count=200):
        return [{'assertion_id':str(i).zfill(5),'score':1,'body':PreparedResultBody(json.dumps({'text':'中文'*200,'object_value':{'body':None}},ensure_ascii=False,sort_keys=True,separators=(',',':'))),'metadata':{'body':None}} for i in range(count)]

    def put(self,rows,builder,*,budget=1024*1024):
        cache=L2ResultProjections(max_bytes=budget)
        with self.reader.transaction(read_only=True):
            entry=cache.put('test',ReaderDatabaseVersion.capture(self.reader),TemporalEligibility(self.reader.clock()),rows,_block_facts=builder)
        return entry,cache

    def test_json_and_adaptive_compression_equal_independent_full_facts(self):
        rows=self.rows()
        for budget in (16384,1024*1024):
            builder=EncodedBlockFacts();entry,_=self.put(rows,builder,budget=budget);facts=builder.finish(entry)
            self.assertIsNotNone(entry);self.assertIsNotNone(facts);self.assertTrue(facts.matches(entry))
            self.assertEqual(entry.codec,'zlib' if budget==16384 else 'json')
            independent=ResultBlockProofs.capture(entry)
            self.assertEqual(facts.accounted_bytes,independent.accounted_bytes)
            for actual,expected in zip(facts.blocks,independent.blocks):
                self.assertIs(actual.data,expected.data)
                self.assertEqual((actual.raw_digest,actual.first,actual.last,actual.count,actual.fingerprints),(expected.raw_digest,expected.first,expected.last,expected.count,expected.fingerprints))
            self.assertEqual(entry.page(0,100),[materialize_record(row) for row in rows[:100]])
        self.assertEqual(self.reader.db.total_changes,0)

    def test_empty_and_budget_disabled_facts_do_not_drop_complete_projection(self):
        empty=EncodedBlockFacts();entry,_=self.put([],empty);self.assertIsNotNone(empty.finish(entry));self.assertEqual(entry.page(0,100),[])
        for kwargs in ({'max_bytes':512},{'max_work_bytes':512}):
            builder=EncodedBlockFacts(**kwargs);entry,_=self.put(self.rows(),builder)
            self.assertIsNotNone(entry);self.assertIsNone(builder.finish(entry));self.assertEqual(entry.record_count,200)

    def test_duplicates_order_and_fingerprint_collisions_disable_only_optional_index(self):
        rows=self.rows(3)
        for values in (list(reversed(rows)),[rows[0],{**rows[0],'score':0}], [{**rows[0],'score':True}]):
            builder=EncodedBlockFacts();entry,_=self.put(values,builder);self.assertIsNotNone(entry);self.assertIsNone(builder.finish(entry))
        builder=EncodedBlockFacts()
        with patch('seraph_platform.read_result_proofs.identifier_fingerprint',return_value=42):entry,_=self.put(rows,builder)
        self.assertIsNone(builder.finish(entry))

    def test_builder_is_bound_to_one_exact_encoder_result(self):
        builder=EncodedBlockFacts();entry,_=self.put(self.rows(),builder)
        self.assertIsNone(builder.finish(replace(entry)))
        with self.assertRaises(ValueError):builder.finish(entry)
        with self.assertRaises(ValueError):self.put(self.rows(),builder)
        with self.assertRaises(ValueError):self.put(self.rows(),object())
        with self.assertRaises(ValueError):EncodedBlockFacts(max_bytes=True)

    def test_no_post_encoding_decoder_pass_is_needed(self):
        builder=EncodedBlockFacts();entry,_=self.put(self.rows(),builder)
        with patch('seraph_platform.read_result_proofs.json.loads',side_effect=AssertionError('Facts were already captured during encoding')):
            facts=builder.finish(entry)
        self.assertTrue(facts.matches(entry))
