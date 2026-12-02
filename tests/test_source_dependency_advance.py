"""Derived dependency inventories must equal an independent full capture."""
from dataclasses import replace
from unittest.mock import patch
import json,unittest
import test_read_source_impact as fixtures
from seraph_platform import PlatformError
from seraph_platform.core import digest,request_authority
from seraph_platform.cache_lineage import SYSTEM
from seraph_platform.trust import EvidenceTrust


class DependencyAdvanceTests(unittest.TestCase):
    def setUp(self):
        self.h=fixtures.SourceImpactTests();self.h.setUp();self.addCleanup(self.h.doCleanups)
        self.f=self.h.store

    def compare(self,old,**kwargs):
        current=old.advance(self.f.agent,**kwargs);full=self.h.capture(**kwargs)
        self.assertIsNotNone(current);self.assertIsNotNone(full)
        self.assertEqual(current.rows,full.rows);self.assertEqual(current.accounted_bytes,full.accounted_bytes)
        self.assertEqual(current.affected_since(old,self.f.agent),full.affected_since(old,self.f.agent))
        return current

    def test_only_ancestor_affected_chain_is_recomputed(self):
        self.h.parent();old=self.h.before();self.h.f.advance('root');seen=[];native=EvidenceTrust.lineage
        def tracked(trust,scope,source,revision,**kwargs):
            seen.append((source,revision));return native(trust,scope,source,revision,**kwargs)
        with self.f.reader.transaction(read_only=True):
            with patch.object(EvidenceTrust,'lineage',new=tracked):current=old.advance(self.f.agent)
            self.assertEqual(seen,[(self.h.child,1)])
            full=self.h.capture();self.assertEqual(current.rows,full.rows)
            unchanged=next(row for row in old.rows if row[0]==self.h.f.other)
            self.assertTrue(any(row is unchanged for row in current.rows))
            self.assertEqual(current.affected_since(old,self.f.agent).assertion_ids,(self.h.assertion,))
        self.assertEqual(self.f.reader.db.total_changes,0)

    def test_parent_replacement_and_later_former_parent_revision(self):
        self.h.f.restore_metadata(self.h.child,self.h.root);old=self.h.before()
        self.h.f.restore_metadata(self.h.child,self.h.f.other,1)
        with self.f.reader.transaction(read_only=True):current=self.compare(old)
        self.h.f.advance('root')
        with self.f.reader.transaction(read_only=True):
            with patch.object(EvidenceTrust,'lineage',side_effect=AssertionError('Former parent is no longer a dependency')):
                latest=current.advance(self.f.agent)
            self.assertEqual(latest.rows,self.h.capture().rows)
            self.assertEqual(latest.affected_since(current,self.f.agent).assertion_ids,())

    def test_falsey_existing_metadata_still_marks_its_new_parent_chain(self):
        f=self.f;child=self.h.child
        f.store.record_source(f.owner,f.scope,system=SYSTEM,external_id=digest([child,1]),content='null',operation_id='null-metadata')
        old=self.h.before()
        f.store.record_source(f.owner,f.scope,system=SYSTEM,external_id=digest([child,1]),content=json.dumps({'parent_source_id':self.h.root,'parent_source_revision':1,'kind':'original'}),expected_revision=1,operation_id='new-parent')
        with f.reader.transaction(read_only=True):
            current=self.compare(old);self.assertEqual(current.affected_since(old,f.agent).assertion_ids,(self.h.assertion,))

    def test_historical_evidence_version_keeps_its_own_parent_dependencies(self):
        f=self.f
        source=f.store.record_source(f.owner,f.scope,system='memory.l1/1',external_id='historical',content='old',operation_id='historical')['source_id']
        self.h.fact(source)
        EvidenceTrust(f.store).source_attest(f.owner,f.scope,source,source_revision=1,expected_attestation_revision=0,status='verified',origin_family='synthetic',origin_ref='fixture',reason='Parent',operation_id='historical-parent',parents=[{'source_id':self.h.root,'source_revision':1}])
        f.store.record_source(f.owner,f.scope,system='memory.l1/1',external_id='historical',content='new',expected_revision=1,operation_id='historical-new')
        old=self.h.before();self.h.f.advance('root')
        with f.reader.transaction(read_only=True):self.compare(old)

    def test_noop_unreferenced_revision_and_budget_or_anchor_rejection(self):
        old=self.h.before()
        with self.f.reader.transaction(read_only=True):
            with patch.object(EvidenceTrust,'lineage',side_effect=AssertionError('No changed dependencies')):self.assertIsNotNone(old.advance(self.f.agent))
        self.h.f.advance('root')
        with self.f.reader.transaction(read_only=True):
            with patch.object(EvidenceTrust,'lineage',side_effect=AssertionError('Unreferenced source')):current=old.advance(self.f.agent)
            self.assertEqual(current.rows,self.h.capture().rows)
            for kwargs in ({'max_versions':1},{'max_edges':1},{'max_bytes':512}):self.assertIsNone(old.advance(self.f.agent,**kwargs))
            self.assertIsNone(replace(old,rows=()).advance(self.f.agent))
            with self.assertRaises(ValueError):old.advance(self.f.agent,max_edges=True)

    def test_any_non_source_mutation_or_new_metadata_requires_full_capture(self):
        old=self.h.before();self.h.fact(self.h.root)
        with self.f.reader.transaction(read_only=True),patch.object(EvidenceTrust,'lineage',side_effect=AssertionError('Classifier must reject first')):
            self.assertIsNone(old.advance(self.f.agent))
        old=self.h.before();self.h.f.restore_metadata(self.h.child,self.h.root)
        with self.f.reader.transaction(read_only=True):self.assertIsNone(old.advance(self.f.agent))

    def test_changed_chain_cycle_returns_no_partial_inventory(self):
        self.h.f.restore_metadata(self.h.child,self.h.root);old=self.h.before()
        self.h.f.restore_metadata(self.h.child,self.h.child,1)
        with self.f.reader.transaction(read_only=True):self.assertIsNone(old.advance(self.f.agent));self.assertIsNone(self.h.capture())

    def test_current_authority_and_transaction_precede_reuse(self):
        old=self.h.before()
        with self.assertRaises(ValueError):old.advance(self.f.agent)
        with self.f.reader.transaction(read_only=True):
            self.assertIsNone(old.advance(self.f.owner))
            with request_authority([self.f.scope],[]),self.assertRaises(PlatformError):old.advance(self.f.agent)
        self.f.store.set_grants(self.f.owner,self.f.agent.principal_id,self.f.scope,[])
        with self.f.reader.transaction(read_only=True),self.assertRaises(PlatformError):old.advance(self.f.agent)

    def test_twenty_mixed_source_only_intervals_equal_full_dependency_capture(self):
        import random
        rng=random.Random(2801);self.h.f.restore_metadata(self.h.child,self.h.root);current=self.h.before();metadata_revision=1;active_parent=self.h.root
        for step in range(20):
            if rng.randrange(2):
                parent=self.h.f.other if active_parent==self.h.root else self.h.root
                self.h.f.restore_metadata(self.h.child,parent,metadata_revision);metadata_revision+=1;active_parent=parent
            else:
                name=rng.choice(('root','other','child'))
                head=self.f.store.db.execute("SELECT current_revision FROM sources WHERE scope_id=? AND system='synthetic' AND external_id=?",(self.f.scope,name)).fetchone()[0]
                self.f.store.record_source(self.f.owner,self.f.scope,system='synthetic',external_id=name,content='Synthetic interval '+str(step),expected_revision=head,operation_id='interval-'+str(step))
            with self.f.reader.transaction(read_only=True):current=self.compare(current)
        self.assertEqual(self.f.reader.db.total_changes,0)

    def test_commit_during_revalidation_is_seen_only_in_next_snapshot(self):
        self.h.parent();old=self.h.before();self.h.f.advance('root');native=EvidenceTrust.lineage;committed=[False]
        def concurrent(trust,scope,source,revision,**kwargs):
            if source==self.h.child and not committed[0]:
                committed[0]=True;self.h.f.advance('other')
            return native(trust,scope,source,revision,**kwargs)
        with self.f.reader.transaction(read_only=True):
            with patch.object(EvidenceTrust,'lineage',new=concurrent):current=old.advance(self.f.agent)
            self.assertTrue(committed[0]);self.assertEqual(current.rows,self.h.capture().rows)
        with self.f.reader.transaction(read_only=True):latest=self.compare(current)
        self.assertIsNotNone(latest);self.assertEqual(self.f.reader.db.total_changes,0)

    def test_new_operation_receipt_without_a_revision_conservatively_falls_back(self):
        self.h.f.restore_metadata(self.h.child,self.h.root);old=self.h.before()
        self.h.f.restore_metadata(self.h.child,self.h.root,1)
        with self.f.reader.transaction(read_only=True):
            self.assertIsNone(old.advance(self.f.agent))
            self.assertEqual(self.h.capture().rows,old.rows)
