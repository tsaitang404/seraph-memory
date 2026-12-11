"""Synthetic write footprints needed before any incremental certificate."""
import unittest
import test_reader_version as fixtures
from read_mutation_oracle import MutationInventory
from seraph_platform.read_source_heads import SourceHeads


class MutationCoverageTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.ReaderVersionTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        f=self.f
        self.source=f.store.record_source(f.owner,f.scope,system='synthetic',external_id='root',content='Synthetic root',operation_id='root')['source_id']

    def observe(self):return MutationInventory.capture(self.f.reader)

    def test_native_source_command_changes_more_than_the_source_head(self):
        f=self.f;before=self.observe();changes=f.reader.db.total_changes
        f.store.record_source(f.owner,f.scope,system='synthetic',external_id='root',content='Synthetic update',expected_revision=1,operation_id='root-two')
        after=self.observe()
        self.assertEqual(after.changed_tables(before),{'sources','source_revisions','operations','outbox','sqlite_sequence','read_mutation_events','scope_mutation_epochs'})
        self.assertEqual(after.schema_digest,before.schema_digest);self.assertEqual(f.reader.db.total_changes,changes)

    def test_revocation_has_no_outbox_but_is_observed(self):
        f=self.f;before=self.observe()
        f.store.set_grants(f.owner,f.agent.principal_id,f.scope,[])
        self.assertEqual(self.observe().changed_tables(before),{'scope_grants','read_mutation_events','sqlite_sequence','scope_mutation_epochs'})

    def test_raw_source_identity_change_has_no_operation_or_outbox(self):
        f=self.f;before=self.observe()
        f.store.db.execute('UPDATE sources SET external_id=? WHERE id=?',('changed-synthetic-root',self.source))
        self.assertEqual(self.observe().changed_tables(before),{'sources','read_mutation_events','sqlite_sequence','scope_mutation_epochs'})

    def test_entity_write_is_visible_even_when_source_heads_are_unchanged(self):
        f=self.f
        with f.reader.transaction(read_only=True):old_heads=SourceHeads.capture(f.reader,f.agent,f.scope)
        before=self.observe()
        f.store.create_entity(f.owner,f.scope,namespace='synthetic',external_key='host',type_key='host',name='Synthetic host',operation_id='entity')
        after=self.observe()
        self.assertTrue({'entities','entity_revisions','entity_keys'}<=after.changed_tables(before))
        with f.reader.transaction(read_only=True):
            delta=SourceHeads.capture(f.reader,f.agent,f.scope).changes_from(old_heads,f.agent)
            self.assertEqual((delta.added,delta.removed,delta.revised,delta.identity_changed),((),(),(),()))

    def test_source_retraction_changes_eligibility_without_changing_source_heads(self):
        from seraph_platform.trust import EvidenceTrust
        f=self.f
        with f.reader.transaction(read_only=True):old_heads=SourceHeads.capture(f.reader,f.agent,f.scope)
        before=self.observe()
        EvidenceTrust(f.store).source_attest(f.owner,f.scope,self.source,source_revision=1,expected_attestation_revision=0,status='retracted',origin_family='synthetic',origin_ref='fixture',reason='Synthetic withdrawal',operation_id='retract-source')
        changed=self.observe().changed_tables(before)
        self.assertTrue({'source_attestations','source_attestation_heads'}<=changed);self.assertNotIn('sources',changed)
        with f.reader.transaction(read_only=True):
            delta=SourceHeads.capture(f.reader,f.agent,f.scope).changes_from(old_heads,f.agent)
            self.assertEqual((delta.added,delta.removed,delta.revised,delta.identity_changed),((),(),(),()))
            self.assertTrue(EvidenceTrust(f.reader).lineage(f.scope,self.source,1)['invalid_ancestor'])

    def test_schema_changes_and_unknown_tables_are_not_silently_ignored(self):
        f=self.f;before=self.observe()
        f.store.db.execute('CREATE TABLE "synthetic unexpected" (id INTEGER PRIMARY KEY, value BLOB)')
        f.store.db.execute('INSERT INTO "synthetic unexpected" VALUES (?,?)',(1,b'\x00synthetic'))
        after=self.observe();self.assertNotEqual(before.schema_digest,after.schema_digest)
        self.assertEqual(after.changed_tables(before),{'synthetic unexpected'})

    def test_fts_and_shadow_tables_are_in_the_reference_inventory(self):
        before=self.observe();names={name for name,_,_ in before.tables}
        self.assertTrue({'lexical_fts','lexical_fts_data','lexical_fts_idx','lexical_fts_docsize','lexical_fts_config','sqlite_sequence'}<=names)
        f=self.f
        # A synthetic direct FTS mutation illustrates a write outside normal
        # business-table triggers; no canonical assertion is fabricated.
        f.store.db.execute("INSERT INTO lexical_fts(rowid,text) VALUES (?,?)",(999999,'synthetic lexical mutation'))
        after=self.observe();changed=after.changed_tables(before)
        self.assertTrue(changed & {'lexical_fts_data','lexical_fts_idx','lexical_fts_docsize'})
        self.assertNotIn('outbox',changed);self.assertNotIn('lexical_fts',changed)
        self.assertEqual(before.schema_digest,after.schema_digest)

    def test_stable_snapshots_and_rollback_have_no_committed_footprint(self):
        f=self.f;before=self.observe()
        try:
            with f.store.transaction():
                f.store.record_source(f.owner,f.scope,system='synthetic',external_id='root',content='Rolled-back synthetic content',expected_revision=1,operation_id='rollback-source')
                raise RuntimeError('Synthetic rollback')
        except RuntimeError:pass
        self.assertEqual(before,self.observe())
