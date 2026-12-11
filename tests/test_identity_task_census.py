"""Exact bounded task snapshots do not waive identity migration blockers."""
import unittest
import test_platform_core as fixtures
from seraph_platform import PlatformError
from seraph_platform.queue import JobQueue
from seraph_platform.identity_task_census import IdentityTaskCensus


class IdentityTaskCensusTests(unittest.TestCase):
 def setUp(self):
  self.f=fixtures.PlatformCase();self.f.setUp();self.addCleanup(self.f.doCleanups);self.store=self.f.store;self.queue=JobQueue(self.store);self.api=IdentityTaskCensus(self.store)
  self.entity=self.store.create_entity(self.f.admin,self.f.scope,namespace='census',external_key='one',type_key='host',name='Synthetic census host',operation_id='census-entity')['entity_id']
 def task(self,refs=None,kind='synthetic.identity-review',payload=None):
  return self.queue.enqueue(self.f.admin,self.f.scope,kind=kind,dedupe_key='census-'+str(self.store.db.execute('SELECT count(*) FROM jobs').fetchone()[0]),payload=payload or {'private':'SYNTHETIC_PRIVATE_TASK_BODY'},input_versions=refs or [])
 def inspect(self):return self.api.inspect(self.f.admin,self.f.scope,entity_ids=[self.entity])
 def verify(self,value):return self.api.verify(self.f.admin,self.f.scope,entity_ids=[self.entity],expected_digest=value['input_digest'])

 def test_empty_inventory_is_readonly_and_quiescence_is_not_authority(self):
  before=list(self.store.db.iterdump());v=self.inspect();self.assertTrue(v['complete']);self.assertTrue(v['quiescent']);self.assertEqual(v['recoverable_count'],0);self.assertFalse(v['automatic_write_authorized']);self.assertFalse(v['task_exemptions_granted']);self.assertFalse(v['absence_of_impact_proven']);self.assertEqual(before,list(self.store.db.iterdump()))
  with self.store.transaction():self.assertEqual(self.verify(v),v)

 def test_exact_direct_entity_versions_are_distinct_from_full_effect_coverage(self):
  job=self.task([dict(type='entity',id=self.entity,revision=1)]);before=list(self.store.db.iterdump());v=self.inspect();self.assertFalse(v['quiescent']);t=v['tasks'][0];self.assertEqual(t['job_id'],job['id']);self.assertEqual(t['direct_component_references'],[dict(entity_id=self.entity,expected_revision=1,current_revision=1)]);self.assertFalse(t['native_input_currentness_proven']);self.assertFalse(t['absence_of_impact_proven']);self.assertNotIn('SYNTHETIC_PRIVATE_TASK_BODY',str(v));self.assertEqual(before,list(self.store.db.iterdump()))

 def test_no_direct_reference_or_unknown_kind_does_not_make_task_unrelated(self):
  self.task();v=self.inspect();self.assertFalse(v['quiescent']);self.assertEqual(v['tasks'][0]['direct_component_references'],[]);self.assertFalse(v['tasks'][0]['absence_of_impact_proven'])

 def test_new_recoverable_job_invalidates_snapshot_in_write_transaction(self):
  v=self.inspect();self.task();before=list(self.store.db.iterdump())
  with self.store.transaction(),self.assertRaises(PlatformError) as caught:self.verify(v)
  self.assertEqual(caught.exception.code,'REVISION_CONFLICT');self.assertEqual(before,list(self.store.db.iterdump()))

 def test_heartbeat_and_new_lease_generation_invalidate_previous_census(self):
  self.task();lease=self.queue.claim(self.f.admin,self.f.scope,kinds=['synthetic.identity-review'],lease_seconds=10);v=self.inspect();self.assertEqual(v['tasks'][0]['lease_state'],'active');self.queue.heartbeat(self.f.admin,self.f.scope,lease['id'],lease['fencing_token'],lease_seconds=20)
  with self.store.transaction(),self.assertRaises(PlatformError):self.verify(v)
  v=self.inspect();self.f.clock.now+=21;new=self.queue.claim(self.f.admin,self.f.scope,kinds=['synthetic.identity-review'],lease_seconds=10);self.assertGreater(new['fencing_token'],lease['fencing_token'])
  with self.store.transaction(),self.assertRaises(PlatformError):self.verify(v)

 def test_expired_lease_remains_a_recoverable_blocker(self):
  self.task();self.queue.claim(self.f.admin,self.f.scope,kinds=['synthetic.identity-review'],lease_seconds=5);v=self.inspect();self.f.clock.now+=6;expired=self.inspect();self.assertEqual(expired['tasks'][0]['lease_state'],'expired');self.assertFalse(expired['quiescent'])
  with self.store.transaction(),self.assertRaises(PlatformError):self.verify(v)

 def test_failed_task_stays_blocking_and_cancelled_task_releases_only_itself(self):
  job=self.task();self.store.db.execute("UPDATE jobs SET state='failed' WHERE id=?",(job['id'],));self.assertFalse(self.inspect()['quiescent']);self.assertEqual(self.queue.cancel(self.f.admin,self.f.scope,job['id'])['state'],'failed');other=self.task();self.queue.cancel(self.f.admin,self.f.scope,other['id']);v=self.inspect();self.assertFalse(v['quiescent']);self.assertEqual([t['job_id'] for t in v['tasks']],[job['id']])

 def test_payload_change_is_bound_without_returning_payload_content(self):
  job=self.task();v=self.inspect();self.store.db.execute('UPDATE jobs SET payload_json=? WHERE id=?',('{"private":"SYNTHETIC_CHANGED_PRIVATE_BODY"}',job['id']))
  with self.store.transaction(),self.assertRaises(PlatformError):self.verify(v)
  self.assertNotIn('SYNTHETIC_CHANGED_PRIVATE_BODY',str(self.inspect()))

 def test_incomplete_byte_budget_never_becomes_empty_or_verifiable(self):
  job=self.task();self.store.db.execute('UPDATE jobs SET payload_json=? WHERE id=?',('x'*262145,job['id']));v=self.inspect();self.assertFalse(v['complete']);self.assertFalse(v['quiescent']);self.assertIsNone(v['recoverable_count']);self.assertIsNone(v['input_digest']);self.assertEqual(v['reason'],'TASK_BYTE_BUDGET')

 def test_invalid_reference_document_is_not_a_claim_of_no_effect(self):
  job=self.task();self.store.db.execute('UPDATE jobs SET input_versions_json=? WHERE id=?',('{"not":"references"}',job['id']));v=self.inspect();self.assertFalse(v['quiescent']);self.assertEqual(v['tasks'][0]['version_reference_format'],'unreviewed');self.assertFalse(v['tasks'][0]['absence_of_impact_proven'])

 def test_changed_entity_head_invalidates_even_an_empty_task_inventory(self):
  v=self.inspect();self.store.revise_entity(self.f.admin,self.f.scope,self.entity,name='Synthetic revised host',description='',expected_revision=1,reason='Synthetic concurrent revision',operation_id='census-revision')
  with self.store.transaction(),self.assertRaises(PlatformError):self.verify(v)

 def test_cancelling_a_queued_task_releases_only_that_task_snapshot(self):
  job=self.task();v=self.inspect();self.queue.cancel(self.f.admin,self.f.scope,job['id']);self.assertTrue(self.inspect()['quiescent'])
  with self.store.transaction(),self.assertRaises(PlatformError):self.verify(v)

 def test_row_budget_never_returns_a_complete_empty_inventory(self):
  with self.store.transaction():
   for n in range(1001):self.queue.enqueue(self.f.admin,self.f.scope,kind='synthetic.identity-review',dedupe_key='census-row-budget-'+str(n),payload={})
  v=self.inspect();self.assertFalse(v['complete']);self.assertEqual(v['reason'],'TASK_ROW_BUDGET');self.assertFalse(v['quiescent']);self.assertIsNone(v['input_digest'])

 def test_unknown_job_column_is_not_ignored_even_with_no_tasks(self):
  self.store.db.execute('ALTER TABLE jobs ADD COLUMN unreviewed_reference TEXT');v=self.inspect();self.assertFalse(v['complete']);self.assertFalse(v['quiescent']);self.assertEqual(v['reason'],'TASK_FORMAT_REVIEW_REQUIRED')

 def test_missing_jobs_table_returns_incomplete_instead_of_empty_or_sql_error(self):
  self.store.db.execute('DROP TABLE jobs');v=self.inspect();self.assertFalse(v['complete']);self.assertFalse(v['quiescent']);self.assertIsNone(v['input_digest']);self.assertEqual(v['reason'],'TASK_FORMAT_REVIEW_REQUIRED')

 def test_oversized_identifier_is_bounded_before_loading_job_bodies(self):
  job=self.task();self.store.db.execute('UPDATE jobs SET id=? WHERE id=?',('x'*1000,job['id']));queries=[];self.store.db.set_trace_callback(queries.append)
  try:v=self.inspect()
  finally:self.store.db.set_trace_callback(None)
  self.assertEqual(v['reason'],'TASK_BYTE_BUDGET');self.assertIsNone(v['input_digest']);self.assertFalse(any(q.startswith('SELECT * FROM jobs') for q in queries))

 def test_wrong_scope_nonadmin_and_nonwrite_recheck_are_rejected(self):
  with self.assertRaises(PlatformError):self.api.inspect(self.f.agent,self.f.scope,entity_ids=[self.entity])
  with self.assertRaises(PlatformError):self.api.inspect(self.f.admin,self.f.private,entity_ids=[self.entity])
  v=self.inspect()
  with self.assertRaises(PlatformError):self.verify(v)
  with self.store.transaction(read_only=True),self.assertRaises(PlatformError):self.verify(v)

 def executor(self,value,lease):
  return self.api.verify_executor(self.f.admin,self.f.scope,entity_ids=[self.entity],expected_digest=value['input_digest'],job_id=lease['id'],fencing_token=lease['fencing_token'])

 def test_executor_requires_exact_live_claim_and_does_not_authorize_migration(self):
  self.task();lease=self.queue.claim(self.f.admin,self.f.scope,kinds=['synthetic.identity-review']);value=self.inspect();before=list(self.store.db.iterdump())
  with self.store.transaction():bound=self.executor(value,lease)
  self.assertTrue(bound['exclusive_executor']);self.assertEqual(bound['other_recoverable_job_ids'],[]);self.assertFalse(bound['task_exemptions_granted']);self.assertFalse(bound['automatic_write_authorized']);self.assertTrue(bound['native_scope_gate_still_required']);self.assertEqual(before,list(self.store.db.iterdump()))

 def test_executor_never_ignores_other_unreferenced_or_failed_jobs(self):
  self.task();lease=self.queue.claim(self.f.admin,self.f.scope,kinds=['synthetic.identity-review']);other=self.task();failed=self.task();self.store.db.execute("UPDATE jobs SET state='failed' WHERE id=?",(failed['id'],));value=self.inspect()
  with self.store.transaction():bound=self.executor(value,lease)
  self.assertFalse(bound['exclusive_executor']);self.assertEqual(set(bound['other_recoverable_job_ids']),{other['id'],failed['id']})

 def test_executor_rejects_preclaim_inventory_and_stale_generation(self):
  self.task();value=self.inspect();lease=self.queue.claim(self.f.admin,self.f.scope,kinds=['synthetic.identity-review'],lease_seconds=5)
  with self.store.transaction(),self.assertRaises(PlatformError):self.executor(value,lease)
  self.f.clock.now+=6;replacement=self.queue.claim(self.f.admin,self.f.scope,kinds=['synthetic.identity-review']);current=self.inspect()
  with self.store.transaction(),self.assertRaises(PlatformError) as caught:self.executor(current,lease)
  self.assertEqual(caught.exception.code,'STALE_LEASE')
  with self.store.transaction():self.assertTrue(self.executor(current,replacement)['exclusive_executor'])

 def test_executor_rejects_expired_or_terminal_own_task(self):
  self.task();lease=self.queue.claim(self.f.admin,self.f.scope,kinds=['synthetic.identity-review'],lease_seconds=5);self.f.clock.now+=6;value=self.inspect()
  with self.store.transaction(),self.assertRaises(PlatformError):self.executor(value,lease)
  self.store.db.execute("UPDATE jobs SET state='succeeded',lease_until=NULL WHERE id=?",(lease['id'],));value=self.inspect()
  with self.store.transaction(),self.assertRaises(PlatformError):self.executor(value,lease)

 def test_executor_requires_current_owner_even_with_fresh_inventory(self):
  self.task();lease=self.queue.claim(self.f.admin,self.f.scope,kinds=['synthetic.identity-review']);self.store.db.execute('UPDATE jobs SET lease_owner=? WHERE id=?',(self.f.agent.principal_id,lease['id']));value=self.inspect()
  with self.store.transaction(),self.assertRaises(PlatformError) as caught:self.executor(value,lease)
  self.assertEqual(caught.exception.code,'STALE_LEASE')

 def test_executor_requires_write_transaction_and_heartbeat_recapture(self):
  self.task();lease=self.queue.claim(self.f.admin,self.f.scope,kinds=['synthetic.identity-review']);value=self.inspect()
  with self.assertRaises(PlatformError):self.executor(value,lease)
  self.queue.heartbeat(self.f.admin,self.f.scope,lease['id'],lease['fencing_token'],lease_seconds=100)
  with self.store.transaction(),self.assertRaises(PlatformError):self.executor(value,lease)
  value=self.inspect()
  with self.store.transaction():self.assertTrue(self.executor(value,lease)['exclusive_executor'])

 def start_executor(self):
  self.task([dict(type='entity',id=self.entity,revision=1)]);lease=self.queue.claim(self.f.admin,self.f.scope,kinds=['synthetic.identity-review']);return lease,self.inspect()

 def finish_executor(self,lease,value,effect,result=None):
  return self.api.complete_executor(self.f.admin,self.f.scope,entity_ids=[self.entity],expected_digest=value['input_digest'],job_id=lease['id'],fencing_token=lease['fencing_token'],result=result,effect=effect)

 def executor_domain_write(self):
  return self.store.revise_entity(self.f.admin,self.f.scope,self.entity,name='Synthetic executor change',description='',expected_revision=1,reason='Synthetic execution',operation_id='executor-domain')

 def test_guarded_completion_commits_domain_and_exact_retry_once(self):
  lease,value=self.start_executor();done=self.finish_executor(lease,value,self.executor_domain_write);self.assertEqual(done['state'],'succeeded');self.assertEqual(self.store.get_entity(self.f.admin,self.f.scope,self.entity)['revision'],2)
  before=list(self.store.db.iterdump());self.assertEqual(self.finish_executor(lease,value,lambda:self.fail('Do not repeat committed execution')),done);self.assertEqual(before,list(self.store.db.iterdump()))
  with self.assertRaises(PlatformError) as caught:self.finish_executor(lease,value,lambda:None,result={'different':True})
  self.assertEqual(caught.exception.code,'COMPLETION_REUSED')

 def test_guarded_completion_rejects_other_work_before_callback(self):
  lease,value=self.start_executor();self.task();value=self.inspect();before=list(self.store.db.iterdump())
  with self.assertRaises(PlatformError) as caught:self.finish_executor(lease,value,lambda:self.fail('Other work must block before effects'))
  self.assertEqual(caught.exception.code,'IDENTITY_TASKS_IN_FLIGHT');self.assertEqual(before,list(self.store.db.iterdump()))

 def test_guarded_completion_rolls_back_new_recoverable_work_and_domain(self):
  lease,value=self.start_executor();before=list(self.store.db.iterdump())
  def effect():
   result=self.executor_domain_write();self.task();return result
  with self.assertRaises(PlatformError) as caught:self.finish_executor(lease,value,effect)
  self.assertEqual(caught.exception.code,'IDENTITY_TASK_INVENTORY_CHANGED');self.assertEqual(before,list(self.store.db.iterdump()))

 def test_guarded_completion_rolls_back_self_payload_change_and_domain(self):
  lease,value=self.start_executor();before=list(self.store.db.iterdump())
  def effect():
   result=self.executor_domain_write();self.store.db.execute('UPDATE jobs SET payload_json=? WHERE id=?',('{"changed":true}',lease['id']));return result
  with self.assertRaises(PlatformError) as caught:self.finish_executor(lease,value,effect)
  self.assertEqual(caught.exception.code,'IDENTITY_TASK_INVENTORY_CHANGED');self.assertEqual(before,list(self.store.db.iterdump()))

 def test_guarded_completion_rolls_back_native_effect_failure(self):
  lease,value=self.start_executor();before=list(self.store.db.iterdump())
  def effect():self.executor_domain_write();raise RuntimeError('Synthetic native effect failure')
  with self.assertRaises(RuntimeError):self.finish_executor(lease,value,effect)
  self.assertEqual(before,list(self.store.db.iterdump()))
