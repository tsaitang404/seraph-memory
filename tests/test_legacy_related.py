"""One-hop graph reads use live eligible evidence, never raw historical edges."""
import unittest
from seraph_platform import PlatformError
from seraph_platform.importer import OfflineImporter
from seraph_platform.legacy_access import LegacyAccess
from seraph_platform.legacy_fact_tools import LegacyFactTools
from seraph_platform.review import KnowledgeReview
import test_platform_core as fixtures


class LegacyRelatedTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.PlatformCase();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.store,self.scope,self.agent=self.f.store,self.f.scope,self.f.agent
        OfflineImporter(self.store).import_data(self.f.admin,self.scope,instance_id='adjacency',data={
            'entities':[{'entity_id':i,'name':name,'entity_type':'service'}
                for i,name in enumerate(('Anchor','Neighbor','Two hops','Disconnected'),1)],
            'facts':[{'fact_id':i,'content':'Fact '+str(i),'category':'project','trust_score':.8}
                for i in range(1,5)],
            'fact_entities':[{'fact_id':i,'entity_id':i} for i in range(1,5)],
            'relations':[{'relation_id':1,'source_entity':1,'target_entity':2,'relation':'uses','fact_id':1},
                {'relation_id':2,'source_entity':2,'target_entity':3,'relation':'uses','fact_id':2}]})
        self.tools=LegacyFactTools(self.store)

    def read(self,**changes):
        args=dict(instance_id='adjacency',action='related',entity='Anchor');args.update(changes)
        return self.tools.read(self.agent,self.scope,**args)

    def ids(self,**changes):return [item['fact_id'] for item in self.read(**changes)['results']]

    def test_one_hop_not_transitive_direct_probe_and_no_writes(self):
        before=self.f.counts()
        self.assertEqual(self.ids(),[1,2])
        self.assertEqual(self.ids(action='probe'),[1])
        self.assertEqual(self.ids(entity='Two hops'),[2,3])
        self.assertEqual(self.ids(entity='Disconnected'),[4])
        self.assertEqual(self.read()['method'],'structural_one_hop_legacy_projection')
        self.assertEqual(before,self.f.counts())

    def test_held_relation_cannot_expand(self):
        relation=LegacyAccess(self.store).resolve(self.agent,self.scope,
            instance_id='adjacency',kind='relation',legacy_id='1')['targets'][0]
        KnowledgeReview(self.store).feedback(self.agent,self.scope,relation['id'],
            assertion_revision=relation['revision'],kind='uncertain',reason='Fixture hold',operation_id='hold-edge')
        self.assertEqual(self.ids(),[1])

    def test_withdrawn_dependency_cannot_expand_or_return(self):
        item=self.read()['results'][0]
        self.tools.remove(self.agent,self.scope,instance_id='adjacency',fact_id=1,
            expected_revisions=item['native_revisions'],expected_fact_revision=item['fact_revision'],
            operation_id='withdraw',reason='Synthetic withdrawal')
        self.assertEqual(self.ids(),[])

    def test_neighbor_fact_hold_and_filters_remain_enforced(self):
        item=self.read()['results'][1]
        assertion,version=next(iter(item['native_revisions'].items()))
        KnowledgeReview(self.store).feedback(self.agent,self.scope,assertion,assertion_revision=version,
            kind='uncertain',reason='Fixture hold',operation_id='hold-neighbor')
        self.assertEqual(self.ids(),[1])
        self.assertEqual(self.ids(category='tool'),[])
        self.assertEqual(self.ids(min_trust=.9),[])
        self.assertEqual(self.ids(limit=1),[1])

    def test_names_are_exact_unambiguous_and_selection_is_bounded(self):
        self.assertEqual(self.ids(entity=' anchor '),[1,2])
        for changes in ({'entity':'Anc'},{'entity':None},{'entities':['Neighbor']},
                {'query':'Fact'},{'limit':True},{'limit':101}):
            with self.assertRaises(PlatformError):self.read(**changes)
        self.store.create_entity(self.f.admin,self.scope,namespace='other',external_key='anchor',
            name='ANCHOR',type_key='service',operation_id='duplicate-name')
        with self.assertRaises(PlatformError) as caught:self.read()
        self.assertEqual(caught.exception.code,'LEGACY_ENTITY_AMBIGUOUS')

    def test_scope_and_instance_must_be_authorized(self):
        with self.assertRaises(PlatformError):self.read(instance_id='missing')
        with self.assertRaises(PlatformError):
            self.tools.read(self.agent,self.f.private,instance_id='adjacency',action='related',entity='Anchor')
        self.store.set_grants(self.f.admin,self.agent.principal_id,self.scope,[])
        with self.assertRaises(PlatformError):self.read()
