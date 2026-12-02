"""Exact result bytes and ownership for internal certified body reuse."""
import hashlib,json,random,unittest
from seraph_platform.read_result_encoding import PreparedResultBody,encode_result_batch,materialize_record
from seraph_platform.retrieval import results_digest


class ReadResultEncodingTests(unittest.TestCase):
    def setUp(self):self.encoder=json.JSONEncoder(ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False)

    def test_mixed_batches_match_canonical_bytes_and_digest_at_boundaries(self):
        rng=random.Random(73)
        for count in (0,1,63,64,65,127,128,129,1000):
            ordinary=[];prepared=[]
            for number in range(count):
                body={'text':rng.choice(['主机','Straße','a\x00b','"body":null','\u2028']), 'qualifiers':{'body':None,'unknown':[1,-0.0,1e-8,True,None]},'value':number}
                record={'acceptance_revision':None,'assertion_id':str(number),'body':body,'confidence':None,'evidence':[{'source_id':'quote"body":null','source_revision':1}],'score':1}
                ordinary.append(record)
                prepared.append({**record,'body':PreparedResultBody(self.encoder.encode(body))} if number%2 else record)
            self.assertEqual(encode_result_batch(prepared,self.encoder),self.encoder.encode(ordinary))
            self.assertEqual(results_digest(prepared),hashlib.sha256(self.encoder.encode(ordinary).encode()).hexdigest())

    def test_nested_marker_before_body_falls_back_to_safe_materialization(self):
        body={'text':'retained','body':None}
        record={'aardvark':{'body':None},'body':PreparedResultBody(self.encoder.encode(body))}
        self.assertEqual(encode_result_batch([record],self.encoder),self.encoder.encode([{**record,'body':body}]))

    def test_materialized_bodies_are_independent_and_internal_wrapper_is_immutable(self):
        from dataclasses import FrozenInstanceError
        ref=PreparedResultBody('{"text":"synthetic","values":[]}');record={'body':ref}
        one=materialize_record(record);one['body']['values'].append('mutation')
        self.assertEqual(materialize_record(record)['body']['values'],[])
        self.assertIs(record['body'],ref)
        with self.assertRaises(FrozenInstanceError):ref.canonical_json='{}'

    def test_noncanonical_encoder_and_nonfinite_metadata_fail_closed(self):
        rows=[{'body':PreparedResultBody('{"text":"synthetic"}')}]
        with self.assertRaises(ValueError):encode_result_batch(rows,json.JSONEncoder())
        with self.assertRaises(ValueError):encode_result_batch([{**rows[0],'score':float('nan')}],self.encoder)
