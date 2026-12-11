"""Validate TEMP observer mechanics before considering persisted coverage."""
from contextlib import closing
from collections import Counter
import unittest
import test_reader_version as fixtures
from read_mutation_probe import MutationProbe
from read_mutation_oracle import MutationInventory
from seraph_platform import PlatformStore


class MutationProbeTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.ReaderVersionTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        f=self.f
        self.source=f.store.record_source(f.owner,f.scope,system='synthetic',external_id='root',content='Synthetic root',operation_id='source')['source_id']

    def revise(self,operation='revise'):
        f=self.f
        return f.store.record_source(f.owner,f.scope,system='synthetic',external_id='root',content='Synthetic revised root',expected_revision=1,operation_id=operation)

    def test_native_source_write_and_idempotent_replay_match_reference_footprint(self):
        f=self.f;before=MutationInventory.capture(f.reader)
        with MutationProbe(f.store) as probe:
            result=self.revise();events=probe.events()
            self.assertEqual(Counter(events),{('sources','UPDATE'):1,('source_revisions','INSERT'):1,('outbox','INSERT'):1,('operations','INSERT'):1,('read_mutation_events','INSERT'):4,('scope_mutation_epochs','UPDATE'):3})
            self.assertEqual(self.revise(),result);self.assertEqual(probe.events(),events);self.assertTrue(probe.schema_unchanged())
        changed=MutationInventory.capture(f.reader).changed_tables(before)
        self.assertEqual(changed,{'sources','source_revisions','outbox','operations','sqlite_sequence','read_mutation_events','scope_mutation_epochs'})
        self.assertEqual({name for name,_ in events},changed-{'sqlite_sequence'})
        self.assertEqual(f.store.db.execute('SELECT name FROM sqlite_temp_master').fetchall(),[])

    def test_fts_shadow_writes_are_explicitly_uncovered_by_safe_temp_probe(self):
        f=self.f;before=MutationInventory.capture(f.reader)
        with MutationProbe(f.store) as probe:
            f.store.db.execute('INSERT INTO lexical_fts(rowid,text) VALUES (?,?)',(999999,'Synthetic shadow mutation'))
            observed={name for name,_ in probe.events()};self.assertEqual(observed,set())
            self.assertIn('lexical_fts',probe.unsupported_tables);self.assertTrue(probe.schema_unchanged())
        changed=MutationInventory.capture(f.reader).changed_tables(before)
        self.assertTrue(changed);self.assertTrue(changed<=set(probe.unsupported_tables))
        self.assertTrue(changed & {'lexical_fts_data','lexical_fts_idx','lexical_fts_docsize'})

    def test_native_lexical_rebuild_can_write_shadow_tables_under_probe(self):
        from seraph_platform.lexical_canonical import CanonicalLexicalIndex
        f=self.f
        claim=f.store.create_assertion(f.owner,f.scope,body={'text':'Synthetic indexed claim'},source_id=self.source,source_revision=1,operation_id='assertion')
        before=MutationInventory.capture(f.reader)
        with MutationProbe(f.store) as probe:
            audit=CanonicalLexicalIndex(f.store).rebuild();self.assertTrue(audit['coverage_matches']);self.assertTrue(audit['checkpoint_current'])
            observed={name for name,_ in probe.events()}
        changed=MutationInventory.capture(f.reader).changed_tables(before)
        self.assertTrue(changed-{'sqlite_sequence'}-set(probe.unsupported_tables)<=observed)
        self.assertIn('lexical_documents',observed);self.assertIn('lexical_index_meta',observed)
        self.assertEqual(f.store.db.execute('SELECT current_revision FROM assertions WHERE id=?',(claim['assertion_id'],)).fetchone()[0],1)

    def test_rollback_removes_probe_events_with_the_native_transaction(self):
        f=self.f;before=MutationInventory.capture(f.reader)
        with MutationProbe(f.store) as probe:
            try:
                with f.store.transaction():self.revise();self.assertTrue(probe.events());raise RuntimeError('Synthetic rollback')
            except RuntimeError:pass
            self.assertEqual(probe.events(),())
        self.assertEqual(MutationInventory.capture(f.reader),before)

    def test_new_schema_is_detected_even_when_new_table_is_unobserved(self):
        f=self.f
        with MutationProbe(f.store) as probe:
            f.store.db.execute('CREATE TABLE "synthetic unobserved" (value INTEGER)')
            f.store.db.execute('INSERT INTO "synthetic unobserved" VALUES (1)')
            self.assertFalse(probe.schema_unchanged());self.assertNotIn('synthetic unobserved',{name for name,_ in probe.events()})

    def test_other_connection_is_invisible_and_probe_must_not_certify_coverage(self):
        f=self.f;before=MutationInventory.capture(f.reader)
        with MutationProbe(f.store) as probe:
            with closing(PlatformStore(f.store.path)) as other:
                other.record_source(f.owner,f.scope,system='synthetic',external_id='root',content='Synthetic other writer',expected_revision=1,operation_id='other-connection')
            self.assertEqual(probe.events(),());self.assertTrue(probe.schema_unchanged())
        self.assertIn('sources',MutationInventory.capture(f.reader).changed_tables(before))
