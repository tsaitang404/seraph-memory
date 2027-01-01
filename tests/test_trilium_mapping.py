import copy
import unittest
import test_decision_executor as fixtures
from seraph_platform import PlatformStore,Session
from seraph_platform.trilium_mapping import TriliumMapping
from seraph_platform.legacy_access import LegacyAccess


class TriliumMappingTests(fixtures.ExecutorTests):
    def setUp(self):
        super().setUp()
        self.apply()
        self.entity = LegacyAccess(self.store).resolve(self.session,self.scope,instance_id='fixture',kind='entity',legacy_id='1')['targets'][0]['id']
        self.sync = TriliumMapping(self.store)
        self.document = self.sync.snapshot(self.session,self.scope,self.entity)['document']
        self.manual = '<p>人工补充 <strong>保留</strong></p>'
        self.mapping = self.bind()['mapping_id']

    def bind(self, **changes):
        args = dict(instance_id='fixture',entity_id=self.entity,note_id='unbound',note_document=self.document,
                    manual_html=self.manual,remote_revision='blob-v1',operation_id='bind')
        args.update(changes)
        return self.sync.bind(self.session,self.scope,**args)

    def prepare(self, **changes):
        args = dict(mapping_id=self.mapping,expected_revision=1,note_document=self.document,
                    manual_html=self.manual,remote_revision='blob-v1',operation_id='prepare')
        args.update(changes)
        return self.sync.prepare(self.session,self.scope,**args)

    def test_sync_reads_leave_the_wal_writer_available(self):
        import sqlite3
        from seraph_platform.trilium_connections import TriliumConnections
        writer = sqlite3.connect(self.path, isolation_level=None)
        try:
            writer.execute('BEGIN IMMEDIATE')
            self.store.db.execute('PRAGMA busy_timeout=30')
            self.assertEqual(self.sync.snapshot(self.session,self.scope,self.entity)['document'], self.document)
            self.assertEqual(self.sync.get(self.session,self.scope,mapping_id=self.mapping)['baseline'], self.document)
            self.assertEqual(TriliumConnections(self.store).get(self.session,self.scope,instance_id='fixture')['revision'], 0)
            self.assertTrue(writer.in_transaction)
            self.assertFalse(self.store.db.in_transaction)
        finally:
            writer.rollback()
            writer.close()

    def test_persisted_mapping_replay_and_acknowledgement(self):
        self.assertEqual(self.bind()['mapping_id'],self.mapping)
        prepared = self.prepare()
        self.assertEqual(prepared,self.prepare())
        reopened = PlatformStore(self.path)
        try:
            self.assertEqual(TriliumMapping(reopened).get(self.session,self.scope,mapping_id=self.mapping)['baseline'],self.document)
        finally:
            reopened.close()
        result = self.sync.acknowledge(self.session,self.scope,plan_id=prepared['plan_id'],expected_revision=1,operation_id='ack')
        self.assertEqual(result['revision'],2)
        self.assertEqual(result,self.sync.acknowledge(self.session,self.scope,plan_id=prepared['plan_id'],expected_revision=1,operation_id='ack'))
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM trilium_sync_baselines').fetchone()[0],2)

    def test_no_duplicate_mapping_or_implicit_identity(self):
        self.code('TRILIUM_MAPPING_EXISTS',lambda:self.bind(operation_id='duplicate'))
        other = self.store.create_entity(self.session,self.scope,namespace='fixture',external_key='different',type_key='service',name='Service',operation_id='other-entity')['entity_id']
        self.code('TRILIUM_MAPPING_UNRESOLVED',lambda:self.bind(entity_id=other,operation_id='wrong-entity'))
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM trilium_sync_maps').fetchone()[0],1)

    def test_entity_edit_invalidates_old_plan_and_push_remains_blocked(self):
        prepared = self.prepare()
        self.store.revise_entity(self.session,self.scope,self.entity,name='Corrected',description='',expected_revision=1,reason='Synthetic edit',operation_id='edit')
        self.code('TRILIUM_PLAN_STALE',lambda:self.sync.acknowledge(self.session,self.scope,plan_id=prepared['plan_id'],expected_revision=1,operation_id='stale-ack'))
        result = self.prepare(operation_id='after-edit')
        self.assertEqual(result['plan']['status'],'blocked')
        self.code('TRILIUM_NOT_CONVERGED',lambda:self.sync.acknowledge(self.session,self.scope,plan_id=result['plan_id'],expected_revision=1,operation_id='blocked-ack'))

    def test_remote_only_edit_is_persisted_proposal_not_l3_mutation(self):
        note = copy.deepcopy(self.document)
        note['entity']['description'] = '人工修订'
        result = self.prepare(note_document=note,manual_html=self.manual+'<p>补充</p>')
        self.assertEqual(result['plan']['direction'],'pull')
        self.assertFalse(result['plan']['applied'])
        self.assertEqual(self.store.get_entity(self.session,self.scope,self.entity)['description'],'')
        stored = self.store.db.execute('SELECT manual_html FROM trilium_sync_plans WHERE id=?',(result['plan_id'],)).fetchone()[0]
        self.assertEqual(stored,self.manual+'<p>补充</p>')

    def test_readonly_identity_revocation_and_privilege_boundaries(self):
        reader = Session(self.store.provision_principal(self.session,'Reader'))
        self.store.set_grants(self.session,reader.principal_id,self.scope,['read'])
        self.assertEqual(self.sync.get(reader,self.scope,mapping_id=self.mapping)['note_id'],'unbound')
        self.code('NOT_FOUND',lambda:self.sync.prepare(reader,self.scope,mapping_id=self.mapping,expected_revision=1,
            note_document=self.document,manual_html='',remote_revision='v1',operation_id='readonly'))
        head = self.store.db.execute("SELECT event_id FROM migration_decision_heads WHERE review_id='note:unbound'").fetchone()[0]
        self.executor.compensate(self.session,self.batch,'note:unbound',expected_head=head,reason='Undo identity',operation_id='undo-binding')
        self.code('TRILIUM_MAPPING_STALE',lambda:self.sync.get(self.session,self.scope,mapping_id=self.mapping))

    def test_only_l3_relations_project_and_stale_evidence_is_marked(self):
        target = self.store.create_entity(self.session,self.scope,namespace='fixture',external_key='target',
            type_key='host',name='Target',operation_id='target')['entity_id']
        source = self.store.record_source(self.session,self.scope,system='fixture',external_id='evidence',
            content='Synthetic checked relation',operation_id='evidence')
        fact = self.store.create_assertion(self.session,self.scope,body={'text':'Synthetic checked relation',
            'subject_id':self.entity,'predicate':'uses','object_entity_id':target},
            source_id=source['source_id'],source_revision=1,operation_id='relation')
        self.assertEqual(self.sync.snapshot(self.session,self.scope,self.entity)['document']['assertions'],{})
        self.store.accept(self.session,self.scope,fact['assertion_id'],assertion_revision=1,
            expected_assertion_revision=1,expected_acceptance_revision=0,reason='Synthetic acceptance',operation_id='accept')
        document = self.sync.snapshot(self.session,self.scope,self.entity)['document']
        self.assertEqual(document['assertions'][fact['assertion_id']]['status'],'accepted')
        self.store.record_source(self.session,self.scope,system='fixture',external_id='evidence',
            content='Evidence corrected',expected_revision=1,operation_id='evidence-change')
        document = self.sync.snapshot(self.session,self.scope,self.entity)['document']
        self.assertEqual(document['assertions'][fact['assertion_id']]['status'],'disputed')


def load_tests(loader, tests, pattern):
    names = [name for name in TriliumMappingTests.__dict__ if name.startswith('test_')]
    return unittest.TestSuite(TriliumMappingTests(name) for name in names)


if __name__ == '__main__':
    unittest.main()
