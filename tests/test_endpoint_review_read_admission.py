"""Live read/sync admission is independent of background score writes and cached source evidence."""
import unittest
from unittest.mock import patch
from seraph_platform import PlatformError
from seraph_platform.retrieval import Retrieval
from seraph_platform.trilium_mapping import TriliumMapping
from seraph_platform.entity_redirects import EntityRedirects
from seraph_platform.read_l2_source_refresh import L2SourceRefresh
from seraph_platform.read_l3_source_refresh import L3SourceRefresh
from seraph_platform.read_source_impact import SourceEvidenceDependencies
import test_endpoint_review_dependencies as fixtures


class EndpointReviewReadAdmissionTests(unittest.TestCase):
    def setUp(self):
        self.h=fixtures.EndpointReviewDependencyTests();self.addCleanup(self.h.doCleanups);self.h.setUp()
        self.f=self.h.f;self.store=self.h.store;self.aid=self.h.aid;self.api=Retrieval(self.store)
        self.body=self.store.get_assertion(self.f.admin,self.f.scope,self.aid)['body']

    def search(self,layer='L2',api=None):
        return (api or self.api).search(self.f.agent,self.f.scope,query='relationship',layer=layer)

    def manual_accept(self,version=2):
        current=self.store.get_assertion(self.f.admin,self.f.scope,self.aid)['current_revision']
        accepted=self.store.db.execute('SELECT revision FROM acceptances WHERE assertion_id=?',(self.aid,)).fetchone()[0]
        return self.store.accept(self.f.admin,self.f.scope,self.aid,assertion_revision=version,expected_assertion_revision=current,
            expected_acceptance_revision=accepted,reason='Synthetic explicit audit acceptance',operation_id='read-manual-accept')

    def revise_approval(self,version=1):
        row=self.store.db.execute('SELECT system,external_id FROM sources WHERE id=?',(self.h.review['source_id'],)).fetchone()
        self.store.record_source(self.f.admin,self.f.scope,system=row['system'],external_id=row['external_id'],content='Synthetic revised approval '+str(version),
            expected_revision=version,operation_id='read-approval-revised:'+str(version))

    def reader(self,**options):
        store=self.store.open_reader();self.addCleanup(store.close);return store,Retrieval(store,**options)

    def test_revoke_excludes_l2_and_l3_before_worker_without_any_read_writes(self):
        self.assertEqual(self.search()['total'],1);self.assertEqual(self.search('L3')['total'],1);self.h.revoke()
        before=self.store.db.total_changes
        self.assertEqual(self.search()['total'],0);self.assertEqual(self.search('L3')['total'],0)
        self.assertEqual(self.store.db.total_changes,before)
        self.assertEqual(self.store.db.execute('SELECT status FROM acceptances WHERE assertion_id=?',(self.aid,)).fetchone()[0],'accepted')
        self.assertEqual(self.store.db.execute('SELECT confidence FROM review_revisions WHERE assertion_id=? ORDER BY revision DESC LIMIT 1',(self.aid,)).fetchone()[0],1)

    def test_manual_acceptance_is_retained_in_audit_but_not_recalled_with_invalid_endpoint_review(self):
        self.manual_accept();self.h.revoke();accepted=tuple(self.store.db.execute('SELECT * FROM acceptances WHERE assertion_id=?',(self.aid,)).fetchone())
        before=self.store.db.total_changes;self.assertEqual(self.search('L3')['total'],0)
        self.assertEqual(tuple(self.store.db.execute('SELECT * FROM acceptances WHERE assertion_id=?',(self.aid,)).fetchone()),accepted)
        self.assertEqual(self.store.db.total_changes,before)

    def test_sync_snapshot_marks_invalid_accepted_claim_disputed_without_writing_state(self):
        self.manual_accept();mapping=TriliumMapping(self.store);subject=self.body['subject_id']
        self.assertEqual(mapping.snapshot(self.f.agent,self.f.scope,subject)['document']['assertions'][self.aid]['status'],'accepted')
        self.h.revoke();before=self.store.db.total_changes
        document=mapping.snapshot(self.f.agent,self.f.scope,subject)['document']
        self.assertEqual(document['assertions'][self.aid]['status'],'disputed');self.assertEqual(self.store.db.total_changes,before)
        self.assertEqual(self.store.db.execute('SELECT status FROM acceptances WHERE assertion_id=?',(self.aid,)).fetchone()[0],'accepted')

    def test_inherited_current_revision_cannot_escape_parent_approval_gate(self):
        self.h.inherit();self.assertEqual(self.search()['total'],1);self.h.revoke()
        self.assertEqual(self.search()['total'],0);self.assertEqual(self.search('L3')['total'],0)

    def test_fresh_independent_l2_is_preserved_when_old_accepted_revision_is_blocked(self):
        source=self.store.record_source(self.f.admin,self.f.scope,system='synthetic.fresh',external_id='read-current',
            content='Synthetic independent current evidence',operation_id='read-current-source')
        self.h.attest(dict(source_id=source['source_id'],source_revision=1),'read-independent')
        self.store.revise_assertion(self.f.admin,self.f.scope,self.aid,body=self.body,source_id=source['source_id'],source_revision=1,
            expected_revision=2,reason='Synthetic independent current assertion',operation_id='read-independent-v3')
        self.h.assess(3);self.manual_accept(2);self.h.revoke()
        self.assertEqual(self.search()['items'][0]['revision'],3);self.assertEqual(self.search('L3')['total'],0)

    def test_target_alias_change_immediately_blocks_recall_without_background_processing(self):
        with self.store.transaction():EntityRedirects(self.store)._append_in_transaction(self.f.admin,self.f.scope,source_id=self.h.h.ids['a'],target_id=self.h.h.ids['root'],
            state='active',expected_redirect_revision=2,expected_source_revision=1,expected_target_revision=1,
            reason='Synthetic changed approved endpoint',operation_id='read-target-changed')
        self.assertEqual(self.search()['total'],0);self.assertEqual(self.search('L3')['total'],0)

    def test_private_structural_challenger_remains_conservative(self):
        self.h.revoke()
        with self.store.transaction(read_only=True):
            rows=self.api._eligible(self.f.agent,self.f.scope,'L2',None,_promotion_conflicts=True,_subject_id=self.body['subject_id'])
        self.assertIn(self.aid,[row['assertion_id'] for row in rows]);self.assertFalse(self.h.promotion.check(self.f.agent,self.f.scope,self.aid)['ready'])

    def test_l2_projection_rechecks_after_approval_change_and_reader_writes_nothing(self):
        reader,api=self.reader(result_projection=True)
        with patch.object(api,'_eligible',wraps=api._eligible) as scan:
            self.assertEqual(self.search(api=api)['total'],1);self.assertEqual(self.search(api=api)['total'],1);self.assertEqual(scan.call_count,1)
        self.h.revoke();self.assertEqual(self.search(api=api)['total'],0);self.assertEqual(reader.db.total_changes,0)

    def test_l3_projection_rechecks_manual_acceptance_after_approval_change(self):
        self.manual_accept();reader,api=self.reader(l3_projection=True)
        self.assertEqual(self.search('L3',api)['total'],1);self.assertEqual(self.search('L3',api)['total'],1)
        self.h.revoke();self.assertEqual(self.search('L3',api)['total'],0);self.assertEqual(reader.db.total_changes,0)

    def test_incremental_l2_refresh_tracks_reviewer_outside_fact_evidence_across_revisions(self):
        reader,api=self.reader()
        with reader.transaction(read_only=True):old=L2SourceRefresh.capture(api,self.f.agent,self.f.scope,query='relationship')
        self.assertIsNotNone(old);self.assertEqual(old.projection.record_count,1)
        self.revise_approval()
        with reader.transaction(read_only=True):
            new=old.refresh(self.f.agent);self.assertIsNotNone(new);self.assertEqual(new.projection.record_count,0)
            self.assertTrue(any(self.h.review['source_id'] in deps for _,_,deps in new.dependencies.rows))
            full=SourceEvidenceDependencies.capture(reader,self.f.agent,self.f.scope)
            self.assertEqual(new.dependencies.rows,full.rows);self.assertEqual(new.dependencies.accounted_bytes,full.accounted_bytes)
        self.revise_approval(2)
        with reader.transaction(read_only=True):
            newest=new.refresh(self.f.agent);self.assertIsNotNone(newest);self.assertEqual(newest.projection.record_count,0)
            self.assertTrue(any(self.h.review['source_id'] in deps for _,_,deps in newest.dependencies.rows))
            full=SourceEvidenceDependencies.capture(reader,self.f.agent,self.f.scope)
            self.assertEqual(newest.dependencies.rows,full.rows);self.assertEqual(newest.dependencies.accounted_bytes,full.accounted_bytes)
        self.assertEqual(reader.db.total_changes,0)

    def test_incremental_l3_refresh_revalidates_manual_l3_from_reviewer_source(self):
        self.manual_accept();reader,api=self.reader()
        with reader.transaction(read_only=True):old=L3SourceRefresh.capture(api,self.f.agent,self.f.scope,query='relationship')
        self.assertIsNotNone(old);self.assertEqual(old.projection.record_count,1);self.revise_approval()
        with reader.transaction(read_only=True):
            current=old.refresh(self.f.agent);self.assertIsNotNone(current);self.assertEqual(current.projection.record_count,0)
        self.assertEqual(reader.db.total_changes,0)

    def vector_api(self):
        from seraph_platform.models import ModelConfiguration
        from seraph_platform.vectors import VectorIndex
        from test_model_transport import configuration
        ModelConfiguration(self.store).configure(self.f.admin,self.f.scope,values=configuration(),expected_revision=0,
            reason='Synthetic embedding interface',operation_id='read-admission-model')
        class Embedding:
            calls=0;hook=None
            def embedding(inner,values,*,texts):
                inner.calls+=1
                if inner.hook:inner.hook()
                return [[1.,0.] for _ in texts]
        transport=Embedding();return VectorIndex(self.store,transport=transport),transport

    def test_vector_and_hybrid_search_share_live_admission(self):
        vectors,transport=self.vector_api()
        vectors.build(self.f.admin,self.f.scope,self.aid,expected_assertion_revision=2,expected_model_revision=1,operation_id='read-vector-built')
        self.assertEqual(vectors.search(self.f.agent,self.f.scope,query='relationship')['total'],1)
        self.h.revoke();before=self.store.db.total_changes
        self.assertEqual(vectors.search(self.f.agent,self.f.scope,query='relationship')['total'],0)
        self.assertEqual(vectors.hybrid_search(self.f.agent,self.f.scope,query='relationship',use_semantic=True)['total'],0)
        self.assertEqual(self.store.db.total_changes,before);self.assertEqual(self.store.db.execute('SELECT count(*) FROM assertion_vectors').fetchone()[0],1)

    def test_direct_embedding_refuses_invalid_review_before_model_egress(self):
        vectors,transport=self.vector_api();self.h.revoke()
        with self.assertRaises(PlatformError) as error:
            vectors.build(self.f.admin,self.f.scope,self.aid,expected_assertion_revision=2,expected_model_revision=1,operation_id='read-vector-refused')
        self.assertEqual(error.exception.code,'ENDPOINT_REVIEW_INACTIVE');self.assertEqual(transport.calls,0)

    def test_inflight_embedding_rechecks_review_before_commit(self):
        vectors,transport=self.vector_api();transport.hook=self.h.revoke
        with self.assertRaises(PlatformError) as error:
            vectors.build(self.f.admin,self.f.scope,self.aid,expected_assertion_revision=2,expected_model_revision=1,operation_id='read-vector-inflight')
        self.assertEqual(error.exception.code,'ENDPOINT_REVIEW_INACTIVE');self.assertEqual(transport.calls,1)
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM assertion_vectors').fetchone()[0],0)
        self.assertFalse(self.store.db.execute("SELECT 1 FROM operations WHERE operation_id='read-vector-inflight'").fetchone())

    def test_reviewer_ancestor_revision_is_a_live_incremental_dependency(self):
        from seraph_platform.core import encode
        from seraph_platform.interpretation_decision import template
        from seraph_platform.identity_revision_batch import revise_candidates
        parent=self.store.record_source(self.f.admin,self.f.scope,system='synthetic.review-parent',external_id='read-parent',
            content='Synthetic reviewer ancestry',operation_id='read-review-parent')
        self.h.attest(dict(source_id=parent['source_id'],source_revision=1),'read-review-parent')
        with self.store.transaction(read_only=True):document=template(self.store,self.f.admin,self.f.scope,self.aid,2,self.body,['subject_id'])
        approval=self.store.record_source(self.f.admin,self.f.scope,system='manual.endpoint-review',external_id='read-approval-three',
            content=encode(document),operation_id='read-approval-three')
        self.h.trust.source_attest(self.f.admin,self.f.scope,approval['source_id'],source_revision=1,expected_attestation_revision=0,
            status='verified',origin_family='manual-review-parented',origin_ref='synthetic://read-approval-three',reason='Synthetic checked ancestry',
            operation_id='read-approval-three-verified',parents=[dict(source_id=parent['source_id'],source_revision=1)])
        with self.store.transaction():revise_candidates(self.store,self.f.admin,self.f.scope,[dict(assertion_id=self.aid,expected_revision=2,body=self.body,
            endpoint_review=dict(source_id=approval['source_id'],source_revision=1,fields=['subject_id']),revision_operation_id='read-approved-v3',
            attachment_operation_prefix='read-approved-v3-edge:',registration_operation_id='read-approved-v3-inheritance')],reason='Synthetic new reviewed subject')
        self.h.assess(3);reader,api=self.reader()
        with reader.transaction(read_only=True):old=L2SourceRefresh.capture(api,self.f.agent,self.f.scope,query='relationship')
        self.assertIsNotNone(old);self.assertEqual(old.projection.record_count,1)
        self.store.record_source(self.f.admin,self.f.scope,system='synthetic.review-parent',external_id='read-parent',
            content='Synthetic changed reviewer ancestor',expected_revision=1,operation_id='read-parent-changed')
        self.assertEqual(self.search()['total'],0)
        with reader.transaction(read_only=True):
            current=old.refresh(self.f.agent);self.assertIsNotNone(current);self.assertEqual(current.projection.record_count,0)
            self.assertTrue(any(parent['source_id'] in deps for _,_,deps in current.dependencies.rows))
        self.assertEqual(reader.db.total_changes,0)

    def test_approval_dependency_capture_budget_refuses_incomplete_certificate(self):
        reader,_=self.reader()
        with reader.transaction(read_only=True):
            pairs=reader.db.execute('SELECT count(*) FROM (SELECT DISTINCT source_id,source_revision FROM assertion_evidence WHERE scope_id=?)',(self.f.scope,)).fetchone()[0]
            self.assertEqual(pairs,2)
            self.assertIsNone(SourceEvidenceDependencies.capture(reader,self.f.agent,self.f.scope,max_versions=2))
        self.assertEqual(reader.db.total_changes,0)

    def test_corrupt_native_approval_receipt_is_not_treated_as_eligible(self):
        with self.store.transaction():
            guard=self.store.db.execute("SELECT sql FROM sqlite_master WHERE name='immutable_operations_update'").fetchone()[0]
            self.store.db.execute('DROP TRIGGER immutable_operations_update')
            self.store.db.execute("UPDATE operations SET result_json='broken' WHERE operation_id GLOB 'endpoint-review-binding:*'")
            self.store.db.execute(guard)
        before=self.store.db.total_changes
        with self.assertRaises(PlatformError) as error:self.search()
        self.assertEqual(error.exception.code,'MAPPING_INTEGRITY');self.assertEqual(self.store.db.total_changes,before)


if __name__=='__main__':unittest.main()
