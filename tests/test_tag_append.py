"""Append preserves old literal labels, historical CAS and semantic duplicates."""
import unittest
from unittest.mock import patch
import test_tag_history as fixtures
from seraph_platform import PlatformError,PlatformStore
from seraph_platform.tool_outputs import validate

class TagAppendTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.TagHistoryTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f;self.entity=self.h.entity;self.api=self.h.api
 def args(self,**kw):
  args=dict(entity_id=self.entity,tags=['Production'],expected_revision=0,reason='Append synthetic labels',operation_id='tag-append');args.update(kw);return args
 def append(self,**kw):return self.api.tags_append(self.f.agent,self.f.scope,**self.args(**kw))
 def test_empty_creation_and_replay_do_not_modify_entity_or_fact_history(self):
  f=self.f;before=[tuple(r) for r in f.store.db.execute('SELECT * FROM entity_revisions')];value=self.append(tags=[' HOST ','host','Production'])
  self.assertEqual(value['previous_revision'],0);self.assertEqual(value['previous_tags'],[]);self.assertEqual(value['added_tags'],['host','production']);self.assertTrue(value['changed']);self.assertEqual(value['revision'],1)
  validate('graph_tags_append',value,arguments=dict(scope_id=f.scope,**self.args(tags=[' HOST ','host','Production'])))
  snapshot=list(f.store.db.iterdump());self.assertEqual(self.append(tags=[' HOST ','host','Production']),value);self.assertEqual(list(f.store.db.iterdump()),snapshot);self.assertEqual([tuple(r) for r in f.store.db.execute('SELECT * FROM entity_revisions')],before)
 def test_union_preserves_old_unicode_values_and_avoids_canonical_equivalent_duplicates(self):
  saved=self.h.set(['\ufdfa'*4,'\u00a8','\u03aa\u0315\u0300']);before=list(saved['tags'])
  value=self.append(tags=['production'],expected_revision=1);self.assertEqual(value['previous_tags'],before);self.assertTrue(set(before).issubset(value['tags']));self.assertEqual(value['added_tags'],['production'])
  repeated=self.append(tags=['\u03aa\u0315\u0300','Production'],expected_revision=2,operation_id='tag-append-equivalent');self.assertFalse(repeated['changed']);self.assertEqual(repeated['revision'],2);self.assertEqual(repeated['tags'],value['tags']);self.assertEqual(self.h.get(tags_revision=1)['tags'],before)
 def test_capacity_failure_never_drops_old_labels_and_existing_requests_are_noop(self):
  saved=self.h.set(['label'+str(i).zfill(2) for i in range(32)]);before=list(self.f.store.db.iterdump())
  with self.assertRaises(PlatformError):self.append(tags=['new','label01'],expected_revision=1)
  self.assertEqual(list(self.f.store.db.iterdump()),before);same=self.append(tags=['LABEL01'],expected_revision=1,operation_id='tag-append-full-noop');self.assertFalse(same['changed']);self.assertEqual(same['tags'],saved['tags'])
 def test_concurrent_independent_label_revision_rejects_old_request(self):
  first=self.h.set(['host']);self.h.set(['host','human'],1);before=list(self.f.store.db.iterdump())
  with self.assertRaises(PlatformError) as error:self.append(expected_revision=first['revision'])
  self.assertEqual(error.exception.code,'REVISION_CONFLICT');self.assertEqual(list(self.f.store.db.iterdump()),before)
 def test_exact_old_receipt_is_not_current_label_state_and_survives_reopen(self):
  first=self.append();self.append(tags=['host'],expected_revision=1,operation_id='tag-append-second');self.assertEqual(self.append(),first);f=self.f
  other=PlatformStore(f.store.path,clock=f.clock)
  try:
   from seraph_platform.knowledge_views import KnowledgeViews
   current=KnowledgeViews(other).tags_get(f.agent,f.scope,entity_id=self.entity);self.assertEqual(current['revision'],2);self.assertEqual(current['tags'],['host','production'])
  finally:other.close()
 def test_scope_readonly_invalid_input_and_credentials_are_rejected(self):
  f=self.f;before=list(f.store.db.iterdump())
  for changes in (dict(tags=[]),dict(tags=['x']*33),dict(tags=[' ']),dict(tags=['x'*65]),dict(tags=['password=synthetic-private']),dict(reason='password=synthetic-private'),dict(expected_revision=True)):
   with self.assertRaises(PlatformError):self.append(**changes)
  with self.assertRaises(PlatformError):self.api.tags_append(f.agent,f.private,**self.args())
  self.assertEqual(list(f.store.db.iterdump()),before);f.store.set_grants(f.admin,f.agent.principal_id,f.scope,['read']);before=list(f.store.db.iterdump())
  with self.assertRaises(PlatformError):self.append()
  self.assertEqual(list(f.store.db.iterdump()),before)
 def test_source_write_interruption_rolls_back_metadata_and_receipts(self):
  native=self.f.store.record_source;before=list(self.f.store.db.iterdump())
  def interrupted(*args,**kw):native(*args,**kw);raise RuntimeError('Synthetic append interruption')
  with patch.object(self.f.store,'record_source',side_effect=interrupted),self.assertRaises(RuntimeError):self.append()
  self.assertEqual(list(self.f.store.db.iterdump()),before);self.assertTrue(self.append()['changed'])

 def test_label_append_is_not_identity_fact_or_trilium_content_edit(self):
  from seraph_platform.trilium_mapping import TriliumMapping
  f=self.f;mapping=TriliumMapping(f.store);snapshot=mapping.snapshot(f.admin,f.scope,self.entity)
  before={name:[tuple(r) for r in f.store.db.execute('SELECT * FROM '+name)] for name in ('entity_keys','entity_revisions','assertion_revisions','acceptances')}
  self.append()
  for name,rows in before.items():self.assertEqual([tuple(r) for r in f.store.db.execute('SELECT * FROM '+name)],rows)
  self.assertEqual(f.store.db.execute('SELECT COUNT(*) FROM jobs').fetchone()[0],0);self.assertEqual(mapping.snapshot(f.admin,f.scope,self.entity),snapshot)
