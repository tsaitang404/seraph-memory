"""Derived index prototype only; canonical gates are not bypassed or replaced."""
import random
import sqlite3
import tempfile
import unittest
from pathlib import Path
from seraph_platform import PlatformError
from seraph_platform.lexical_index import LexicalIndex
from seraph_platform.retrieval import normalized


class LexicalIndexTests(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(':memory:',isolation_level=None)
        self.addCleanup(self.db.close)
        self.db.execute('BEGIN')
        self.index=LexicalIndex(self.db)
        self.index.initialize()

    def load(self, assertions, entities=()):
        self.index.rebuild(assertions,entities,watermark=7)

    def query(self, query, scope='s'):
        return self.index.candidates(scope,query,expected_watermark=7)

    def test_unicode_substrings_punctuation_and_quoted_literals(self):
        self.load([('s','a',1,{'text':'prefix-ＡＢＣＤ-suffix Straße 中文记忆平台 "a:b" OR test'})])
        for query in ('bcd','strasse','文记忆','记忆平台','"a:b"','OR test','abc suffix'):
            with self.subTest(query=query):self.assertEqual(self.query(query),{('a',1)})
        self.assertEqual(self.query('absent'),set())

    def test_short_and_control_only_queries_explicitly_require_scan(self):
        self.load([('s','a',1,{'text':'中文 a b'})])
        for query in ('中文','a b','ab','x\0y','abc\x7f'):
            self.assertIsNone(self.query(query))

    def test_long_and_short_terms_return_superset_not_false_exact_matches(self):
        self.load([('s','a',1,{'text':'prefix abc'}),('s','b',1,{'text':'prefix xyz'})])
        self.assertEqual(self.query('prefix ab'),{('a',1),('b',1)})

    def test_terms_can_match_text_predicate_and_two_distinct_entity_names(self):
        self.load([('s','a',1,{'text':'body value','predicate':'connected_to','subject_id':'host','object_entity_id':'site'})],
            [('s','host',1,'Production Host'),('s','site',1,'Remote Website')])
        self.assertEqual(self.query('body connected production website'),{('a',1)})
        self.assertEqual(self.query('missing production'),set())

    def test_scope_and_exact_assertion_revisions_are_not_collapsed(self):
        self.load([('s','a',1,{'text':'old phrase'}),('s','a',2,{'text':'new phrase'}),
            ('private','b',1,{'text':'new phrase','subject_id':'host'})],
            [('private','host',1,'private name')])
        self.assertEqual(self.query('old'),{('a',1)})
        self.assertEqual(self.query('new'),{('a',2)})
        self.assertEqual(self.query('private'),set())
        self.assertEqual(self.query('new','private'),{('b',1)})

    def test_same_entity_identifier_in_other_scope_cannot_supply_a_name_match(self):
        self.load([('s','a',1,{'text':'body','subject_id':'host'}),
                   ('private','b',1,{'text':'body','subject_id':'host'})],
                  [('s','host',1,'public hostname'),('private','host',1,'private hostname')])
        self.assertEqual(self.query('public'),{('a',1)})
        self.assertEqual(self.query('private'),set())
        self.assertEqual(self.query('private','private'),{('b',1)})

    def test_complete_candidate_set_has_no_silent_top_k_cap(self):
        self.load([('s',str(i),1,{'text':'common searchable text'}) for i in range(1005)])
        self.assertEqual(len(self.query('searchable')),1005)

    def test_candidate_memory_budget_requests_complete_scan_instead_of_partial_results(self):
        self.load([('s',str(i),1,{'text':'common phrase'}) for i in range(6)])
        self.assertIsNone(self.index.candidates('s','common',expected_watermark=7,max_candidates=5))
        self.assertEqual(len(self.index.candidates('s','common',expected_watermark=7,max_candidates=6)),6)
        self.assertEqual(len(self.query('common')),6)
        for invalid in (0,-1,True,1.5,1000001):
            with self.assertRaises(PlatformError):
                self.index.candidates('s','common',expected_watermark=7,max_candidates=invalid)

    def test_broad_body_probe_requests_scan_before_materializing_field_unions(self):
        self.load([('s',str(i),1,{'text':'common phrase'}) for i in range(10)])
        statements=[];self.db.set_trace_callback(statements.append)
        try:
            self.assertIsNone(self.index.candidates('s','common',expected_watermark=7,max_candidates=1))
        finally:self.db.set_trace_callback(None)
        self.assertTrue(any('FROM lexical_fts CROSS JOIN lexical_documents' in sql for sql in statements))
        self.assertFalse(any(sql.startswith('WITH t0') for sql in statements))

    def test_budget_applies_after_intersection_not_to_individual_term_matches(self):
        self.load([('s',str(i),1,{'text':'common '+('selected' if i==9 else 'ordinary')}) for i in range(10)])
        self.assertEqual(self.index.candidates('s','common selected',expected_watermark=7,max_candidates=1),{('9',1)})

    def test_subject_lookup_preserves_scope_revisions_and_memory_fallback(self):
        self.load([('s','a',1,{'text':'old','subject_id':'host'}),
            ('s','a',2,{'text':'new','subject_id':'host'}),
            ('s','b',1,{'text':'other','subject_id':'other','object_entity_id':'host'}),
            ('private','c',1,{'text':'private','subject_id':'host'})])
        self.assertEqual(self.index.subject_candidates('s','host',expected_watermark=7),{('a',1),('a',2)})
        self.assertIsNone(self.index.subject_candidates('s','host',expected_watermark=7,max_candidates=1))
        self.assertEqual(self.index.subject_candidates('s','absent',expected_watermark=7),set())
        with self.assertRaises(PlatformError):self.index.subject_candidates('s','host',expected_watermark=6)

    def test_successful_rebuild_removes_old_fts_postings(self):
        self.load([('s','a',1,{'text':'previous text'})])
        self.index.rebuild([('s','b',1,{'text':'replacement text'})],[],watermark=8)
        self.assertEqual(self.index.candidates('s','previous',expected_watermark=8),set())
        self.assertEqual(self.index.candidates('s','replacement',expected_watermark=8),{('b',1)})

    def test_entity_rename_changes_both_old_and_new_assertion_candidates(self):
        self.load([('s','a',1,{'text':'old','subject_id':'host'}),
            ('s','a',2,{'text':'new','subject_id':'host'})],[('s','host',1,'previous name')])
        self.index.put_entity('s','host',2,'current name')
        with self.assertRaises(PlatformError) as caught:self.query('current')
        self.assertEqual(caught.exception.code,'LEXICAL_INDEX_STALE')
        self.index.seal(8)
        self.assertEqual(self.index.candidates('s','current',expected_watermark=8),{('a',1),('a',2)})
        self.assertEqual(self.index.candidates('s','previous',expected_watermark=8),set())

    def test_suffix_after_nul_is_indexed_but_nul_queries_scan(self):
        self.load([('s','a',1,{'text':'before\0afterword'})])
        self.assertEqual(self.query('afterword'),{('a',1)})
        self.assertIsNone(self.query('before\0afterword'))

    def test_unsealed_or_wrong_watermark_is_refused_without_writes(self):
        self.load([('s','a',1,{'text':'prefix'})])
        before=self.db.total_changes
        with self.assertRaises(PlatformError) as caught:
            self.index.candidates('s','prefix',expected_watermark=6)
        self.assertEqual(caught.exception.code,'LEXICAL_INDEX_STALE')
        self.assertEqual(self.db.total_changes,before)
        self.assertEqual(self.query('prefix'),{('a',1)})
        self.assertEqual(self.db.total_changes,before)

    def test_rebuild_and_failed_rebuild_rollback_are_atomic_and_idempotent(self):
        records=[('s','a',1,{'text':'original text'})]
        self.load(records)
        self.db.execute('SAVEPOINT attempt')
        try:
            self.index.rebuild([('s','a',1,{'text':'replacement'}),('s','bad',0,{'text':'bad'})],[],watermark=8)
        except PlatformError:
            self.db.execute('ROLLBACK TO attempt')
            self.db.execute('RELEASE attempt')
        else:self.fail('Invalid rebuild succeeded')
        self.assertEqual(self.query('original'),{('a',1)})
        self.load(records);self.load(records)
        self.assertEqual(self.db.execute('SELECT count(*) FROM lexical_documents').fetchone()[0],1)
        self.assertEqual(self.query('original'),{('a',1)})

    def test_revision_content_cannot_be_silently_replaced(self):
        self.load([('s','a',1,{'text':'original text'})])
        self.index.put_assertion('s','a',1,{'text':'original text'})
        with self.assertRaises(PlatformError) as caught:
            self.index.put_assertion('s','a',1,{'text':'changed text'})
        self.assertEqual(caught.exception.code,'LEXICAL_INDEX_REVISION')

    def test_reads_and_writes_require_caller_transaction(self):
        self.load([]);self.db.commit()
        for action in (lambda:self.query('prefix'),lambda:self.index.put_entity('s','e',1,'name')):
            with self.assertRaises(PlatformError) as caught:action()
            self.assertEqual(caught.exception.code,'LEXICAL_INDEX_TRANSACTION')

    def test_entity_revision_and_checkpoint_cannot_move_backwards(self):
        self.load([], [('s','host',2,'current name')])
        for action in (lambda:self.index.put_entity('s','host',1,'old name'),
                       lambda:self.index.put_entity('s','host',2,'changed same revision'),
                       lambda:self.index.seal(6)):
            with self.assertRaises(PlatformError):action()

    def test_missing_index_is_explicitly_unavailable_and_does_not_self_initialize(self):
        self.db.execute('DROP TABLE lexical_index_meta')
        before=self.db.total_changes
        with self.assertRaises(PlatformError) as caught:self.query('prefix')
        self.assertEqual(caught.exception.code,'LEXICAL_INDEX_UNAVAILABLE')
        self.assertEqual(self.db.total_changes,before)

    def test_normalization_change_requires_full_rebuild_not_incremental_sealing(self):
        records=[('s','a',1,{'text':'persistent text'})]
        self.load(records)
        self.db.execute("UPDATE lexical_index_meta SET normalization='old-unicode-version'")
        with self.assertRaises(PlatformError):self.query('persistent')
        with self.assertRaises(PlatformError):self.index.seal(7)
        self.index.rebuild(records,[],watermark=8)
        self.assertEqual(self.index.candidates('s','persistent',expected_watermark=8),{('a',1)})

    def test_persistent_reopen_can_query_under_database_query_only(self):
        scratch=Path(__file__).resolve().parents[1]/'artifacts/retrieval-capacity'
        scratch.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=scratch) as directory:
            path=Path(directory)/'derived.db'
            writer=sqlite3.connect(path,isolation_level=None)
            try:
                writer.execute('BEGIN');index=LexicalIndex(writer);index.initialize()
                index.rebuild([('s','a',1,{'text':'stored knowledge'})],[],watermark=7)
                writer.commit()
            finally:writer.close()
            reader=sqlite3.connect(path,isolation_level=None)
            try:
                reader.execute('PRAGMA query_only=ON');reader.execute('BEGIN')
                self.assertEqual(LexicalIndex(reader).candidates('s','knowledge',expected_watermark=7),{('a',1)})
                self.assertEqual(reader.total_changes,0)
                reader.commit()
            finally:reader.close()

    def test_random_substrings_never_exclude_exact_canonical_matches(self):
        rng=random.Random(41);alphabet='abcXYZ中英文éßＡＢ🙂-_:"\0'
        bodies=[''.join(rng.choices(alphabet,k=45)) for _ in range(80)]
        self.load([('s',str(i),1,{'text':body}) for i,body in enumerate(bodies)])
        for _ in range(100):
            body=rng.choice(bodies);start=rng.randrange(len(body)-4)
            query=body[start:start+rng.randrange(1,6)]
            terms=normalized(query).split()
            if not terms:continue
            expected={(str(i),1) for i,text in enumerate(bodies) if all(term in normalized(text) for term in terms)}
            candidates=self.query(query)
            if candidates is not None:self.assertLessEqual(expected,candidates,(query,expected-candidates))
