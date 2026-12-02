"""Raw JSON may only disprove markers; uncertain cases retain the old classifier."""
import json,random,unittest
from unittest.mock import patch
from seraph_platform import privacy

class JsonCredentialFilterTests(unittest.TestCase):
    def compare(self,raw):
        body=json.loads(raw)
        expected=privacy.credential_like(json.dumps(body,ensure_ascii=False))
        self.assertEqual(privacy.credential_like_json(body,raw),expected,raw)

    def test_plain_unicode_json_skips_second_serialization(self):
        body={'text':'主机正常 synthetic','predicate':'online','object_value':{'type':'number','value':1}}
        raw=json.dumps(body,ensure_ascii=False,separators=(',',':'))
        with patch.object(privacy.json,'dumps',side_effect=AssertionError('Unexpected second serialization')):
            self.assertFalse(privacy.credential_like_json(body,raw))

    def test_unicode_escapes_never_hide_labels_or_key_formats(self):
        for raw in (r'{"text":"\u0070assword: synthetic"}',r'{"\u0070assword":"synthetic"}',
                    r'{"text":"\u5bc6\u7801: synthetic"}',r'{"text":"\u0042earer AAAAAAAAAAAAAAAA"}'):
            self.assertTrue(privacy.credential_like_json(json.loads(raw),raw));self.compare(raw)

    def test_marker_candidates_keep_original_serializer_and_unicode_semantics(self):
        examples=['password: synthetic','prİvate_key=synthetic','paſſword: synthetic',
                  'sK-'+'a'*20,'Bearer '+'A'*16,'密码: 合成','API documentation',
                  'pa"ssword: synthetic','ordinary \\u0070 literal']
        for value in examples:
            for ascii_only in (False,True):
                for separators in ((',',':'),(', ',': ')):
                    self.compare(json.dumps({'text':value,'qualifiers':{'secret':None}},ensure_ascii=ascii_only,separators=separators))

    def test_deterministic_json_shapes_and_escape_formats_match_old_classifier(self):
        rng=random.Random(2207)
        fragments=['ordinary','中文','password','secret','token','sk-','eyJ','Bearer','private_key',
                   '密码','密钥','İ','ı','ſ','K','\\u0061','"',':','=',' ', '\n','\t','/','a'*25]
        for case in range(5000):
            text=''.join(rng.choice(fragments) for _ in range(rng.randrange(12)))
            body={'text':text,'qualifiers':{rng.choice(fragments):rng.choice([None,1,True,text])},
                  'object_value':{'type':'json','value':[text,{'key':text}]}}
            raw=json.dumps(body,ensure_ascii=bool(case%2),separators=(',',':') if case%3 else (', ',': '))
            if case%5==0:raw=raw.replace('/',r'\/')
            self.compare(raw)
