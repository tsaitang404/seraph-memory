"""A bound executor may migrate itself, never other unreviewed work."""
import unittest
from unittest.mock import patch
from seraph_platform import PlatformError
from seraph_platform.queue import JobQueue
from seraph_platform.identity_task_census import IdentityTaskCensus
from seraph_platform.entity_redirects import EntityRedirects
import test_entity_merge_core as fixtures


class IdentityTaskMergeTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.CoreMergeTests();self.h.setUp();self.addCleanup(self.h.doCleanups)
  self.f=self.h.f;self.api=IdentityTaskCensus(self.f.store);self.queue=JobQueue(self.f.store)
  self.job=self.queue.enqueue(self.f.admin,self.f.scope,kind='synthetic.native-identity',dedupe_key='native-identity',payload={'source':self.h.ids[0],'target':self.h.ids[1]},input_versions=[dict(type='entity',id=i,revision=1) for i in self.h.ids])
  self.lease=self.queue.claim(self.f.admin,self.f.scope,kinds=['synthetic.native-identity']);self.refresh()
 def refresh(self):
  self.snapshot=self.api.inspect(self.f.admin,self.f.scope,entity_ids=list(self.h.ids));self.plan=self.h.preview()
  self.merge=dict(source_id=self.h.ids[0],target_id=self.h.ids[1],expected_source_revision=1,expected_target_revision=1,plan_digest=self.plan['plan_digest'],decision_source_id=self.h.proof['source_id'],decision_source_revision=1,decision='same_real_entity',reason='Synthetic reviewed native task',operation_id='native-task-merge')
 def finish(self,**changes):
  args=dict(entity_ids=list(self.h.ids),expected_digest=self.snapshot['input_digest'],job_id=self.job['id'],fencing_token=self.lease['fencing_token'],merge=self.merge,confirm_merge=True);args.update(changes)
  return self.api.complete_merge(self.f.admin,self.f.scope,**args)
 def test_native_migration_and_completion_commit_with_old_acceptance_retained(self):
  done=self.finish();self.assertEqual(done['state'],'succeeded');self.assertTrue(done['result']['old_ids_and_history_retained']);self.assertFalse(done['result']['accepted_revisions_transferred'])
  old=self.f.store.get_assertion(self.f.admin,self.f.scope,self.h.claim['assertion_id'],1);new=self.f.store.get_assertion(self.f.admin,self.f.scope,self.h.claim['assertion_id'])
  self.assertEqual(old['body']['subject_id'],self.h.ids[0]);self.assertEqual(new['body']['subject_id'],self.h.ids[1]);self.assertEqual(new['revision'],2)
  self.assertEqual(self.f.store.db.execute('SELECT accepted_revision FROM acceptances WHERE assertion_id=?',(self.h.claim['assertion_id'],)).fetchone()[0],1)
  before=list(self.f.store.db.iterdump());self.assertEqual(self.finish(),done);self.assertEqual(before,list(self.f.store.db.iterdump()))
 def test_failure_after_candidate_writes_rolls_back_job_and_native_receipts(self):
  before=list(self.f.store.db.iterdump())
  with patch.object(EntityRedirects,'_append_in_transaction',side_effect=RuntimeError('Synthetic migration fault')):
   with self.assertRaises(RuntimeError):self.finish()
  self.assertEqual(before,list(self.f.store.db.iterdump()));self.assertEqual(self.finish()['state'],'succeeded')
 def test_other_recoverable_task_remains_blocking_even_without_entity_refs(self):
  other=self.queue.enqueue(self.f.admin,self.f.scope,kind='synthetic.unrelated-looking',dedupe_key='other',payload={});self.refresh();before=list(self.f.store.db.iterdump())
  with self.assertRaises(PlatformError) as caught:self.finish()
  self.assertEqual(caught.exception.code,'IDENTITY_TASKS_IN_FLIGHT');self.assertEqual(before,list(self.f.store.db.iterdump()))
 def test_unknown_scope_data_is_not_waived_by_executor(self):
  self.f.store.db.execute('CREATE TABLE synthetic_scope_notes(id TEXT,scope_id TEXT,content TEXT)');self.f.store.db.execute('INSERT INTO synthetic_scope_notes VALUES (?,?,?)',('one',self.f.scope,'Synthetic unknown references'));self.refresh();before=list(self.f.store.db.iterdump())
  with self.assertRaises(PlatformError) as caught:self.finish()
  self.assertEqual(caught.exception.code,'MERGE_SCOPE_UNSUPPORTED');self.assertEqual(before,list(self.f.store.db.iterdump()))
 def test_projected_collision_still_requires_identity_review(self):
  self.f.add('memory conflicting claim',subject_id=self.h.ids[1],predicate='state',object_value={'type':'string','value':'ready'});self.refresh();before=list(self.f.store.db.iterdump())
  self.assertIn('ASSERTION_IDENTITY_COLLISION',self.plan['blockers'])
  with self.assertRaises(PlatformError) as caught:self.finish()
  self.assertEqual(caught.exception.code,'IDENTITY_REVIEW_REQUIRED');self.assertEqual(before,list(self.f.store.db.iterdump()))
 def test_stale_inventory_and_missing_confirmation_do_not_write(self):
  before=list(self.f.store.db.iterdump())
  with self.assertRaises(PlatformError) as caught:self.finish(confirm_merge=False)
  self.assertEqual(caught.exception.code,'REVIEW_CONFIRMATION_REQUIRED');self.assertEqual(before,list(self.f.store.db.iterdump()))
  self.queue.heartbeat(self.f.admin,self.f.scope,self.job['id'],self.lease['fencing_token'],lease_seconds=100);before=list(self.f.store.db.iterdump())
  with self.assertRaises(PlatformError) as caught:self.finish()
  self.assertEqual(caught.exception.code,'REVISION_CONFLICT');self.assertEqual(before,list(self.f.store.db.iterdump()))
 def test_forged_serialized_guard_is_rejected(self):
  before=list(self.f.store.db.iterdump())
  with self.f.store.transaction(),self.assertRaises(PlatformError) as caught:self.h.apply(_executor={'job_id':self.job['id'],'fencing_token':self.lease['fencing_token']})
  self.assertEqual(caught.exception.code,'IDENTITY_EXECUTOR_CONTEXT');self.assertEqual(before,list(self.f.store.db.iterdump()))

 def test_self_relation_is_not_waived_by_executor(self):
  self.f.add('memory identity relationship',subject_id=self.h.ids[0],predicate='same_as',object_entity_id=self.h.ids[1]);self.refresh();self.assertIn('SELF_RELATION_REVIEW_REQUIRED',self.plan['blockers']);before=list(self.f.store.db.iterdump())
  with self.assertRaises(PlatformError) as caught:self.finish()
  self.assertEqual(caught.exception.code,'IDENTITY_REVIEW_REQUIRED');self.assertEqual(before,list(self.f.store.db.iterdump()))
 def test_accept_permission_ceiling_still_applies(self):
  from seraph_platform.core import request_authority
  before=list(self.f.store.db.iterdump())
  with request_authority([self.f.scope],['read','write','work']),self.assertRaises(PlatformError) as caught:self.finish()
  self.assertEqual(caught.exception.code,'INSUFFICIENT_SCOPE');self.assertEqual(before,list(self.f.store.db.iterdump()))
 def test_guard_expires_at_transaction_end_and_cannot_cross_stores(self):
  from seraph_platform.identity_task_census import _IdentityExecutorGuard,verify_executor_guard
  with self.f.store.transaction():
   guard=_IdentityExecutorGuard(self.api,self.f.admin,self.f.scope,list(self.h.ids),self.snapshot['input_digest'],self.job['id'],self.lease['fencing_token'])
   reader=self.f.store.open_reader()
   try:
    with self.assertRaises(PlatformError):verify_executor_guard(guard,reader,self.f.scope)
   finally:reader.close()
  with self.f.store.transaction(),self.assertRaises(PlatformError) as caught:verify_executor_guard(guard,self.f.store,self.f.scope)
  self.assertEqual(caught.exception.code,'IDENTITY_EXECUTOR_CONTEXT')
 def test_new_task_during_native_write_rolls_back_migration_and_inventory(self):
  before=list(self.f.store.db.iterdump());original=EntityRedirects._append_in_transaction
  def injected(resolver,*args,**kwargs):
   result=original(resolver,*args,**kwargs)
   self.queue.enqueue(self.f.admin,self.f.scope,kind='synthetic.injected',dedupe_key='injected',payload={})
   return result
  with patch.object(EntityRedirects,'_append_in_transaction',injected),self.assertRaises(PlatformError) as caught:self.finish()
  self.assertEqual(caught.exception.code,'REVISION_CONFLICT');self.assertEqual(before,list(self.f.store.db.iterdump()))
 def test_stale_independent_decision_evidence_does_not_authorize_merge(self):
  self.f.store.record_source(self.f.admin,self.f.scope,system='manual.identity',external_id='decision',content='Synthetic changed decision',expected_revision=1,operation_id='task-decision-changed');self.refresh();before=list(self.f.store.db.iterdump())
  with self.assertRaises(PlatformError) as caught:self.finish()
  self.assertEqual(caught.exception.code,'IDENTITY_REVIEW_REQUIRED');self.assertEqual(before,list(self.f.store.db.iterdump()))

 def test_nested_completion_is_rejected_before_uncommitted_snapshot_can_diverge(self):
  before=list(self.f.store.db.iterdump())
  with self.f.store.transaction(),self.assertRaises(PlatformError) as caught:self.finish()
  self.assertEqual(caught.exception.code,'IDENTITY_EXECUTOR_CONTEXT');self.assertEqual(before,list(self.f.store.db.iterdump()))
 def test_unbound_component_member_cannot_escape_task_snapshot(self):
  alias=self.f.store.create_entity(self.f.admin,self.f.scope,namespace='core-merge',external_key='task-alias',type_key='host',name='Synthetic alias',operation_id='task-alias')['entity_id']
  with self.f.store.transaction():
   EntityRedirects(self.f.store)._append_in_transaction(self.f.admin,self.f.scope,source_id=alias,target_id=self.h.ids[0],state='active',expected_redirect_revision=0,expected_source_revision=1,expected_target_revision=1,reason='Synthetic prior alias',operation_id='task-alias-redirect')
  self.refresh();before=list(self.f.store.db.iterdump())
  with self.assertRaises(PlatformError) as caught:self.finish()
  self.assertEqual(caught.exception.code,'IDENTITY_EXECUTOR_CONTEXT');self.assertEqual(before,list(self.f.store.db.iterdump()))
 def test_completion_retry_cannot_change_native_merge_intent(self):
  self.finish();before=list(self.f.store.db.iterdump());changed=dict(self.merge,reason='Synthetic different intent')
  with self.assertRaises(PlatformError) as caught:self.finish(merge=changed)
  self.assertEqual(caught.exception.code,'COMPLETION_REUSED');self.assertEqual(before,list(self.f.store.db.iterdump()))

 def test_completed_task_migration_retains_native_compensation_path(self):
  done=self.finish();self.assertEqual(done['state'],'succeeded')
  restored=self.h.api._compensate_local(self.f.admin,self.f.scope,original_operation_id='native-task-merge',reason='Synthetic corrected task decision',operation_id='native-task-compensation')
  self.assertFalse(restored['full_split_complete']);current=self.f.store.get_assertion(self.f.admin,self.f.scope,self.h.claim['assertion_id'])
  self.assertEqual(current['revision'],3);self.assertEqual(current['body']['subject_id'],self.h.ids[0]);self.assertEqual(self.f.store.get_assertion(self.f.admin,self.f.scope,self.h.claim['assertion_id'],2)['body']['subject_id'],self.h.ids[1])
  self.assertEqual(self.f.store.db.execute('SELECT accepted_revision FROM acceptances WHERE assertion_id=?',(self.h.claim['assertion_id'],)).fetchone()[0],1)
  self.assertEqual(self.queue._read(self.f.scope,self.job['id'])['state'],'succeeded');self.assertFalse(self.f.store.db.execute('PRAGMA foreign_key_check').fetchall())
