"""Store-open certification rejects silent derived corruption without repairing it."""
from contextlib import closing
from unittest.mock import patch
import unittest
import test_lexical_canonical as fixtures
from seraph_platform import PlatformStore
from seraph_platform.lexical_canonical import CanonicalLexicalIndex
from seraph_platform.lexical_index import NORMALIZATION_VERSION
from seraph_platform.retrieval import Retrieval


class LexicalStartupTests(unittest.TestCase):
    add=fixtures.CanonicalLexicalIndexTests.add
    def setUp(self):
        fixtures.CanonicalLexicalIndexTests.setUp(self)
        self.fact,_=self.add('original searchable observation')

    def reopen(self):
        return closing(PlatformStore(self.store.path))

    def canonical_rows(self):
        tables=[row[0] for row in self.store.db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' AND name NOT LIKE 'lexical_%' AND name!='read_mutation_events'")]
        return {name:sorted(repr(tuple(row)) for row in self.store.db.execute('SELECT * FROM "'+name+'"')) for name in tables}

    def assert_fallback(self,other):
        indexed=Retrieval(other,candidate_index=CanonicalLexicalIndex(other))
        before=other.db.total_changes
        self.assertEqual(indexed.search(self.owner,self.scope,query='searchable'),
                         Retrieval(other).search(self.owner,self.scope,query='searchable'))
        self.assertEqual(other.db.total_changes,before)
        # Quarantine is persisted, so even the already-open connection falls back.
        with self.store.transaction(read_only=True):
            self.assertIsNone(self.api.candidates(self.scope,'searchable'))

    def test_unready_startup_does_not_run_integrity_or_initialize(self):
        with patch.object(CanonicalLexicalIndex,'_certify',side_effect=AssertionError('must not certify')):
            with self.reopen() as other:
                self.assertEqual(other.lexical_startup_status,{'state':'unready','code':None})
                self.assertEqual(other.db.execute('SELECT normalization FROM lexical_index_meta').fetchone()[0],'')

    def test_ready_startup_certifies_coverage_and_external_content_postings(self):
        self.api.rebuild()
        with self.reopen() as other:
            self.assertEqual(other.lexical_startup_status,{'state':'verified','code':None})
            with other.transaction(read_only=True):
                self.assertEqual(CanonicalLexicalIndex(other).candidates(self.scope,'searchable'),
                                 {(self.fact['assertion_id'],1)})

    def test_missing_postings_quarantines_without_deleting_documents_or_canonical_data(self):
        self.api.rebuild()
        with self.store.transaction():
            self.store.db.execute("INSERT INTO lexical_fts(lexical_fts) VALUES('delete-all')")
        before=[tuple(row) for row in self.store.db.execute('SELECT * FROM lexical_documents')]
        canonical_before=self.canonical_rows()
        journal_before=self.store.db.execute('SELECT max(sequence) FROM read_mutation_events').fetchone()[0]
        with self.reopen() as other:
            self.assertEqual(other.lexical_startup_status,{'state':'quarantined','code':'LEXICAL_INDEX_INTEGRITY'})
            self.assertEqual([tuple(row) for row in other.db.execute('SELECT * FROM lexical_documents')],before)
            self.assertEqual(other.db.execute("SELECT count(*) FROM lexical_fts WHERE lexical_fts MATCH 'searchable'").fetchone()[0],0)
            self.assert_fallback(other)
        self.assertEqual(self.canonical_rows(),canonical_before)
        self.assertGreater(self.store.db.execute('SELECT max(sequence) FROM read_mutation_events').fetchone()[0],journal_before)
        # A second startup does not keep retrying expensive failed certification.
        with patch.object(CanonicalLexicalIndex,'_certify',side_effect=AssertionError('must not retry')):
            with self.reopen() as other:self.assertEqual(other.lexical_startup_status['state'],'unready')

    def test_valid_postings_with_wrong_coverage_are_quarantined(self):
        self.api.rebuild()
        with self.store.transaction():
            self.store.db.execute("UPDATE lexical_documents SET text='wrong derived text'")
            self.store.db.execute("INSERT INTO lexical_fts(lexical_fts) VALUES('rebuild')")
        with self.reopen() as other:
            self.assertEqual(other.lexical_startup_status,{'state':'quarantined','code':'LEXICAL_INDEX_COVERAGE'})
            self.assert_fallback(other)

    def test_missing_invalidation_trigger_is_quarantined_and_not_recreated(self):
        self.api.rebuild()
        with self.store.transaction():
            self.store.db.execute('DROP TRIGGER lexical_canonical_entities_insert')
        with self.reopen() as other:
            self.assertEqual(other.lexical_startup_status['state'],'quarantined')
            self.assertFalse(other.db.execute("SELECT 1 FROM sqlite_master WHERE name='lexical_canonical_entities_insert'").fetchone())
            self.assert_fallback(other)

    def test_normalization_version_change_requires_explicit_rebuild(self):
        self.api.rebuild()
        with patch('seraph_platform.lexical_canonical.NORMALIZATION_VERSION',NORMALIZATION_VERSION+'-changed'):
            with self.reopen() as other:
                self.assertEqual(other.lexical_startup_status['state'],'quarantined')
                self.assert_fallback(other)

    def test_unexpected_certification_failure_is_not_silently_swallowed(self):
        self.api.rebuild()
        with patch.object(CanonicalLexicalIndex,'_certify',side_effect=RuntimeError('synthetic failure')):
            with self.assertRaises(RuntimeError):PlatformStore(self.store.path)
        self.assertEqual(self.store.db.execute('SELECT state FROM lexical_index_meta').fetchone()[0],'ready')
        with self.reopen() as other:self.assertEqual(other.lexical_startup_status['state'],'verified')
