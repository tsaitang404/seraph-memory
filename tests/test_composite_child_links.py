"""Indexed composite-execution candidates never prove the parent association alone."""
import unittest,json
import test_adjustment_composite_views as fixtures
from seraph_platform.queue import JobQueue
from seraph_platform.tool_outputs import validate
from seraph_platform import PlatformError

class CompositeChildLinkTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.CompositeViewTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f;self.api=self.h.api;self.parent=self.h.h.h.key
 def get(self,**extra):
  args=dict(parent_assessment_job_id=self.parent,**extra);v=self.api.children(self.f.agent,self.f.scope,**args);validate('adjustment_composite_children_list',v,arguments=dict(scope_id=self.f.scope,**args));return v
 def fake(self,key,payload=None):return JobQueue(self.f.store).enqueue(self.f.admin,self.f.scope,kind='knowledge.adjust-composite',dedupe_key='child-link-'+str(key),payload=payload or {'assessment_job_id':self.parent},input_versions=[])['id']
 def test_native_child_metadata_is_read_only_and_unverified(self):
  before=list(self.f.store.db.iterdump());v=self.get();self.assertEqual([r['id'] for r in v['items']],[self.h.job['id']]);self.assertFalse(v['relation_verified']);self.assertFalse(v['complete_graph_proven']);self.assertNotIn('Display host',str(v));self.assertEqual(list(self.f.store.db.iterdump()),before)
 def test_paging_follows_exact_cursor(self):
  for n in range(28):self.fake(n)
  a=self.get(limit=10);b=self.get(limit=10,after=a['next_after']);c=self.get(limit=10,after=b['next_after']);ids=[r['id'] for p in (a,b,c) for r in p['items']];self.assertEqual(len(ids),29);self.assertEqual(ids,sorted(set(ids)));self.assertFalse(c['has_more'])
 def test_invalid_oversized_and_nontext_parent_refs_remain_retained(self):
  keys=[self.fake(n) for n in ('broken','large','nontext')]
  for key,raw in zip(keys,('{',json.dumps({'assessment_job_id':self.parent,'x':'x'*270000}),json.dumps({'assessment_job_id':42}))):self.f.store.db.execute('UPDATE jobs SET payload_json=? WHERE id=?',(raw,key))
  self.assertEqual([r['id'] for r in self.get()['items']],[self.h.job['id']]);self.assertTrue(all(self.f.store.db.execute('SELECT 1 FROM jobs WHERE id=?',(key,)).fetchone() for key in keys))
 def test_wrong_parent_and_scope_and_limits_are_errors_not_empty_success(self):
  for args in ({'parent_assessment_job_id':'missing'},{'parent_assessment_job_id':self.h.job['id']},{'parent_assessment_job_id':self.parent,'limit':True}):
   with self.assertRaises(PlatformError):self.api.children(self.f.agent,self.f.scope,**args)
  with self.assertRaises(PlatformError):self.api.children(self.f.agent,self.f.private,parent_assessment_job_id=self.parent)
