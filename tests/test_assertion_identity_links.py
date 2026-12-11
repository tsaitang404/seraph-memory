"""Receipt-backed metadata associations preserve facts; adoption stays closed."""
from contextlib import closing
from unittest.mock import patch
import sqlite3,unittest
from seraph_platform import PlatformStore,PlatformError
from seraph_platform.assertion_identity_links import AssertionIdentityLinks
from seraph_platform.entity_redirects import EntityRedirects
from seraph_platform.identity_fact_retention import checkpoint
import test_entity_merge_core as fixtures


class AssertionIdentityLinkTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.CoreMergeTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f;self.store=self.f.store;self.api=AssertionIdentityLinks(self.store)
  self.a=self.h.claim['assertion_id'];body=dict(self.store.get_assertion(self.f.admin,self.f.scope,self.a)['body'],subject_id=self.h.ids[1],text='Synthetic duplicate structured statement')
  self.b=self.store.create_assertion(self.f.admin,self.f.scope,body=body,source_id=self.h.proof['source_id'],source_revision=1,operation_id='identity-link-target')['assertion_id']
  with self.store.transaction():EntityRedirects(self.store)._append_in_transaction(self.f.admin,self.f.scope,source_id=self.h.ids[0],target_id=self.h.ids[1],state='active',expected_redirect_revision=0,expected_source_revision=1,expected_target_revision=1,reason='Synthetic existing entity identity',operation_id='seed-entity-identity')
  with self.store.transaction(read_only=True):self.identity=self.api._identity(self.f.scope,self.a,1,[0,0,0],{})
 def link(self,**changes):
  args=dict(source_id=self.a,target_id=self.b,state='active',expected_link_revision=0,expected_source_revision=1,expected_target_revision=1,identity_digest=self.identity,reason='Synthetic canonical knowledge association',operation_id='native-knowledge-association');args.update(changes)
  return self.api._append_local(self.f.admin,self.f.scope,**args)
 def resolve(self,aid=None):return self.api.resolve(self.f.agent,self.f.scope,assertion_id=aid or self.a)
 def snapshot(self):return list(self.store.db.iterdump())
 def test_unassociated_resolution_is_read_only_metadata(self):
  before=self.snapshot();value=self.resolve();self.assertEqual(value['canonical_id'],self.a);self.assertFalse(value['redirected']);self.assertFalse(value['ingestion_adoption_ready']);self.assertEqual(before,self.snapshot())
 def test_link_receipt_reopen_and_exact_retry_preserve_all_knowledge_rows(self):
  with self.store.transaction(read_only=True):before=checkpoint(self.store,self.f.scope,[self.a,self.b])
  result=self.link();self.assertFalse(result['coalescence_complete']);self.assertEqual(self.resolve()['canonical_id'],self.b)
  with self.store.transaction(read_only=True):self.assertEqual(before,checkpoint(self.store,self.f.scope,[self.a,self.b]))
  snapshot=self.snapshot();self.assertEqual(self.link(),result);self.assertEqual(snapshot,self.snapshot())
  with closing(PlatformStore(self.store.path,clock=self.store.clock)) as reopened:self.assertEqual(AssertionIdentityLinks(reopened).resolve(self.f.agent,self.f.scope,assertion_id=self.a)['canonical_id'],self.b)
  with self.assertRaises(PlatformError) as caught:self.link(reason='Synthetic different intent')
  self.assertEqual(caught.exception.code,'OPERATION_REUSED')
 def test_existing_ingestion_does_not_adopt_incomplete_association(self):
  self.link();body=self.store.get_assertion(self.f.admin,self.f.scope,self.b)['body'];before=self.snapshot()
  with self.assertRaises(PlatformError) as caught:self.store.create_assertion(self.f.admin,self.f.scope,body=body,source_id=self.h.proof['source_id'],source_revision=1,operation_id='not-ready-adoption')
  self.assertEqual(caught.exception.code,'IDENTITY_AMBIGUOUS');self.assertEqual(before,self.snapshot())
 def test_revision_and_wrong_semantic_digest_fail_without_partial_history(self):
  for change,code in [(dict(expected_source_revision=2),'REVISION_CONFLICT'),(dict(expected_target_revision=2),'REVISION_CONFLICT'),(dict(identity_digest='0'*64),'ASSERTION_IDENTITY_REVIEW_REQUIRED')]:
   with self.subTest(change=change):
    before=self.snapshot()
    with self.assertRaises(PlatformError) as caught:self.link(**change)
    self.assertEqual(caught.exception.code,code);self.assertEqual(before,self.snapshot())
 def test_later_target_change_makes_association_stale_and_release_is_recoverable(self):
  self.link();record=self.store.get_assertion(self.f.admin,self.f.scope,self.b)
  self.store.revise_assertion(self.f.admin,self.f.scope,self.b,body=dict(record['body'],object_value={'type':'string','value':'changed'}),source_id=self.h.proof['source_id'],source_revision=1,expected_revision=1,reason='Synthetic later fact change',operation_id='later-link-target-change')
  with self.assertRaises(PlatformError) as caught:self.resolve()
  self.assertEqual(caught.exception.code,'ASSERTION_IDENTITY_STALE')
  self.link(target_id=None,state='released',expected_link_revision=1,expected_target_revision=None,identity_digest=None,operation_id='release-stale-association');self.assertEqual(self.resolve()['canonical_id'],self.a)
 def test_immutable_history_heads_and_cycle_guard(self):
  self.link()
  for sql in ['UPDATE assertion_identity_link_revisions SET reason=reason','DELETE FROM assertion_identity_link_revisions','DELETE FROM assertion_identity_link_heads','UPDATE assertion_identity_link_heads SET revision=revision+2']:
   before=self.snapshot()
   with self.assertRaises(sqlite3.IntegrityError),self.store.transaction():self.store.db.execute(sql)
   self.assertEqual(before,self.snapshot())
  with self.assertRaises(PlatformError):self.link(source_id=self.b,target_id=self.a,operation_id='reverse-cycle')
 def test_failure_after_head_write_rolls_back_history_receipt_and_epoch(self):
  before=self.snapshot()
  with patch.object(self.store,'_event',side_effect=RuntimeError('Synthetic association event failure')),self.assertRaises(RuntimeError):self.link()
  self.assertEqual(before,self.snapshot());self.assertEqual(self.link()['link_revision'],1)
 def test_write_permission_ceiling_is_rechecked_on_exact_retry(self):
  from seraph_platform.core import request_authority
  self.link();before=self.snapshot()
  with request_authority([self.f.scope],['read','write','admin']),self.assertRaises(PlatformError) as caught:self.link()
  self.assertEqual(caught.exception.code,'INSUFFICIENT_SCOPE');self.assertEqual(before,self.snapshot())
 def test_nonadmin_and_foreign_scope_fail_without_disclosure(self):
  with self.assertRaises(PlatformError):self.api._append_local(self.f.agent,self.f.scope,source_id=self.a,target_id=self.b,state='active',expected_link_revision=0,expected_source_revision=1,expected_target_revision=1,identity_digest=self.identity,reason='Synthetic denied',operation_id='denied-association')
  private=self.store.create_scope(self.f.admin,'Synthetic private knowledge links')
  with self.assertRaises(PlatformError):self.api.resolve(self.f.agent,private,assertion_id=self.a)
 def test_missing_native_receipt_or_modified_schema_cannot_route(self):
  self.link();self.store.db.execute('DROP TRIGGER assertion_identity_link_no_update')
  with self.assertRaises(PlatformError) as caught:self.resolve()
  self.assertEqual(caught.exception.code,'ASSERTION_IDENTITY_INTEGRITY')
 def test_association_metadata_does_not_open_existing_entity_merge_scope(self):
  self.link();plan=self.h.preview();self.assertFalse(plan['scope_reference_contract']['supported']);self.assertIn('assertion_identity_link_revisions',plan['scope_reference_contract']['unreviewed_tables'])
 def test_foreign_native_operation_is_not_a_valid_association_receipt(self):
  workspace=self.store._admin(self.f.admin)['workspace_id']
  with self.store.transaction():
   self.store.db.execute('INSERT INTO assertion_identity_link_revisions VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)',(self.a,self.f.scope,1,self.b,'active',1,1,self.identity,workspace,self.f.admin.principal_id,'identity-decision','Synthetic wrong native receipt',float(self.store.clock())))
   self.store.db.execute('INSERT INTO assertion_identity_link_heads VALUES (?,?,?)',(self.a,self.f.scope,1))
  with self.assertRaises(PlatformError) as caught:self.resolve()
  self.assertEqual(caught.exception.code,'ASSERTION_IDENTITY_INTEGRITY')
 def test_sql_cycle_guard_rolls_back_even_without_native_writer_checks(self):
  self.link();before=self.snapshot();workspace=self.store._admin(self.f.admin)['workspace_id']
  with self.assertRaises(sqlite3.IntegrityError),self.store.transaction():
   self.store.db.execute('INSERT INTO assertion_identity_link_revisions VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)',(self.b,self.f.scope,1,self.a,'active',1,1,self.identity,workspace,self.f.admin.principal_id,'identity-decision','Synthetic cycle injection',float(self.store.clock())))
   self.store.db.execute('INSERT INTO assertion_identity_link_heads VALUES (?,?,?)',(self.b,self.f.scope,1))
  self.assertEqual(before,self.snapshot())
 def test_null_active_target_revision_is_rejected_by_storage(self):
  workspace=self.store._admin(self.f.admin)['workspace_id']
  with self.assertRaises(sqlite3.IntegrityError),self.store.transaction():self.store.db.execute('INSERT INTO assertion_identity_link_revisions VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)',(self.a,self.f.scope,1,self.b,'active',1,None,self.identity,workspace,self.f.admin.principal_id,'identity-decision','Synthetic null target revision',float(self.store.clock())))
 def test_source_revision_change_is_stale_but_can_be_released_without_overwrite(self):
  self.link();record=self.store.get_assertion(self.f.admin,self.f.scope,self.a)
  self.store.revise_assertion(self.f.admin,self.f.scope,self.a,body=dict(record['body'],object_value={'type':'string','value':'later-source'}),source_id=self.h.proof['source_id'],source_revision=1,expected_revision=1,reason='Synthetic later source fact',operation_id='later-link-source-change')
  with self.assertRaises(PlatformError) as caught:self.resolve()
  self.assertEqual(caught.exception.code,'ASSERTION_IDENTITY_STALE')
  self.link(target_id=None,state='released',expected_link_revision=1,expected_source_revision=2,expected_target_revision=None,identity_digest=None,operation_id='release-changed-source');self.assertEqual(self.resolve()['canonical_revision'],2)
 def test_chain_and_hop_budget_never_return_a_partial_identity(self):
  entity=self.store.create_entity(self.f.admin,self.f.scope,namespace='association',external_key='third',type_key='host',name='Synthetic third registration',operation_id='third-link-entity')['entity_id'];body=dict(self.store.get_assertion(self.f.admin,self.f.scope,self.b)['body'],subject_id=entity)
  third=self.store.create_assertion(self.f.admin,self.f.scope,body=body,source_id=self.h.proof['source_id'],source_revision=1,operation_id='third-link-assertion')['assertion_id']
  with self.store.transaction():EntityRedirects(self.store)._append_in_transaction(self.f.admin,self.f.scope,source_id=entity,target_id=self.h.ids[1],state='active',expected_redirect_revision=0,expected_source_revision=1,expected_target_revision=1,reason='Synthetic third registration identity',operation_id='third-entity-link')
  self.link();self.link(source_id=self.b,target_id=third,operation_id='second-knowledge-link');self.assertEqual(self.resolve()['canonical_id'],third);self.api.MAX_HOPS=1
  with self.assertRaises(PlatformError) as caught:self.resolve()
  self.assertEqual(caught.exception.code,'ASSERTION_IDENTITY_LIMIT')
 def test_exact_ids_and_read_only_snapshot_context_are_required(self):
  with self.assertRaises(PlatformError):self.api.resolve(self.f.agent,self.f.scope,assertion_id=' '+self.a)
  with self.store.transaction(),self.assertRaises(PlatformError) as caught:self.resolve()
  self.assertEqual(caught.exception.code,'ASSERTION_IDENTITY_CONTEXT')
 def test_history_limit_is_checked_before_loading_full_rows(self):
  from types import SimpleNamespace
  self.link();db=self.store.db;queries=[]
  class Wrapper:
   def __getattr__(self,name):return getattr(db,name)
   def execute(self,sql,*args,**kwargs):
    queries.append(sql)
    if sql.startswith('SELECT revision,coalesce(length(CAST(source_id AS BLOB))'):return SimpleNamespace(fetchall=lambda:[{}]*1001)
    return db.execute(sql,*args,**kwargs)
  self.store.db=Wrapper()
  try:
   with self.assertRaises(PlatformError) as caught:self.resolve()
  finally:self.store.db=db
  self.assertEqual(caught.exception.code,'ASSERTION_IDENTITY_LIMIT');self.assertFalse(any(q.startswith('SELECT * FROM assertion_identity_link_revisions') for q in queries))
