"""End-to-end internal refresh stays bounded to source-only/time-safe cases."""
from dataclasses import replace
from datetime import datetime,timezone
from unittest.mock import patch
import unittest
import test_retrieval as fixtures
from seraph_platform import PlatformError
from seraph_platform.core import request_authority
from seraph_platform.retrieval import Retrieval,results_digest
from seraph_platform.reader_version import ReaderDatabaseVersion
from seraph_platform.read_l2_source_refresh import L2SourceRefresh


class L2SourceRefreshTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.RetrievalTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.first,_=self.f.add('memory alpha');self.f.add('memory beta')
        self.now=[1800000000.0]
        self.reader=self.f.store.open_reader();self.addCleanup(self.reader.close);self.reader.clock=lambda:self.now[0]
        self.api=Retrieval(self.reader)

    def capture(self,**kwargs):
        with self.reader.transaction(read_only=True):return L2SourceRefresh.capture(self.api,self.f.agent,self.f.scope,query='memory',**kwargs)

    def advance(self,index=1):
        f=self.f
        f.store.record_source(f.admin,f.scope,system='test',external_id=str(index),content='Synthetic update '+str(index),expected_revision=1,operation_id='update-'+str(index))

    def assert_full(self,state):
        rows=self.api._eligible(self.f.agent,self.f.scope,'L2',None,['memory']);rows.sort(key=lambda row:(-row['score'],row['assertion_id']))
        self.assertEqual(state.projection.page(0,100),rows);self.assertEqual(state.projection.result_hash,results_digest(rows))
        self.assertTrue(ReaderDatabaseVersion.capture(self.reader).matches_prior(state.projection.version))

    def test_revision_rebinds_only_after_native_batch_revalidation_and_repeat(self):
        old=self.capture();self.advance();f=self.f
        with self.reader.transaction(read_only=True):
            with patch.object(self.api,'_eligible',wraps=self.api._eligible) as scan:current=old.refresh(f.agent)
            self.assertIsNotNone(current);self.assertEqual(scan.call_count,1)
            self.assertEqual(scan.call_args.kwargs['_assertion_ids'],(self.first['assertion_id'],))
            self.assert_full(current);self.assertEqual(current.projection.record_count,1)
            self.assertFalse(ReaderDatabaseVersion.capture(self.reader).matches_prior(old.projection.version))
        self.advance(2)
        with self.reader.transaction(read_only=True):
            last=current.refresh(f.agent);self.assertIsNotNone(last);self.assert_full(last);self.assertEqual(last.projection.record_count,0)
        self.assertEqual(self.reader.db.total_changes,0)

    def test_empty_interval_can_refresh_but_other_table_write_cannot(self):
        old=self.capture();f=self.f
        with self.reader.transaction(read_only=True):self.assert_full(old.refresh(f.agent))
        self.advance();f.store.db.execute('UPDATE scopes SET name=? WHERE id=?',('Renamed',f.scope))
        with self.reader.transaction(read_only=True):self.assertIsNone(old.refresh(f.agent))

    def test_future_candidate_boundary_and_rewind_require_full_requery(self):
        expiry=datetime.fromtimestamp(self.now[0]+1,timezone.utc).isoformat()
        self.f.add('memory scheduled',valid_from=expiry);old=self.capture();self.advance();f=self.f
        self.now[0]+=.5
        with self.reader.transaction(read_only=True):
            current=old.refresh(f.agent);self.assertIsNotNone(current);self.assert_full(current)
        self.now[0]+=.5
        with self.reader.transaction(read_only=True):self.assertIsNone(current.refresh(f.agent))
        self.now[0]=1799999999.0
        with self.reader.transaction(read_only=True):self.assertIsNone(old.refresh(f.agent))

    def test_boundary_crossed_during_batch_or_merge_rejects_publication(self):
        expiry=datetime.fromtimestamp(self.now[0]+1,timezone.utc).isoformat()
        self.f.add('memory expires',valid_until=expiry);old=self.capture();self.advance();native=self.api._eligible
        def crossing(*args,**kwargs):
            rows=native(*args,**kwargs);self.now[0]+=1;return rows
        with self.reader.transaction(read_only=True),patch.object(self.api,'_eligible',side_effect=crossing):self.assertIsNone(old.refresh(self.f.agent))

    def test_corruption_option_change_and_baseline_certificate_mismatch_reject(self):
        old=self.capture();self.advance();f=self.f
        with self.reader.transaction(read_only=True):
            bad=replace(old,projection=replace(old.projection,result_hash='0'*64));self.assertIsNone(bad.refresh(f.agent))
            bad=replace(old,projection=replace(old.projection,version=ReaderDatabaseVersion.capture(self.reader)))
            self.assertIsNone(bad.refresh(f.agent))
            self.api.prepared_bodies=True;self.assertIsNone(old.refresh(f.agent))

    def test_authority_principal_transaction_and_initial_validation(self):
        old=self.capture();f=self.f
        with self.assertRaises(ValueError):old.refresh(f.agent)
        with self.reader.transaction(read_only=True):
            self.assertIsNone(old.refresh(f.admin))
            with request_authority([f.scope],[]),self.assertRaises(PlatformError):old.refresh(f.agent)
            with self.assertRaises(ValueError):L2SourceRefresh.capture(self.api,f.agent,f.scope,query='')
        f.store.set_grants(f.admin,f.agent.principal_id,f.scope,[])
        with self.reader.transaction(read_only=True),self.assertRaises(PlatformError):old.refresh(f.agent)

    def test_initial_oversize_falls_back_without_state(self):
        self.assertIsNone(self.capture(max_bytes=512))

    def test_restore_source_revision_can_add_a_previously_absent_record(self):
        import json
        from seraph_platform.core import digest
        from seraph_platform.cache_lineage import SYSTEM
        f=self.f;_,third=f.add('memory gamma')
        child=f.store.db.execute("SELECT id FROM sources WHERE system='test' AND external_id='1'").fetchone()[0]
        parent=f.store.db.execute("SELECT id FROM sources WHERE system='test' AND external_id='2'").fetchone()[0]
        def metadata(target,revision):
            f.store.record_source(f.admin,f.scope,system=SYSTEM,external_id=digest([child,1]),
                content=json.dumps({'parent_source_id':target,'parent_source_revision':1,'kind':'original'}),
                expected_revision=revision,operation_id='restore-'+str(revision))
        metadata(parent,0);self.advance(2);old=self.capture()
        self.assertEqual(old.projection.record_count,1)
        metadata(third['source_id'],1)
        with self.reader.transaction(read_only=True):
            current=old.refresh(f.agent);self.assertIsNotNone(current);self.assert_full(current)
            self.assertEqual(current.projection.record_count,2)
            self.assertIn(self.first['assertion_id'],{row['assertion_id'] for row in current.projection.page(0,100)})

    def test_concurrent_commit_remains_in_old_wal_snapshot_until_next_refresh(self):
        old=self.capture();self.advance();f=self.f;native=self.api._eligible
        def concurrent(*args,**kwargs):
            rows=native(*args,**kwargs);self.advance(2);return rows
        with self.reader.transaction(read_only=True):
            with patch.object(self.api,'_eligible',side_effect=concurrent):current=old.refresh(f.agent)
            self.assertIsNotNone(current);self.assert_full(current);self.assertEqual(current.projection.record_count,1)
        with self.reader.transaction(read_only=True):
            latest=current.refresh(f.agent);self.assertIsNotNone(latest);self.assert_full(latest);self.assertEqual(latest.projection.record_count,0)

    def test_certified_prepared_indices_still_allow_native_source_revalidation(self):
        from seraph_platform.read_payload_index import ReadPayloadIndex
        from seraph_platform.read_evidence_index import ReadEvidenceIndex
        self.assertTrue(ReadPayloadIndex(self.f.store).rebuild()['certified'])
        self.assertTrue(ReadEvidenceIndex(self.f.store).rebuild()['certified'])
        self.api=Retrieval(self.reader,prepared_bodies=True);old=self.capture();self.advance()
        with self.reader.transaction(read_only=True):
            current=old.refresh(self.f.agent);self.assertIsNotNone(current);self.assert_full(current)
            self.assertEqual(current.projection.record_count,1)

    def test_optional_block_facts_unavailable_uses_complete_merge_fallback(self):
        from seraph_platform.read_result_proofs import ResultBlockProofs
        from seraph_platform.read_result_proofs import EncodedBlockFacts
        with patch.object(EncodedBlockFacts,'finish',return_value=None):
            old=self.capture();self.assertIsNone(old.block_proofs);self.advance()
            with self.reader.transaction(read_only=True):
                current=old.refresh(self.f.agent);self.assertIsNotNone(current);self.assert_full(current)
                self.assertIsNone(current.block_proofs)

    def test_refresh_propagates_validated_facts_without_second_capture(self):
        from seraph_platform.read_result_proofs import ResultBlockProofs
        old=self.capture();self.advance()
        with patch.object(ResultBlockProofs,'capture',side_effect=AssertionError('No second result scan')):
            with self.reader.transaction(read_only=True):
                current=old.refresh(self.f.agent);self.assertIsNotNone(current);self.assert_full(current)
                self.assertTrue(current.block_proofs.matches(current.projection))
            self.advance(2)
            with self.reader.transaction(read_only=True):
                latest=current.refresh(self.f.agent);self.assertIsNotNone(latest);self.assert_full(latest)
                self.assertTrue(latest.block_proofs.matches(latest.projection))

    def test_certified_bodies_are_deferred_inside_capture_and_materialized_on_pages(self):
        from seraph_platform.read_payload_index import ReadPayloadIndex
        from seraph_platform.read_evidence_index import ReadEvidenceIndex
        from seraph_platform.read_result_encoding import PreparedResultBody
        ReadPayloadIndex(self.f.store).rebuild();ReadEvidenceIndex(self.f.store).rebuild()
        self.api=Retrieval(self.reader,prepared_bodies=True);native=self.api._eligible;observed=[]
        def inspect(*args,**kwargs):
            records=native(*args,**kwargs);observed.append((kwargs.get('_defer_prepared_body'),[type(row['body']) for row in records]));return records
        with patch.object(self.api,'_eligible',side_effect=inspect):
            old=self.capture();self.advance()
            with self.reader.transaction(read_only=True):current=old.refresh(self.f.agent)
        self.assertTrue(all(flag for flag,_ in observed));self.assertEqual(observed[0][1],[PreparedResultBody,PreparedResultBody])
        with self.reader.transaction(read_only=True):
            self.assert_full(current);self.assertTrue(all(type(row['body']) is dict for row in current.projection.page(0,100)))

    def test_deferred_newly_eligible_body_restores_exact_native_response(self):
        import json
        from seraph_platform.core import digest
        from seraph_platform.cache_lineage import SYSTEM
        from seraph_platform.read_payload_index import ReadPayloadIndex
        from seraph_platform.read_evidence_index import ReadEvidenceIndex
        from seraph_platform.read_result_encoding import PreparedResultBody
        f=self.f;_,third=f.add('memory gamma')
        child=f.store.db.execute("SELECT id FROM sources WHERE system='test' AND external_id='1'").fetchone()[0]
        parent=f.store.db.execute("SELECT id FROM sources WHERE system='test' AND external_id='2'").fetchone()[0]
        def restore(target,revision):
            f.store.record_source(f.admin,f.scope,system=SYSTEM,external_id=digest([child,1]),
                content=json.dumps({'parent_source_id':target,'parent_source_revision':1,'kind':'original'}),
                expected_revision=revision,operation_id='deferred-restore-'+str(revision))
        restore(parent,0);self.advance(2)
        ReadPayloadIndex(f.store).rebuild();ReadEvidenceIndex(f.store).rebuild()
        self.api=Retrieval(self.reader,prepared_bodies=True);old=self.capture();restore(third['source_id'],1)
        native=self.api._eligible;types=[]
        def inspect(*args,**kwargs):
            rows=native(*args,**kwargs);types.extend(type(row['body']) for row in rows);return rows
        with self.reader.transaction(read_only=True):
            with patch.object(self.api,'_eligible',side_effect=inspect):current=old.refresh(f.agent)
            self.assertEqual(types,[PreparedResultBody]);self.assert_full(current)
            self.assertIn(self.first['assertion_id'],{row['assertion_id'] for row in current.projection.page(0,100)})
