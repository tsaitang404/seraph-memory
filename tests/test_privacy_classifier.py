"""The conservative fast-negative gate must preserve the original credential regex."""
import itertools,json,random,unittest
from unittest.mock import patch
from seraph_platform import privacy


class CredentialClassifierTests(unittest.TestCase):
    def original(self,value):return bool(privacy.CREDENTIAL_PATTERN.search(value.replace(chr(34),'')))

    def test_every_label_family_case_separator_and_quote_keeps_detection(self):
        labels=['apikey','api_key','api-key','accesstoken','access_token','access-token',
            'refreshtoken','refresh_token','refresh-token','token','secret','password',
            'passphrase','privatekey','private_key','private-key','密码','密钥']
        for label,separator,quotes,space in itertools.product(labels,(':','='),('',chr(34)),('',' ','\t')):
            for name in (label,label.upper(),label.title()):
                value=f'{quotes}{name}{quotes}{space}{separator}{space}synthetic-value'
                with self.subTest(value=value):
                    self.assertTrue(self.original(value));self.assertTrue(privacy.credential_like(value))
        self.assertTrue(privacy.credential_like('pa"ssword: synthetic-value'))

    def test_common_formats_and_unicode_casefold_edges_use_original_semantics(self):
        examples=['Bearer '+'A'*16,'BEARER '+'A'*16,'sk-'+'a'*20,
            'sk-proj-'+'a'*20,'sk-svcacct-'+'a'*20,'eyJabcdef.abcdef.abcdef',
            *['-----BEGIN '+kind+'PRIVATE KEY-----' for kind in ('','RSA ','EC ','DSA ','OPENSSH ','ENCRYPTED ')],
            'paſſword: synthetic','prıvate_key: synthetic','prİvate_key: synthetic',
            'sK-'+'a'*20,'中文普通观察','密码: 合成内容']
        for value in examples:
            for wrapped in (value,json.dumps({'text':value},ensure_ascii=False)):
                with self.subTest(value=wrapped):self.assertEqual(privacy.credential_like(wrapped),self.original(wrapped))

    def test_only_marker_free_text_bypasses_regex(self):
        pattern=privacy.CREDENTIAL_PATTERN
        with patch.object(privacy,'CREDENTIAL_PATTERN',wraps=pattern) as observed:
            for value in ('ordinary host 123','{"subject_id":"host-one","predicate":"online"}',''):
                self.assertFalse(privacy.credential_like(value))
            for value in ('中文普通观察','生产主机与服务知识 synthetic','中文K普通ſ文本İı'):
                self.assertFalse(privacy.credential_like(value))
            observed.search.assert_not_called()
            for value in ('tokenize ordinary','API documentation'):
                self.assertFalse(privacy.credential_like(value))
            self.assertEqual(observed.search.call_count,2)

    def test_deterministic_mixed_inputs_match_original_including_quote_removal(self):
        rng=random.Random(1983)
        fragments=['ordinary','API-key','token','secret','password','private_key','passphrase',
            'Bearer','sk-','eyJ','\"',':','=',' ','\t','\n','abcABC012_-','中文','ſ','ı','İ','K']
        for _ in range(2000):
            value=''.join(rng.choice(fragments) for _ in range(rng.randrange(1,20)))
            self.assertEqual(privacy.credential_like(value),self.original(value),repr(value))

    def test_unicode_ignorecase_variants_at_every_label_position(self):
        variants={'i':'İı','s':'ſ','k':'K'}
        labels=['apikey','access_token','refresh_token','secret','password','passphrase','private_key']
        for label in labels:
            for index,letter in enumerate(label):
                for replacement in variants.get(letter,''):
                    value='中文 '+label[:index]+replacement+label[index+1:]+': synthetic'
                    with self.subTest(value=value):
                        self.assertTrue(self.original(value))
                        self.assertTrue(privacy.credential_like(value))
