"""Current native lineage dependency coverage, without incremental activation."""
import json,unittest
import test_reader_version as fixtures
from seraph_platform import PlatformError
from seraph_platform.core import digest,request_authority
from seraph_platform.trust import EvidenceTrust
from seraph_platform.cache_lineage import SYSTEM
from seraph_platform.read_source_heads import SourceHeads,SourceHeadChanges,SourceHeadDependencies


class SourceDependencyTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.ReaderVersionTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.root=self.source('root');self.child=self.source('child');self.other=self.source('other')

    def source(self,name):
        f=self.f
        return f.store.record_source(f.owner,f.scope,system='synthetic',external_id=name,content='Synthetic '+name,operation_id='source-'+name)['source_id']

    def advance(self,name):
        f=self.f
        f.store.record_source(f.owner,f.scope,system='synthetic',external_id=name,content='Synthetic revised '+name,expected_revision=1,operation_id='revise-'+name)

    def heads(self):return SourceHeads.capture(self.f.reader,self.f.agent,self.f.scope)

    def restore_metadata(self,child,parent,revision=0):
        f=self.f
        return f.store.record_source(f.owner,f.scope,system=SYSTEM,external_id=digest([child,1]),content=json.dumps({'parent_source_id':parent,'parent_source_revision':1,'kind':'original'}),expected_revision=revision,operation_id='restore-'+child+'-'+str(revision))['source_id']

    def test_ancestor_update_invalidates_child_without_changing_child_head(self):
        f=self.f;trust=EvidenceTrust(f.store)
        trust.source_attest(f.owner,f.scope,self.child,source_revision=1,expected_attestation_revision=0,status='verified',origin_family='synthetic',origin_ref='fixture',reason='Synthetic parent',operation_id='attest-child',parents=[{'source_id':self.root,'source_revision':1}])
        with f.reader.transaction(read_only=True):old=self.heads()
        self.advance('root')
        with f.reader.transaction(read_only=True):
            current=self.heads();changes=current.changes_from(old,f.agent);dependencies=SourceHeadDependencies.capture(current,f.agent)
            self.assertEqual(changes.revised,((self.root,1,2),));self.assertEqual(set(dependencies.affected_by(changes,f.agent)),{self.root,self.child})
            self.assertTrue(EvidenceTrust(f.reader).lineage(f.scope,self.child,1)['invalid_ancestor'])
        self.assertEqual(f.reader.db.total_changes,0)

    def test_restore_metadata_head_is_a_dependency_even_though_not_a_provenance_node(self):
        f=self.f;metadata=self.restore_metadata(self.child,self.root);self.advance('other')
        with f.reader.transaction(read_only=True):
            old=self.heads();self.assertFalse(EvidenceTrust(f.reader).lineage(f.scope,self.child,1)['invalid_ancestor'])
        self.assertEqual(self.restore_metadata(self.child,self.other,1),metadata)
        with f.reader.transaction(read_only=True):
            current=self.heads();changes=current.changes_from(old,f.agent);dependencies=SourceHeadDependencies.capture(current,f.agent)
            self.assertEqual(changes.revised,((metadata,1,2),));self.assertIn(self.child,dependencies.affected_by(changes,f.agent))
            observed=set();trust=EvidenceTrust(f.reader)
            actual=trust.lineage(f.scope,self.child,1,_head_dependencies=observed)
            self.assertEqual(actual,trust.lineage(f.scope,self.child,1));self.assertNotIn(metadata,actual['visited'])
            self.assertTrue(actual['invalid_ancestor']);self.assertTrue({metadata,self.child,self.other}<=observed)

    def test_budget_or_cycle_returns_no_partial_dependency_snapshot(self):
        f=self.f
        with f.reader.transaction(read_only=True):
            heads=self.heads();self.assertIsNone(SourceHeadDependencies.capture(heads,f.agent,max_edges=1))
            self.assertIsNone(SourceHeadDependencies.capture(heads,f.agent,max_bytes=512))
        self.restore_metadata(self.root,self.child);self.restore_metadata(self.child,self.root)
        with f.reader.transaction(read_only=True):self.assertIsNone(SourceHeadDependencies.capture(self.heads(),f.agent))

    def test_additions_removals_identity_changes_or_regressions_require_full_recheck(self):
        f=self.f
        with f.reader.transaction(read_only=True):
            dependencies=SourceHeadDependencies.capture(self.heads(),f.agent)
            for change in (SourceHeadChanges(('new',),(),(),()),SourceHeadChanges((),('old',),(),()),SourceHeadChanges((),(),(),(self.root,)),SourceHeadChanges((),(),((self.root,2,1),),()),SourceHeadChanges((),(),(('unknown',1,2),),())):
                self.assertIsNone(dependencies.affected_by(change,f.agent))
            self.assertEqual(dependencies.affected_by(SourceHeadChanges((),(),(),()),f.agent),())

    def test_missing_or_malformed_restore_parent_cannot_yield_partial_dependencies(self):
        f=self.f
        for revision,content in enumerate(({'parent_source_id':'missing-synthetic-parent','parent_source_revision':1},{'parent_source_id':self.root})):
            f.store.record_source(f.owner,f.scope,system=SYSTEM,external_id=digest([self.child,1]),content=json.dumps(content),expected_revision=revision,operation_id='malformed-restore-'+str(revision))
            with f.reader.transaction(read_only=True):self.assertIsNone(SourceHeadDependencies.capture(self.heads(),f.agent))
        self.assertEqual(f.reader.db.total_changes,0)

    def test_current_owner_and_authorization_ceiling_are_required(self):
        f=self.f
        with f.reader.transaction(read_only=True):
            heads=self.heads();dependencies=SourceHeadDependencies.capture(heads,f.agent)
            with self.assertRaises(ValueError):SourceHeadDependencies.capture(heads,f.owner)
            with request_authority([f.scope],[]),self.assertRaises(PlatformError):SourceHeadDependencies.capture(heads,f.agent)
            with request_authority([f.scope],[]),self.assertRaises(PlatformError):dependencies.affected_by(SourceHeadChanges((),(),(),()),f.agent)
        with self.assertRaises(ValueError):SourceHeadDependencies.capture(heads,f.agent)
        with self.assertRaises(ValueError):dependencies.affected_by(SourceHeadChanges((),(),(),()),f.agent)

    def test_invalid_budget_and_collector_type_do_not_start_lineage_reads(self):
        f=self.f
        with f.reader.transaction(read_only=True):
            heads=self.heads()
            for kwargs in ({'max_edges':True},{'max_edges':0},{'max_bytes':511}):
                with self.assertRaises(ValueError):SourceHeadDependencies.capture(heads,f.agent,**kwargs)
        with self.assertRaises(ValueError):EvidenceTrust(f.store).lineage(f.scope,self.root,1,_head_dependencies=[])
