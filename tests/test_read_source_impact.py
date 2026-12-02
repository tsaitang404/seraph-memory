"""Evidence-version impact candidates are not returned knowledge."""
import unittest
from dataclasses import replace
import test_read_source_dependencies as fixtures
from seraph_platform import PlatformError
from seraph_platform.core import request_authority
from seraph_platform.read_source_impact import SourceEvidenceDependencies
from seraph_platform.trust import EvidenceTrust


class SourceImpactTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.SourceDependencyTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.store=self.f.f;self.root=self.f.root;self.child=self.f.child
        self.assertion=self.fact(self.child)
        self.unrelated=self.fact(self.f.other)

    def fact(self,source,revision=1):
        f=self.store
        return f.store.create_assertion(f.owner,f.scope,body={'text':'Synthetic fact '+source+str(revision)},
                    source_id=source,source_revision=revision,operation_id='fact-'+source+str(revision))['assertion_id']

    def capture(self,**kwargs):
        f=self.store
        return SourceEvidenceDependencies.capture(f.reader,f.agent,f.scope,**kwargs)

    def before(self):
        with self.store.reader.transaction(read_only=True):return self.capture()

    def parent(self):
        f=self.store
        EvidenceTrust(f.store).source_attest(f.owner,f.scope,self.child,source_revision=1,expected_attestation_revision=0,
            status='verified',origin_family='synthetic',origin_ref='fixture',reason='Synthetic parent',operation_id='parent',
            parents=[{'source_id':self.root,'source_revision':1}])

    def test_ancestor_revision_selects_only_dependent_evidence_and_assertions(self):
        self.parent();old=self.before();self.f.advance('root');f=self.store
        with f.reader.transaction(read_only=True):
            impact=self.capture().affected_since(old,f.agent)
            self.assertEqual(impact.assertion_ids,(self.assertion,));self.assertEqual(impact.evidence_versions,((self.child,1),))
            self.assertEqual(impact.revision_steps,1)
        self.assertEqual(f.reader.db.total_changes,0)

    def test_historical_l1_evidence_uses_its_own_revision_lineage(self):
        f=self.store
        source=f.store.record_source(f.owner,f.scope,system='memory.l1/1',external_id='historical',content='Synthetic old',operation_id='l1')['source_id']
        assertion=self.fact(source)
        EvidenceTrust(f.store).source_attest(f.owner,f.scope,source,source_revision=1,expected_attestation_revision=0,
            status='verified',origin_family='synthetic',origin_ref='fixture',reason='Historical parent',operation_id='l1-parent',
            parents=[{'source_id':self.root,'source_revision':1}])
        f.store.record_source(f.owner,f.scope,system='memory.l1/1',external_id='historical',content='Synthetic new',expected_revision=1,operation_id='l1-new')
        old=self.before();self.f.advance('root')
        with f.reader.transaction(read_only=True):
            impact=self.capture().affected_since(old,f.agent)
            self.assertEqual(impact.assertion_ids,(assertion,));self.assertEqual(impact.evidence_versions,((source,1),))

    def test_restore_metadata_revision_tracks_child(self):
        self.f.restore_metadata(self.child,self.root);old=self.before()
        self.f.restore_metadata(self.child,self.f.other,1);f=self.store
        with f.reader.transaction(read_only=True):self.assertEqual(self.capture().affected_since(old,f.agent).assertion_ids,(self.assertion,))

    def test_union_keeps_old_dependency_even_if_new_metadata_replaces_parent(self):
        self.f.restore_metadata(self.child,self.root);old=self.before();self.f.advance('root')
        self.f.restore_metadata(self.child,self.f.other,1);f=self.store
        with f.reader.transaction(read_only=True):self.assertEqual(self.capture().affected_since(old,f.agent).assertion_ids,(self.assertion,))

    def test_no_change_and_unreferenced_source_revision_return_empty_candidates(self):
        old=self.before();f=self.store
        with f.reader.transaction(read_only=True):self.assertEqual(self.capture().affected_since(old,f.agent).assertion_ids,())
        self.f.advance('root')
        with f.reader.transaction(read_only=True):
            impact=self.capture().affected_since(old,f.agent);self.assertEqual(impact.assertion_ids,());self.assertEqual(impact.revision_steps,1)

    def test_other_mutations_and_incomplete_dependency_inventory_reject(self):
        old=self.before();self.f.advance('child');f=self.store
        with f.reader.transaction(read_only=True):self.assertIsNone(self.capture().affected_since(replace(old,rows=()),f.agent))
        f.store.db.execute('UPDATE scopes SET name=? WHERE id=?',('Renamed',f.scope))
        with f.reader.transaction(read_only=True):self.assertIsNone(self.capture().affected_since(old,f.agent))

    def test_result_and_capture_budgets_never_return_partial_candidates(self):
        self.parent();self.fact(self.root);old=self.before();self.f.advance('root');f=self.store
        with f.reader.transaction(read_only=True):
            current=self.capture();self.assertIsNone(current.affected_since(old,f.agent,max_assertions=1))
            self.assertIsNone(current.affected_since(old,f.agent,max_bytes=512))
            self.assertIsNone(self.capture(max_versions=1));self.assertIsNone(self.capture(max_edges=1));self.assertIsNone(self.capture(max_bytes=512))
            for kwargs in ({'max_versions':True},{'max_edges':0},{'max_bytes':511}):
                with self.assertRaises(ValueError):self.capture(**kwargs)
            with self.assertRaises(ValueError):current.affected_since(old,f.agent,max_assertions=True)

    def test_cycle_and_authorization_fail_closed(self):
        f=self.store;old=self.before()
        with f.reader.transaction(read_only=True):
            current=self.capture()
            with request_authority([f.scope],[]),self.assertRaises(PlatformError):current.affected_since(old,f.agent)
        self.assertIsNone(current.affected_since(old,f.agent))
        self.f.restore_metadata(self.root,self.child);self.f.restore_metadata(self.child,self.root)
        with f.reader.transaction(read_only=True):self.assertIsNone(self.capture())

    def test_candidates_cover_every_changed_native_l2_record(self):
        from seraph_platform.retrieval import Retrieval
        self.parent();f=self.store;api=Retrieval(f.reader)
        def records():
            return {row['assertion_id']:row for row in api._eligible(f.agent,f.scope,'L2',None,['synthetic'])}
        with f.reader.transaction(read_only=True):old=self.capture();before=records()
        self.assertIn(self.assertion,before);self.assertIn(self.unrelated,before)
        self.f.advance('root')
        with f.reader.transaction(read_only=True):
            current=self.capture();impact=current.affected_since(old,f.agent);after=records()
            changed={key for key in before.keys() | after.keys() if before.get(key)!=after.get(key)}
            self.assertEqual(changed,{self.assertion});self.assertTrue(changed<=set(impact.assertion_ids))
            # This is a test-only comparison, not an incremental production path.
            rebuilt={key:value for key,value in before.items() if key not in impact.assertion_ids}
            for row in api._eligible(f.agent,f.scope,'L2',None,['synthetic'],_assertion_ids=impact.assertion_ids):
                rebuilt[row['assertion_id']]=row
            self.assertEqual(rebuilt,after)

    def test_real_revalidation_merge_restores_previously_ineligible_record(self):
        from seraph_platform.retrieval import Retrieval,results_digest
        from seraph_platform.reader_version import ReaderDatabaseVersion
        from seraph_platform.retrieval_time import TemporalEligibility
        from seraph_platform.retrieval_projection import L2ResultProjections
        from seraph_platform.read_result_merge import merge_revalidated
        f=self.store;self.f.restore_metadata(self.child,self.root);self.f.advance('root')
        api=Retrieval(f.reader);cache=L2ResultProjections()
        with f.reader.transaction(read_only=True):
            old=self.capture();before=api._eligible(f.agent,f.scope,'L2',None,['synthetic'])
            before.sort(key=lambda row:(-row['score'],row['assertion_id']))
            projection=cache.put('test',ReaderDatabaseVersion.capture(f.reader),TemporalEligibility(f.reader.clock()),before)
        self.assertNotIn(self.assertion,{row['assertion_id'] for row in before})
        self.f.restore_metadata(self.child,self.f.other,1)
        with f.reader.transaction(read_only=True):
            current=self.capture();impact=current.affected_since(old,f.agent)
            replacements=api._eligible(f.agent,f.scope,'L2',None,['synthetic'],_assertion_ids=impact.assertion_ids)
            merged=merge_revalidated(projection,impact.assertion_ids,replacements,max_bytes=1024*1024)
            full=api._eligible(f.agent,f.scope,'L2',None,['synthetic']);full.sort(key=lambda row:(-row['score'],row['assertion_id']))
            self.assertIn(self.assertion,{row['assertion_id'] for row in full})
            self.assertEqual(merged.page(0,100),full);self.assertEqual(merged.result_hash,results_digest(full))
            # Old certificates deliberately stay old; this cannot be a new hit.
            self.assertFalse(ReaderDatabaseVersion.capture(f.reader).matches_prior(merged.version))
            self.assertIs(merged.version,projection.version)
        self.assertEqual(f.reader.db.total_changes,0)
