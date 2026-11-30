"""Synthetic SSE only: terminal evidence, UTF-8 chunking, and bounds."""
import json
import unittest
from unittest.mock import patch
from seraph_platform.models import strict_json
from seraph_platform.model_stream import read_completed_response
from seraph_platform import PlatformError


class StreamTests(unittest.TestCase):
    def event(self,kind='response.completed',**overrides):
        response={'id':'fixture','status':'completed','output':[]};response.update(overrides)
        return ('data: '+json.dumps({'type':kind,'response':response},ensure_ascii=False)+'\r\n\r\n').encode()

    def read(self,raw,chunk=1):
        class Response:
            def __init__(self): self.offset=0
            def read1(self,n):
                result=raw[self.offset:self.offset+chunk];self.offset+=len(result);return result
        return read_completed_response(Response(),timeout=2,decode=strict_json)

    def test_chunked_unicode_comments_and_multiline_data(self):
        raw=self.event(output=[{'text':'中文'}])
        self.assertEqual(self.read(b': heartbeat\r\n\r\n'+raw)['output'],[{'text':'中文'}])
        self.assertEqual(self.read(raw.replace(b'"response":',b'\r\ndata: "response":'))['id'],'fixture')

    def test_incomplete_error_duplicate_and_identity_conflict_fail(self):
        bad=[b'',b'data: [DONE]\n\n',self.event().rstrip(),self.event()+self.event(),
             self.event('response.failed'),self.event('response.incomplete'),
             self.event(status='in_progress'),self.event('response.created',id='other')+self.event(),
             b'event: wrong\n'+self.event(),b'data: {broken}\n\n',
             b'data: {"type":"response.output_text.delta","delta":"partial"}\n\n']
        for raw in bad:
            with self.subTest(raw=raw[:60]),self.assertRaises((ValueError,PlatformError)):
                self.read(raw)

    def test_byte_limit_and_total_deadline(self):
        with self.assertRaises(PlatformError) as exc:self.read(b':'+b'x'*4194304,8192)
        self.assertEqual(exc.exception.code,'MODEL_RESPONSE_LIMIT')
        with patch('seraph_platform.model_stream.time.monotonic',side_effect=[0,3]):
            with self.assertRaises(PlatformError) as exc:self.read(self.event())
        self.assertEqual(exc.exception.code,'MODEL_UNAVAILABLE')
