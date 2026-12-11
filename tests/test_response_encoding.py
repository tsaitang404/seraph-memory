"""Transport duplication must not weaken native command/value size limits."""
import json,unittest
from seraph_platform.core import encode,PlatformError
from seraph_platform.service import encode_response


class ResponseEncodingTests(unittest.TestCase):
    def test_modern_mcp_envelope_preserves_both_representations(self):
        value={'text':'"\\' * 200000}
        text=encode(value)
        envelope={'jsonrpc':'2.0','id':1,'result':{
            'content':[{'type':'text','text':text}],
            'structuredContent':value,'isError':False}}
        encoded=encode_response(envelope)
        self.assertGreater(len(encoded),1000000)
        result=json.loads(encoded)['result']
        self.assertEqual(result['structuredContent'],value)
        self.assertEqual(json.loads(result['content'][0]['text']),value)

    def test_command_limit_remains_one_million_bytes(self):
        self.assertEqual(len(encode('a'*999998).encode()),1000000)
        with self.assertRaises(PlatformError) as error:encode('a'*999999)
        self.assertEqual(error.exception.code,'INPUT_TOO_LARGE')

    def test_response_has_independent_exact_byte_bound(self):
        self.assertEqual(len(encode_response('a'*3999998)),4000000)
        for value in ('a'*3999999,'界'*1333333):
            with self.assertRaises(PlatformError) as error:encode_response(value)
            self.assertEqual(error.exception.code,'RESPONSE_TOO_LARGE')

    def test_nonfinite_nonjson_and_cyclic_outputs_fail(self):
        cyclic=[];cyclic.append(cyclic)
        for value in (float('nan'),float('inf'),object(),cyclic,'\ud800'):
            with self.assertRaises(PlatformError) as error:encode_response(value)
            self.assertEqual(error.exception.code,'OUTPUT_CONTRACT_INVALID')
