import copy
import unittest
from unittest.mock import patch
import test_trilium_mapping as fixtures
from seraph_platform import Session
from seraph_platform.retrieval import Retrieval
from seraph_platform.trust import EvidenceTrust


class TriliumPullTests(fixtures.TriliumMappingTests):
    def setUp(self):
        super().setUp()
        target = self.store.create_entity(self.session,self.scope,namespace='fixture',external_key='target',type_key='host',name='Target',operation_id='target')['entity_id']
        self.source = self.store.record_source(self.session,self.scope,system='fixture',external_id='evidence',content='Original relation',operation_id='source')
        self.fact = self.store.create_assertion(self.session,self.scope,body={'text':'Original relation',
            'subject_id':self.entity,'predicate':'uses','object_entity_id':target},source_id=self.source['source_id'],source_revision=1,operation_id='fact')['assertion_id']
        self.store.accept(self.session,self.scope,self.fact,assertion_revision=1,expected_assertion_revision=1,
            expected_acceptance_revision=0,reason='Synthetic initial L3',operation_id='accept')
        self.document = self.sync.snapshot(self.session,self.scope,self.entity)['document']
        prepared = self.prepare(note_document=self.document,operation_id='rebaseline')
        self.sync.acknowledge(self.session,self.scope,plan_id=prepared['plan_id'],expected_revision=1,operation_id='rebaseline-ack')
        self.note = copy.deepcopy(self.document)
        self.note['entity']['description'] = 'Manual corrected description'
        self.note['assertions'][self.fact]['body']['text'] = 'Corrected relation'

    def proposal(self, **changes):
        args = dict(expected_revision=2,note_document=self.note,remote_revision='blob-v2',operation_id='pull-plan')
        args.update(changes)
        return self.prepare(**args)['plan_id']

    def apply_pull(self, plan_id, **changes):
        args = dict(plan_id=plan_id,expected_revision=2,expected_remote_revision='blob-v2',
                    reason='Human checked note correction',operation_id='apply-pull')
        args.update(changes)
        return self.sync.apply_pull(self.session,self.scope,**args)

    def test_atomic_l3_edit_recall_and_idempotent_baseline(self):
        prepared = self.proposal()
        result = self.apply_pull(prepared)
        self.assertTrue(result['applied'])
        self.assertEqual(result['revision'],3)
        self.assertEqual(result,self.apply_pull(prepared))
        search = Retrieval(self.store)
        self.assertEqual(search.search(self.session,self.scope,query='Original',layer='L3')['total'],0)
        found = search.search(self.session,self.scope,query='Corrected',layer='L3')['items']
        self.assertEqual(found[0]['revision'],2)
        self.assertIsNone(found[0]['confidence'])
        self.assertEqual(self.store.get_assertion(self.session,self.scope,self.fact,1)['body']['text'],'Original relation')
        self.assertEqual(self.sync.get(self.session,self.scope,mapping_id=self.mapping)['baseline'],self.note)
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM trilium_sync_sources').fetchone()[0],1)

    def test_failure_after_accept_rolls_back_entity_evidence_and_acceptance(self):
        prepared = self.proposal()
        sources = self.store.db.execute('SELECT COUNT(*) FROM sources').fetchone()[0]
        original = self.store.accept
        def fail_after(*args, **kwargs):
            original(*args,**kwargs)
            raise RuntimeError('Synthetic final failure')
        with patch.object(self.store,'accept',side_effect=fail_after):
            with self.assertRaises(RuntimeError):
                self.apply_pull(prepared)
        self.assertEqual(self.store.get_entity(self.session,self.scope,self.entity)['description'],'')
        self.assertEqual(self.store.get_assertion(self.session,self.scope,self.fact)['current_revision'],1)
        self.assertEqual(self.store.get_accepted(self.session,self.scope,self.fact)['revision'],1)
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM sources').fetchone()[0],sources)
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM trilium_sync_sources').fetchone()[0],0)
        self.assertTrue(self.apply_pull(prepared)['applied'])

    def test_pending_l2_and_wrong_observed_version_refuse(self):
        prepared = self.proposal()
        self.code('TRILIUM_REMOTE_STALE',lambda:self.apply_pull(prepared,expected_remote_revision='other'))
        self.store.revise_assertion(self.session,self.scope,self.fact,body={**self.document['assertions'][self.fact]['body'],'text':'Unreviewed L2'},
            source_id=self.source['source_id'],source_revision=1,expected_revision=1,reason='Candidate',operation_id='candidate')
        self.code('TRILIUM_PLAN_STALE',lambda:self.apply_pull(prepared))
        fresh = self.proposal(operation_id='new-plan')
        self.code('TRILIUM_PENDING_L2',lambda:self.apply_pull(fresh,operation_id='fresh-apply'))

    def test_privilege_and_same_note_observations_share_origin_root(self):
        editor = Session(self.store.provision_principal(self.session,'Writer'))
        self.store.set_grants(self.session,editor.principal_id,self.scope,['read','write'])
        prepared = self.proposal()
        self.code('NOT_FOUND',lambda:self.sync.apply_pull(editor,self.scope,plan_id=prepared,expected_revision=2,
            expected_remote_revision='blob-v2',reason='Not an approver',operation_id='forbidden'))
        first = self.apply_pull(prepared)
        changed = copy.deepcopy(self.note)
        changed['assertions'][self.fact]['body']['text'] = 'Second human correction'
        second_plan = self.proposal(expected_revision=3,note_document=changed,remote_revision='blob-v3',operation_id='second-plan')
        second = self.apply_pull(second_plan,expected_revision=3,expected_remote_revision='blob-v3',operation_id='second-apply')
        trust = EvidenceTrust(self.store)
        self.assertEqual(trust.lineage(self.scope,first['source_id'],1)['roots'],trust.lineage(self.scope,second['source_id'],1)['roots'])

    def test_reused_note_version_with_different_content_and_status_change_refuse(self):
        prepared = self.proposal()
        self.apply_pull(prepared)
        changed = copy.deepcopy(self.note)
        changed['assertions'][self.fact]['body']['text'] = 'Different same-version observation'
        bad = self.proposal(expected_revision=3,note_document=changed,operation_id='reused-version-plan')
        self.code('SOURCE_VERSION_CONFLICT',lambda:self.apply_pull(bad,expected_revision=3,operation_id='reused-version-apply'))
        changed['assertions'][self.fact]['status'] = 'retracted'
        status = self.proposal(expected_revision=3,note_document=changed,remote_revision='blob-v3',operation_id='status-plan')
        self.code('TRILIUM_PULL_REVIEW_REQUIRED',lambda:self.apply_pull(status,expected_revision=3,
            expected_remote_revision='blob-v3',operation_id='status-apply'))
        self.assertEqual(self.sync.get(self.session,self.scope,mapping_id=self.mapping)['revision'],3)

    def test_identity_collision_rolls_back_source_and_entity(self):
        body = self.document['assertions'][self.fact]['body']
        other = self.store.create_assertion(self.session,self.scope,body={**body,'predicate':'depends_on'},
            source_id=self.source['source_id'],source_revision=1,operation_id='other-fact')['assertion_id']
        self.store.accept(self.session,self.scope,other,assertion_revision=1,expected_assertion_revision=1,
            expected_acceptance_revision=0,reason='Synthetic second L3',operation_id='other-accept')
        current = self.sync.snapshot(self.session,self.scope,self.entity)['document']
        both = self.proposal(note_document=current,operation_id='both-current')
        self.sync.acknowledge(self.session,self.scope,plan_id=both,expected_revision=2,operation_id='both-ack')
        note = copy.deepcopy(current)
        note['entity']['description'] = 'Must roll back'
        note['assertions'][self.fact]['body']['predicate'] = 'depends_on'
        prepared = self.proposal(expected_revision=3,note_document=note,operation_id='collision-plan')
        sources = self.store.db.execute('SELECT COUNT(*) FROM sources').fetchone()[0]
        self.code('IDENTITY_AMBIGUOUS',lambda:self.apply_pull(prepared,expected_revision=3,operation_id='collision-apply'))
        self.assertEqual(self.store.get_entity(self.session,self.scope,self.entity)['description'],'')
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM sources').fetchone()[0],sources)

    def test_entity_only_later_observation_keeps_unchanged_fact_evidence(self):
        first = self.apply_pull(self.proposal())
        note = copy.deepcopy(self.note)
        note['entity']['description'] = 'Later description only'
        prepared = self.proposal(expected_revision=3,note_document=note,remote_revision='blob-v3',operation_id='entity-only-plan')
        result = self.apply_pull(prepared,expected_revision=3,expected_remote_revision='blob-v3',operation_id='entity-only-apply')
        self.assertEqual(result['assertions_revised'],[])
        self.assertEqual(self.store.get_assertion(self.session,self.scope,self.fact)['source_id'],first['source_id'])
        self.assertEqual(Retrieval(self.store).search(self.session,self.scope,query='Corrected',layer='L3')['total'],1)


def load_tests(loader, tests, pattern):
    return unittest.TestSuite(TriliumPullTests(name) for name in TriliumPullTests.__dict__ if name.startswith('test_'))


if __name__ == '__main__':
    unittest.main()
