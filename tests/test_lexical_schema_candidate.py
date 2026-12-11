"""Offline candidate DDL on nonempty Core53; does not activate a migration."""
from pathlib import Path
import sqlite3
import unittest
from unittest.mock import patch
import test_lexical_canonical as fixtures
from seraph_platform.lexical_index import SCHEMA
from seraph_platform.lexical_canonical import CANONICAL_SCHEMA,tracking_triggers
from seraph_platform.retrieval import Retrieval

ROOT=Path(__file__).resolve().parents[1]
CANDIDATE=ROOT/'prototype/lexical-index-schema.sql'

class LexicalSchemaCandidateTests(unittest.TestCase):
    add=fixtures.CanonicalLexicalIndexTests.add
    def setUp(self):
        fixtures.CanonicalLexicalIndexTests.setUp(self)
        from test_schema_fixture import without_lexical_schema
        host=self.store.create_entity(self.owner,self.scope,namespace='synthetic',external_key='host',type_key='host',
            name='previous-host',operation_id='host')['entity_id']
        body={'subject_id':host,'predicate':'online','object_value':{'type':'boolean','value':True}}
        self.fact,self.source=self.add('original observation',**body)
        self.store.accept(self.owner,self.scope,self.fact['assertion_id'],assertion_revision=1,
            expected_assertion_revision=1,expected_acceptance_revision=0,reason='Synthetic accepted evidence',operation_id='accepted')
        self.store.revise_assertion(self.owner,self.scope,self.fact['assertion_id'],body={'text':'replacement observation',**body},
            source_id=self.source['source_id'],source_revision=1,expected_revision=1,reason='Synthetic proposal',operation_id='revised')
        self.store.revise_entity(self.owner,self.scope,host,name='current-host',description='',expected_revision=1,
            reason='Synthetic rename',operation_id='renamed')
        # Finish current-core writes before constructing the historical fixture.
        # Test-only historical construction, after every current-core write:
        # reversing the parent-table rebuild also requires FK-off outside TX.
        self.store.db.execute('PRAGMA foreign_keys=OFF')
        try:
            with self.store.transaction():
                without_lexical_schema(self.store.db)
                self.store.db.execute("UPDATE platform_meta SET value='53' WHERE key='schema_version'")
        finally:
            self.store.db.execute('PRAGMA foreign_keys=ON')
        # Test-only read adapter for current retrieval on the offline Core53 fixture.
        # TEMP view is not persisted, part of candidate DDL or a historical schema claim.
        self.store.db.execute('CREATE TEMP VIEW active_assertion_evidence AS SELECT * FROM assertion_evidence')
        # Current retrieval also checks Core65 identity heads. This empty TEMP
        # adapter describes no redirects; it is never installed by candidate DDL
        # and does not assert that historical Core53 shipped redirect storage.
        self.store.db.execute('CREATE TEMP VIEW entity_redirect_heads AS SELECT id AS source_id,scope_id,0 AS revision FROM entities WHERE 0')
        # The offline Core53 fixture has no revision-bound interpretations.
        # This empty TEMP adapter is test-only, not a runtime missing-table fallback.
        self.store.db.execute('CREATE TEMP VIEW assertion_interpretations AS SELECT scope_id FROM entities WHERE 0')
        # Core53 predates native coalescence. Declare its empty inventory only
        # in this offline test adapter, never as a runtime missing-table fallback.
        self.assertIsNone(self.store.db.execute("SELECT 1 FROM operations WHERE operation_id GLOB 'coalescence-adoption:*' LIMIT 1").fetchone())
        self.store.db.execute('CREATE TEMP VIEW coalescence_adoptions AS SELECT scope_id FROM entities WHERE 0')
        # Offline Core53 has no endpoint-approval feature/index. Only this
        # historical read adapter declares an empty inventory, after proving
        # no native binding prefix exists; current runtime still requires its index.
        self.assertIsNone(self.store.db.execute("SELECT 1 FROM operations WHERE operation_id GLOB 'endpoint-review-binding:*' LIMIT 1").fetchone())
        adapter=patch('seraph_platform.endpoint_review_dependencies.has_bindings',return_value=False)
        adapter.start();self.addCleanup(adapter.stop)

    def snapshot(self):
        names=[r[0] for r in self.store.db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' AND name NOT LIKE 'lexical_%'")]
        return {name:sorted(repr(tuple(r)) for r in self.store.db.execute('SELECT * FROM "'+name+'"')) for name in names}
    def apply(self, sql):
        with self.store.transaction():
            statement=''
            for line in sql.splitlines(keepends=True):
                statement+=line
                if sqlite3.complete_statement(statement):self.store.db.execute(statement);statement=''
            if statement.strip():raise RuntimeError('Incomplete candidate statement')
    def test_candidate_matches_shared_runtime_definitions(self):
        statements=[*SCHEMA,"INSERT INTO lexical_index_meta VALUES(1,1,'building',0,'')",*CANONICAL_SCHEMA,
                    *(sql for _,sql in tracking_triggers())]
        expected='-- Offline candidate only; not registered as a Core migration.\n-- Empty normalization + building state require an explicit certified rebuild.\n'+'\n\n'.join(sql.rstrip(';')+';' for sql in statements)+'\n'
        self.assertEqual(CANDIDATE.read_text(),expected)
    def test_nonempty_candidate_install_preserves_all_business_rows_and_exact_versions(self):
        before=self.snapshot();inode=self.store.path.stat().st_ino
        self.apply(CANDIDATE.read_text())
        self.assertEqual(self.snapshot(),before)
        self.assertEqual(self.store.path.stat().st_ino,inode)
        self.assertTrue(self.api._tracking_intact())
        self.assertEqual(self.store.db.execute('SELECT state,normalization FROM lexical_index_meta').fetchone()[:],('building',''))
        legacy=Retrieval(self.store);fast=Retrieval(self.store,candidate_index=self.api)
        for layer,query in [('L2','replacement'),('L3','original'),('L3','current-host')]:
            self.assertEqual(fast.search(self.owner,self.scope,query=query,layer=layer),legacy.search(self.owner,self.scope,query=query,layer=layer))
        report=self.api.rebuild();self.assertTrue(report['coverage_matches'])
        self.assertEqual(report['expected_documents'],3)
        self.assertEqual(fast.search(self.owner,self.scope,query='original',layer='L3')['items'][0]['revision'],1)
        self.assertEqual(fast.search(self.owner,self.scope,query='replacement',layer='L2')['items'][0]['revision'],2)
        self.assertEqual(self.snapshot(),before)
        self.assertFalse(self.store.db.execute('PRAGMA foreign_key_check').fetchall())
        self.assertEqual(self.store.db.execute('PRAGMA integrity_check').fetchone()[0],'ok')
        # Candidate deliberately does not claim Core54 or rewrite checksums.
        self.assertEqual(self.store.db.execute("SELECT value FROM platform_meta WHERE key='schema_version'").fetchone()[0],'53')
    def test_incomplete_candidate_rolls_back_schema_and_preserves_nonempty_data(self):
        before=self.snapshot()
        with self.assertRaises(RuntimeError):self.apply(CANDIDATE.read_text()+'CREATE TABLE incomplete(')
        self.assertEqual(self.snapshot(),before)
        self.assertFalse(self.store.db.execute("SELECT name FROM sqlite_master WHERE name LIKE 'lexical_%'").fetchall())
    def test_missing_trigram_support_fails_atomically_instead_of_partial_install(self):
        before=self.snapshot()
        broken=CANDIDATE.read_text().replace('USING fts5(text,','USING unavailable_fts_module(text,')
        with self.assertRaises(sqlite3.OperationalError):self.apply(broken)
        self.assertEqual(self.snapshot(),before)
        self.assertFalse(self.store.db.execute("SELECT name FROM sqlite_master WHERE name LIKE 'lexical_%'").fetchall())
