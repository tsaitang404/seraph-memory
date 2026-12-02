"""Pure preparation matches native JSON, matching and full-body privacy rules."""
from dataclasses import FrozenInstanceError
import hashlib,json,random,unittest
from seraph_platform.core import encode
from seraph_platform.lexical_payload import prepare_body
from seraph_platform.privacy import credential_like_json
from seraph_platform.retrieval import normalized


class PreparedBodyTests(unittest.TestCase):
    def test_canonical_bytes_unknown_fields_and_fingerprints_are_exact(self):
        body={'text':'中文 Ａ [ ] \\"','predicate':'runs','subject_id':'host','object_entity_id':'service',
              'valid_from':'2027-01-15T00:00:00.125Z','valid_until':'2027-01-16T09:00:00+09:00',
              'qualifiers':{'nested':[None,True,False,-0.0,1e-100]},'legacy_field':{'kept':'unchanged'}}
        raw=json.dumps(body,ensure_ascii=True,indent=2);value=prepare_body(raw)
        self.assertEqual(value.canonical_json,encode(body));self.assertEqual(value.decode_body(),body)
        self.assertEqual(value.input_sha256,hashlib.sha256(raw.encode()).hexdigest())
        self.assertEqual(value.canonical_sha256,hashlib.sha256(encode(body).encode()).hexdigest())
        self.assertEqual(value.valid_from,body['valid_from']);self.assertEqual(value.valid_until,body['valid_until'])
        self.assertEqual(value.body_lexical_text,normalized(body['text']+' runs'))
        compact=prepare_body(encode(body));self.assertEqual(value.canonical_sha256,compact.canonical_sha256)
        self.assertNotEqual(value.input_sha256,compact.input_sha256)

    def test_full_body_credential_detection_never_retains_protected_content(self):
        for body in [{'text':'ordinary needle','qualifiers':{'password':'synthetic-only'}},
                {'text':'ordinary needle','unknown':{'access_token':'synthetic-only'}},
                {'text':'memory password: synthetic-only'}]:
            raw=json.dumps(body,ensure_ascii=True);value=prepare_body(raw)
            self.assertTrue(value.credential_content);self.assertEqual(value.credential_content,credential_like_json(body,raw))
            for field in ('canonical_json','canonical_sha256','text','predicate','body_lexical_text','subject_id','object_entity_id','valid_from','valid_until'):
                self.assertIsNone(getattr(value,field))
            self.assertNotIn('synthetic-only',repr(value))
            with self.assertRaises(ValueError):value.decode_body()

    def test_null_and_control_characters_are_not_replaced_by_candidate_normalization(self):
        body={'text':'before\0after\nＢ Straße İ','predicate':'linked'}
        value=prepare_body(json.dumps(body));self.assertFalse(value.credential_content)
        self.assertEqual(value.body_lexical_text,normalized(body['text']+' linked'))
        self.assertIn('\0',value.body_lexical_text);self.assertEqual(value.decode_body(),body)

    def test_prepared_values_are_immutable_and_decoding_returns_new_containers(self):
        value=prepare_body('{"text":"memory","qualifiers":{"items":[1,2]}}')
        with self.assertRaises(FrozenInstanceError):value.text='changed'
        changed=value.decode_body();changed['qualifiers']['items'].clear()
        self.assertEqual(value.decode_body()['qualifiers']['items'],[1,2])

    def test_invalid_json_and_unusable_fields_fail_without_retaining_input(self):
        for raw in [None,b'{}','null','[]','{"text":3}','{"text":"memory","predicate":null}',
                '{"text":"memory","valid_until":3}','{"text":"memory","value":NaN}',
                '{"text":"memory","value":Infinity}','{"text":"memory","value":"\\ud800"}']:
            with self.subTest(raw_type=type(raw).__name__):
                with self.assertRaises(ValueError):prepare_body(raw)

    def test_equal_candidate_text_cannot_certify_full_body_privacy(self):
        import test_retrieval as fixtures
        from seraph_platform.lexical_canonical import CanonicalLexicalIndex
        from seraph_platform.retrieval import Retrieval
        f=fixtures.RetrievalTests();f.setUp();self.addCleanup(f.doCleanups)
        ordinary,_=f.add('memory same text',qualifiers={'detail':'ordinary'})
        protected,_=f.add('memory same text',qualifiers={'password':'synthetic-only'})
        index=CanonicalLexicalIndex(f.store);index.rebuild()
        ids=[ordinary['assertion_id'],protected['assertion_id']]
        documents=f.store.db.execute('SELECT text FROM lexical_documents WHERE kind=? AND object_id IN (?,?)',['assertion',*ids]).fetchall()
        self.assertEqual(len(documents),2);self.assertEqual(documents[0][0],documents[1][0])
        with f.store.transaction(read_only=True):
            candidates=index.candidates(f.scope,'memory')
            self.assertEqual({key for key,_ in candidates},set(ids))
        result=Retrieval(f.store,candidate_index=index).search(f.agent,f.scope,query='memory')
        self.assertEqual([row['assertion_id'] for row in result['items']],[ordinary['assertion_id']])
        for key,expected in [(ordinary['assertion_id'],False),(protected['assertion_id'],True)]:
            raw=f.store.db.execute('SELECT body_json FROM assertion_revisions WHERE assertion_id=? AND revision=1',(key,)).fetchone()[0]
            self.assertEqual(prepare_body(raw).credential_content,expected)

    def test_randomized_canonical_privacy_and_matching_contract(self):
        rng=random.Random(612);parts=['普通','ＡＢＣ','strasse','\0','quote"','back\\slash','password: synthetic-only','İ','line\nnext']
        for _ in range(1000):
            body={'text':' '.join(rng.choices(parts,k=3)),'qualifiers':{'values':[rng.randrange(100),None,True]}}
            if rng.randrange(2):body['predicate']='uses'
            raw=json.dumps(body,ensure_ascii=bool(rng.randrange(2)),indent=2 if rng.randrange(2) else None)
            value=prepare_body(raw);protected=credential_like_json(body,raw)
            self.assertEqual(value.credential_content,protected)
            if not protected:
                self.assertEqual(value.canonical_json,encode(body));self.assertEqual(value.decode_body(),body)
                self.assertEqual(value.body_lexical_text,normalized(body['text']+' '+body.get('predicate','')))
            else:self.assertIsNone(value.canonical_json)
