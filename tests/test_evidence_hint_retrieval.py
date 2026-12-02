"""Certified identity hints never replace current source eligibility or grants."""
from contextlib import closing
from unittest.mock import patch
import unittest
from seraph_platform import PlatformError
from seraph_platform.read_evidence_index import ReadEvidenceIndex
from seraph_platform.read_payload_index import ReadPayloadIndex
from seraph_platform.retrieval import Retrieval
import test_prepared_retrieval as fixtures
import test_evidence_withdrawals as withdrawals


class EvidenceHintRetrievalTests(fixtures.PreparedRetrievalTests):
    def setUp(self):
        super().setUp();self.identities=ReadEvidenceIndex(self.f.store);self.identities.rebuild()

    def test_single_source_avoids_edge_prefetch_but_runs_native_validity_checks(self):
        statements=[];self.reader.db.set_trace_callback(statements.append)
        try:
            with patch.object(self.fast,'_source_eligible',wraps=self.fast._source_eligible) as gate:
                actual=self.read();self.assertEqual(gate.call_count,2)
        finally:self.reader.db.set_trace_callback(None)
        self.assertEqual(actual,self.read(self.reference));self.assertEqual(actual['total'],2)
        self.assertTrue(any('LEFT JOIN read_evidence_payloads em' in sql for sql in statements))
        self.assertFalse(any('CROSS JOIN active_assertion_evidence v' in sql for sql in statements))

    def test_multiple_edges_fall_back_and_preserve_all_eligible_sources(self):
        f=self.f;_,source=f.add('memory extra')
        f.store.create_assertion(f.admin,f.scope,body={'text':'memory alpha'},source_id=source['source_id'],source_revision=1,operation_id='hint-extra-edge')
        self.index.rebuild();self.identities.rebuild();statements=[]
        self.reader.db.set_trace_callback(statements.append)
        try:actual=self.read()
        finally:self.reader.db.set_trace_callback(None)
        self.assertEqual(actual,self.read(self.reference))
        claim=next(row for row in actual['items'] if row['assertion_id']==self.claim['assertion_id'])
        self.assertEqual(len(claim['evidence']),2)
        self.assertTrue(any('CROSS JOIN active_assertion_evidence v' in sql for sql in statements))

    def test_key_ordered_batches_keep_all_multi_source_edges_across_boundaries(self):
        f=self.f
        with f.store.transaction():
            for number in range(140):
                claim,source=f.add('memory batched '+str(number))
                if number%3==0:
                    other=f.store.record_source(f.admin,f.scope,system='batch',external_id=str(number),
                        content='Synthetic second source '+str(number),operation_id='batch-source-'+str(number))
                    f.store.create_assertion(f.admin,f.scope,body={'text':'memory batched '+str(number)},
                        source_id=other['source_id'],source_revision=1,operation_id='batch-edge-'+str(number))
        self.index.rebuild();self.identities.rebuild();cursor=None;seen=set();multi=0
        while True:
            page=self.equal(limit=50,**({'cursor':cursor} if cursor else {}))
            for row in page['items']:
                self.assertNotIn(row['assertion_id'],seen);seen.add(row['assertion_id'])
                multi+=len(row['evidence'])==2
            cursor=page['next_cursor']
            if not cursor:break
        self.assertEqual(len(seen),142);self.assertEqual(multi,47)

    def test_same_source_two_revisions_falls_back_and_keeps_only_current_revision(self):
        f=self.f
        f.store.record_source(f.admin,f.scope,system='test',external_id='1',content='Synthetic newer source',expected_revision=1,operation_id='hint-source-next')
        f.store.create_assertion(f.admin,f.scope,body={'text':'memory alpha'},source_id=self.source['source_id'],source_revision=2,operation_id='hint-edge-next')
        self.identities.rebuild();actual=self.equal(query='alpha')
        self.assertEqual(actual['items'][0]['evidence'],[{'source_id':self.source['source_id'],'source_revision':2}])

    def test_missing_stale_or_incomplete_metadata_never_means_missing_knowledge(self):
        self.f.store.db.execute('DELETE FROM read_evidence_payloads WHERE assertion_id=?',(self.claim['assertion_id'],))
        self.equal()
        # A deliberately forged head tests defensive per-row fallback. Normal
        # mutations already mark the whole index building; startup audits reject it.
        self.f.store.db.execute("UPDATE read_evidence_meta SET state='ready'")
        self.equal();self.assertEqual(self.identities.verify_startup()['state'],'quarantined')
        self.identities.rebuild();self.f.store.db.execute('DROP TRIGGER read_evidence_payload_delete_dirty')
        self.equal()

    def test_retracted_source_lineage_is_rechecked_even_with_certified_identity(self):
        from seraph_platform.trust import EvidenceTrust
        f=self.f
        EvidenceTrust(f.store).source_attest(f.admin,f.scope,self.source['source_id'],source_revision=1,expected_attestation_revision=0,status='retracted',origin_family='synthetic',origin_ref='record://synthetic',reason='Synthetic lineage withdrawal',operation_id='hint-lineage')
        self.assertTrue(self.identities.audit()['certified']);self.assertEqual(self.equal()['total'],1)

    def test_revoked_scope_is_rejected_before_identity_readiness_lookup(self):
        f=self.f;f.store.set_grants(f.admin,f.agent.principal_id,f.scope,[])
        with patch.object(ReadEvidenceIndex,'ready_in_snapshot',side_effect=AssertionError('authorize first')):
            with self.assertRaises(PlatformError):self.read()

    def test_ready_identity_and_cached_results_still_observe_time_boundaries(self):
        from datetime import datetime,timezone
        f=self.f;now=[1800000000.0];f.store.clock=lambda:now[0]
        iso=lambda value:datetime.fromtimestamp(value,timezone.utc).isoformat()
        f.add('memory timed hint',valid_from=iso(now[0]+.25),valid_until=iso(now[0]+.5))
        self.index.rebuild();self.identities.rebuild()
        api=Retrieval(self.reader,prepared_bodies=True,result_projection=True)
        for delta,total in ((0,2),(.1,2),(.25,3),(.5,2),(-.1,2)):
            now[0]=1800000000.0+delta
            self.assertTrue(self.identities.audit()['certified'])
            actual=self.read(api);self.assertEqual(actual,self.read(self.reference));self.assertEqual(actual['total'],total)
        self.assertEqual(self.reader.db.total_changes,0)

    def test_concurrent_source_commit_preserves_snapshot_then_rechecks_live_head(self):
        f=self.f
        with self.reader.transaction(read_only=True):
            before=self.read()
            f.store.record_source(f.admin,f.scope,system='test',external_id='1',content='Synthetic concurrent source',expected_revision=1,operation_id='hint-concurrent-source')
            self.assertEqual(self.read(),before);self.assertEqual(self.read(self.reference),before)
        self.assertTrue(self.identities.audit()['certified'])
        self.assertEqual(self.equal()['total'],1);self.assertEqual(self.reader.db.total_changes,0)

    def test_withdrawal_and_zero_active_identity_match_native_recall(self):
        w=withdrawals.WithdrawalTests();w.setUp();self.addCleanup(w.doCleanups)
        _,key,c=w.auto();ReadPayloadIndex(w.f.store).rebuild();identities=ReadEvidenceIndex(w.f.store);identities.rebuild()
        with closing(w.f.store.open_reader()) as reader:
            fast=Retrieval(reader,prepared_bodies=True);plain=Retrieval(reader)
            def compare():
                actual=fast.search(w.f.agent,w.f.scope,query='Service');self.assertEqual(actual,plain.search(w.f.agent,w.f.scope,query='Service'));return actual
            self.assertEqual(compare()['total'],1)
            w.apply(c);self.assertEqual(compare()['total'],0)
            identities.rebuild();self.assertEqual(identities.get(w.f.agent,w.f.scope,key,1).edge_count,0)
            self.assertEqual(compare()['total'],0);self.assertEqual(reader.db.total_changes,0)
