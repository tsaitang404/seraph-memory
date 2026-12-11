"""Graph display resolves IDs without rewriting accepted relationship history."""
import unittest
from seraph_platform import PlatformError
import test_knowledge_views as fixtures

class GraphCanonicalTests(unittest.TestCase):
 def setUp(self):
  f=self.f=fixtures.KnowledgeViewsTests();f.setUp();self.addCleanup(f.tearDown)
  self.target=f.store.create_entity(f.owner,f.scope,namespace='test',external_key='canonical-host',type_key='host',name='Canonical host',operation_id='canonical-host')['entity_id']
 def edge(self,a,b):
  f=self.f
  with f.store.transaction():
   f.store.db.execute('INSERT INTO entity_redirect_revisions VALUES (?,?,1,?,?,?,?,?)',(a,f.scope,b,'active','Synthetic','graph-edge-'+a,0))
   f.store.db.execute('INSERT INTO entity_redirect_heads VALUES (?,?,1)',(a,f.scope))
 def test_nodes_collapse_and_edges_retain_original_endpoints(self):
  f=self.f;self.edge(f.a,self.target);before=f.store.db.total_changes
  result=f.views.graph(f.agent,f.scope);nodes={n['id']:n for n in result['nodes']}
  self.assertNotIn(f.a,nodes);self.assertEqual(nodes[self.target]['alias_entity_ids'],[f.a]);self.assertEqual(nodes[self.target]['name'],'Canonical host')
  edge=result['edges'][0];self.assertEqual(edge['subject'],self.target);self.assertEqual(edge['original_subject'],f.a);self.assertEqual(edge['original_target'],f.b)
  self.assertFalse(edge['identity_verification_transferred']);self.assertEqual(edge['revision'],1);self.assertEqual(edge['layer'],'L2')
  self.assertEqual(f.store.get_assertion(f.owner,f.scope,f.claim)['body']['subject_id'],f.a);self.assertEqual(before,f.store.db.total_changes)
 def test_accepted_guard_and_candidate_visibility_remain_separate(self):
  f=self.f;f.accept();self.edge(f.a,self.target)
  result=f.views.graph(f.agent,f.scope,include_candidates=False);self.assertEqual(result['accepted_relationships'],1)
  self.assertEqual(result['edges'][0]['layer'],'L3');self.assertEqual(result['edges'][0]['original_subject'],f.a)
  self.assertEqual(f.store.db.execute('SELECT accepted_revision FROM acceptances WHERE assertion_id=?',(f.claim,)).fetchone()[0],1)
 def test_unaccepted_relationship_not_promoted_by_redirect(self):
  f=self.f;self.edge(f.a,self.target)
  self.assertEqual(f.views.graph(f.agent,f.scope,include_candidates=False)['edges'],[])
 def test_canonical_self_relation_is_explicit_display_metadata(self):
  f=self.f;self.edge(f.a,f.b);edge=f.views.graph(f.agent,f.scope)['edges'][0]
  self.assertEqual(edge['subject'],edge['target']);self.assertTrue(edge['canonical_self_relation']);self.assertNotEqual(edge['original_subject'],edge['original_target'])
 def test_alias_tags_do_not_silently_transfer(self):
  f=self.f;f.views.tags_set(f.owner,f.scope,entity_id=f.a,tags=['old-only'],expected_revision=0,reason='Synthetic',operation_id='old-tags');self.edge(f.a,self.target)
  node=next(n for n in f.views.graph(f.agent,f.scope)['nodes'] if n['id']==self.target)
  self.assertNotIn('old-only',node['tags']);self.assertIn('old-only',f.views.tags_get(f.agent,f.scope,entity_id=f.a)['tags'])
 def test_release_restores_original_nodes_and_edge_endpoints(self):
  f=self.f;self.edge(f.a,self.target)
  with f.store.transaction():
   f.store.db.execute('INSERT INTO entity_redirect_revisions VALUES (?,?,2,NULL,?,?,?,?)',(f.a,f.scope,'released','Synthetic','graph-release',0))
   f.store.db.execute('UPDATE entity_redirect_heads SET revision=2 WHERE source_id=?',(f.a,))
  result=f.views.graph(f.agent,f.scope);self.assertIn(f.a,{n['id'] for n in result['nodes']});self.assertEqual(result['edges'][0]['subject'],f.a);self.assertNotIn('original_subject',result['edges'][0])
 def test_live_scope_permissions_still_required(self):
  f=self.f;self.edge(f.a,self.target);f.store.set_grants(f.owner,f.agent.principal_id,f.scope,[])
  with self.assertRaises(PlatformError):f.views.graph(f.agent,f.scope)

 def edit(self,expected):
  f=self.f
  return f.views.edit(f.owner,f.scope,assertion_id=f.claim,body=f.body,evidence_text='Synthetic correction',expected_assertion_revision=1,expected_acceptance_revision=0,layer='L2',reason='Synthetic',operation_id='guarded-edit',expected_entity_ids=expected)
 def test_changed_canonical_endpoint_rejects_before_any_correction_write(self):
  f=self.f;self.edge(f.a,self.target);before=f.store.db.total_changes
  with self.assertRaises(PlatformError) as error:self.edit({'subject_id':f.a,'object_entity_id':f.b})
  self.assertEqual(error.exception.code,'REVISION_CONFLICT');self.assertEqual(before,f.store.db.total_changes)
 def test_matching_endpoint_guard_appends_explicit_revision(self):
  f=self.f;self.edge(f.a,self.target);result=self.edit({'subject_id':self.target,'object_entity_id':f.b})
  self.assertEqual(result['revision'],2);self.assertEqual(f.store.get_assertion(f.owner,f.scope,f.claim)['body']['subject_id'],self.target)
  self.assertEqual(f.store.get_assertion(f.owner,f.scope,f.claim,1)['body']['subject_id'],f.a)
 def test_incomplete_endpoint_guard_cannot_skip_target_check(self):
  f=self.f;self.edge(f.a,self.target)
  with self.assertRaises(PlatformError) as error:self.edit({'subject_id':self.target})
  self.assertEqual(error.exception.code,'INPUT_INVALID')
