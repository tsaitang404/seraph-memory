"""Indexed stored references are candidates, not authenticated lineage or effects."""
import json,unittest
import test_adjustment_assessment_tasks as fixtures
import test_adjustment_execution_tasks as execution_fixtures
from seraph_platform import PlatformError
from seraph_platform.queue import JobQueue
from seraph_platform.adjustment_links import AdjustmentLinks,LINKS,statement
from seraph_platform.tool_outputs import validate


class AdjustmentLinkTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.AssessmentTaskTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f;self.stage=self.h.enqueue();self.parent=self.stage['payload']['binding']['job_id'];self.api=AdjustmentLinks(self.f.store)
 def get(self,**kw):
  args=dict(parent_kind='plan',parent_job_id=self.parent,**kw);value=self.api.list(self.f.agent,self.f.scope,**args);validate('adjustment_children_list',value,arguments=dict(scope_id=self.f.scope,**args));return value
 def snapshot(self):return list(self.f.store.db.iterdump())
 def fake(self,n,payload=None,scope=None):
  return JobQueue(self.f.store).enqueue(self.f.admin,scope or self.f.scope,kind='knowledge.adjust-assess',dedupe_key='stored-link-'+str(n),payload=payload or dict(schema='seraph.adjustment-assessment-task/2',binding=dict(job_id=self.parent)))
 def test_read_only_link_is_explicitly_unverified_not_a_result_or_approval(self):
  self.f.store.set_grants(self.f.admin,self.f.agent.principal_id,self.f.scope,['read']);before=self.snapshot();value=self.get()
  self.assertEqual([r['id'] for r in value['items']],[self.stage['id']]);self.assertFalse(value['relation_verified']);self.assertFalse(value['complete_graph_proven']);self.assertFalse(value['current_inputs_checked'])
  for row in value['items']:self.assertTrue({'payload','payload_json','result','result_json','input_versions'}.isdisjoint(row))
  self.assertNotIn('A host runs',json.dumps(value));self.assertEqual(self.snapshot(),before)
 def test_pages_use_exact_id_cursor_without_duplicates(self):
  for n in range(28):self.fake(n)
  first=self.get(limit=10);second=self.get(limit=10,after=first['next_after']);third=self.get(limit=10,after=second['next_after'])
  ids=[r['id'] for page in (first,second,third) for r in page['items']]
  self.assertEqual(len(ids),29);self.assertEqual(ids,sorted(set(ids)));self.assertFalse(third['has_more'])
 def test_other_parents_and_scopes_do_not_leak_metadata(self):
  self.fake('other-parent',dict(binding=dict(job_id='different-parent')));other=self.fake('other-scope',scope=self.f.private)
  value=self.get();self.assertEqual([r['id'] for r in value['items']],[self.stage['id']]);self.assertNotIn(other['id'],json.dumps(value))
 def test_malformed_oversized_and_nontext_payloads_are_retained_not_parsed_as_links(self):
  invalid=self.fake('invalid');large=self.fake('large');nontext=self.fake('nontext',dict(binding=dict(job_id=42)))
  self.f.store.db.execute('UPDATE jobs SET payload_json=? WHERE id=?',('{',invalid['id']))
  self.f.store.db.execute('UPDATE jobs SET payload_json=? WHERE id=?',(json.dumps(dict(binding=dict(job_id=self.parent),extra='x'*270000)),large['id']))
  before=self.snapshot();value=self.get();self.assertEqual([r['id'] for r in value['items']],[self.stage['id']]);self.assertEqual(value['excluded_payloads'],'oversized_invalid_or_nontext_references');self.assertFalse(value['complete_graph_proven']);self.assertEqual(self.snapshot(),before)
  for key in (invalid['id'],large['id'],nontext['id']):self.assertIsNotNone(self.f.store.db.execute('SELECT 1 FROM jobs WHERE id=?',(key,)).fetchone())
 def test_matching_reference_with_corrupt_native_binding_stays_unverified(self):
  child=self.fake('unbound');value=self.get();self.assertIn(child['id'],[r['id'] for r in value['items']]);self.assertFalse(value['relation_verified']);self.assertNotIn('recorded_effects',value)
 def test_wrong_parent_kind_missing_parent_and_private_scope_are_errors_not_empty(self):
  for args in (dict(parent_kind='assessment',parent_job_id=self.parent),dict(parent_kind='plan',parent_job_id='missing'),dict(parent_kind='entity',parent_job_id=self.parent)):
   with self.assertRaises(PlatformError):self.api.list(self.f.agent,self.f.scope,**args)
  with self.assertRaises(PlatformError):self.api.list(self.f.agent,self.f.private,parent_kind='plan',parent_job_id=self.parent)
 def test_both_actual_queries_use_parent_index_without_temporary_sort(self):
  for kind in LINKS:
   rows=self.f.store.db.execute('EXPLAIN QUERY PLAN '+statement(kind),(self.f.scope,self.parent,'',26)).fetchall();plan=' '.join(r[3] for r in rows)
   self.assertIn(LINKS[kind][3],plan);self.assertIn('SEARCH',plan);self.assertNotIn('TEMP B-TREE',plan)
 def test_output_cannot_upgrade_stored_references_to_verified_or_complete(self):
  value=self.get();args=dict(scope_id=self.f.scope,parent_kind='plan',parent_job_id=self.parent)
  for change in ({'relation_verified':True},{'complete_graph_proven':True},{'parent_job_id':'other'},{'child_phase':'execution'},{'next_after':'invented'}):
   with self.assertRaises(PlatformError):validate('adjustment_children_list',{**value,**change},arguments=args)
 def test_revoked_read_and_invalid_limits_do_not_write(self):
  for value in (True,0,101):
   with self.assertRaises(PlatformError):self.get(limit=value)
  self.f.store.set_grants(self.f.admin,self.f.agent.principal_id,self.f.scope,[]);before=self.snapshot()
  with self.assertRaises(PlatformError):self.get()
  self.assertEqual(self.snapshot(),before)
 def test_assessment_parent_returns_execution_metadata_only(self):
  h=execution_fixtures.ExecutionTaskTests();h.setUp();self.addCleanup(h.doCleanups);job=h.enqueue();parent=job['payload']['assessment_job_id'];before=list(h.f.store.db.iterdump())
  value=AdjustmentLinks(h.f.store).list(h.f.agent,h.f.scope,parent_kind='assessment',parent_job_id=parent)
  validate('adjustment_children_list',value,arguments=dict(scope_id=h.f.scope,parent_kind='assessment',parent_job_id=parent));self.assertEqual(value['child_phase'],'execution');self.assertEqual([r['id'] for r in value['items']],[job['id']]);self.assertEqual(list(h.f.store.db.iterdump()),before)
