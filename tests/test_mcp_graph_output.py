"""Graph wire results preserve L2/L3 and canonical/revision-bound display semantics."""
import copy,unittest
import test_mcp_knowledge_output as fixtures
from seraph_platform import PlatformError
from seraph_platform.tool_outputs import validate
from seraph_platform.entity_redirects import EntityRedirects

class GraphOutputTests(unittest.TestCase):
    def setUp(self):
        self.h=fixtures.KnowledgeOutputTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f
        self.target=self.f.store.create_entity(self.f.owner,self.f.scope,namespace='graph-output',external_key='target',
            type_key='host',name='Synthetic target',operation_id='graph-output-target')['entity_id']
    def relation(self):return self.h.fact('graph-output-relation',subject_id=self.h.entity,predicate='hosts',object_entity_id=self.target)
    def test_modern_and_legacy_graph_keep_accepted_old_and_candidate_new(self):
        key,source=self.relation()
        self.f.store.accept(self.f.owner,self.f.scope,key,assertion_revision=1,expected_assertion_revision=1,
            expected_acceptance_revision=0,reason='Synthetic',operation_id='graph-output-accept')
        body=self.f.store.get_assertion(self.f.owner,self.f.scope,key)['body'];body['text']='Synthetic new candidate'
        self.f.store.revise_assertion(self.f.owner,self.f.scope,key,body=body,source_id=source,source_revision=1,
            expected_revision=1,reason='Synthetic',operation_id='graph-output-new')
        before=self.f.store.db.total_changes
        for version in ('2025-11-25','2025-03-26'):
            value=self.h.rpc('knowledge_graph',version=version)
            self.assertEqual({(e['revision'],e['layer']) for e in value['edges']},{(1,'L3'),(2,'L2')})
            self.assertEqual(value['accepted_relationships'],1)
            accepted=self.h.rpc('knowledge_graph',dict(include_candidates=False),version=version)
            self.assertEqual(len(accepted['edges']),1);self.assertEqual(accepted['edges'][0]['revision'],1)
        self.assertEqual(self.f.store.db.total_changes,before)
    def test_redirected_self_relation_preserves_literal_endpoints_and_aliases(self):
        self.relation()
        with self.f.store.transaction():EntityRedirects(self.f.store)._append_in_transaction(self.f.owner,self.f.scope,
            source_id=self.h.entity,target_id=self.target,state='active',expected_redirect_revision=0,
            expected_source_revision=1,expected_target_revision=1,reason='Synthetic',operation_id='graph-output-alias')
        value=self.h.rpc('knowledge_graph');edge=value['edges'][0]
        self.assertTrue(edge['canonical_self_relation']);self.assertEqual(edge['original_subject'],self.h.entity)
        self.assertFalse(edge['identity_verification_transferred']);self.assertEqual(edge['subject'],edge['target'])
        self.assertIn(self.h.entity,next(n for n in value['nodes'] if n['id']==self.target)['alias_entity_ids'])
    def test_revision_bound_nodes_and_endpoint_dependency_audits_are_preserved(self):
        import test_interpretation_decision as fixture
        from seraph_platform.knowledge_views import KnowledgeViews
        h=fixture.InterpretationDecisionTests();h.setUp();self.addCleanup(h.doCleanups);h.apply(h.source())
        before=h.store.db.total_changes;value=KnowledgeViews(h.store).graph(h.f.admin,h.f.scope)
        validate('knowledge_graph',value,arguments={})
        edge=next(e for e in value['edges'] if e['assertion_id']==h.aid and e['revision']==2)
        self.assertEqual(edge['endpoint_projection'],'revision-bound/1')
        self.assertEqual(edge['endpoint_dependencies']['bindings_checked'],1)
        self.assertTrue(any(n.get('has_revision_bound_references') for n in value['nodes']))
        self.assertEqual(h.store.db.total_changes,before)
    def test_inconsistent_counts_nodes_edges_and_candidate_visibility_are_rejected(self):
        self.relation();value=self.h.rpc('knowledge_graph');bad_values=[]
        for update in ({'accepted_relationships':1},{'candidate_visibility':False},{'nodes':value['nodes']*2},{'edges':value['edges']*2}):
            bad=copy.deepcopy(value);bad.update(update);bad_values.append(bad)
        for update in ({'subject':'missing'},{'id':'wrong'},{'status':'confirmed'},
                {'identity_verification_transferred':False},{'original_subject':'other'}):
            bad=copy.deepcopy(value);bad['edges'][0].update(update);bad_values.append(bad)
        bad=copy.deepcopy(value);bad['nodes'][0]['tags']*=2;bad_values.append(bad)
        bad=copy.deepcopy(value);bad['edges'][0]['endpoint_dependencies']['assertion_revision']=2;bad_values.append(bad)
        for bad in bad_values:
            with self.assertRaises(PlatformError):validate('knowledge_graph',bad)
        with self.assertRaises(PlatformError):validate('knowledge_graph',value,arguments={'include_candidates':False})
    def test_contract_failure_cannot_return_partial_graph(self):
        import test_mcp_record_output as records
        self.relation();original,description=self.f.service.tools['knowledge_graph']
        def broken(*args,**kwargs):
            value=original(*args,**kwargs);value['accepted_relationships']=1;return value
        self.f.service.tools['knowledge_graph']=(broken,description)
        result=records.RecordOutputTests.raw(self,'knowledge_graph',{})
        self.assertTrue(result['isError']);self.assertNotIn('structuredContent',result)
        self.assertEqual(result['content'][0]['text'],'OUTPUT_CONTRACT_INVALID')
