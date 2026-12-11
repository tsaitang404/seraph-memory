"""Preview and private writer share one complete scope gate, without row bodies."""
import json,unittest
from seraph_platform import PlatformError,JobQueue
from seraph_platform.entity_merge_scope import scope_reference_contract
import test_entity_merge_core as fixtures

class ScopeContractTests(unittest.TestCase):
 def setUp(self):
  h=self.h=fixtures.CoreMergeTests();h.setUp();self.addCleanup(h.doCleanups)
  self.f=h.f
 def read(self):return self.h.preview()['scope_reference_contract']
 def reject(self):
  before=self.f.store.db.total_changes
  with self.assertRaises(PlatformError) as error:self.h.apply()
  self.assertEqual(error.exception.code,'MERGE_SCOPE_UNSUPPORTED');self.assertEqual(self.f.store.db.total_changes,before)
 def test_empty_supported_scope_is_readonly_but_does_not_enable_public_merge(self):
  before=self.f.store.db.total_changes;value=self.h.preview()
  self.assertTrue(value['scope_reference_contract']['supported']);self.assertTrue(value['scope_reference_contract']['complete'])
  self.assertFalse(value['execution_available']);self.assertEqual(before,self.f.store.db.total_changes)
  self.assertEqual(value,self.h.preview())
 def test_recoverable_jobs_are_reported_without_payload_and_writer_agrees(self):
  f=self.f;JobQueue(f.store).enqueue(f.admin,f.scope,kind='synthetic.scope-review',dedupe_key='opaque-job',payload={'private':'SYNTHETIC_PRIVATE_JOB_BODY'})
  value=self.h.preview();gate=value['scope_reference_contract']
  self.assertFalse(gate['supported']);self.assertEqual(gate['recoverable_task_states'],['queued'])
  self.assertIn('RECOVERABLE_TASKS_REQUIRE_REVIEW',gate['reason_codes']);self.assertIn('SCOPE_REFERENCE_REVIEW_REQUIRED',value['blockers'])
  self.assertNotIn('SYNTHETIC_PRIVATE_JOB_BODY',json.dumps(value));self.reject()
 def test_unlinked_json_data_is_reported_even_without_declared_entity_reference(self):
  f=self.f;f.store.db.execute('CREATE TABLE scope_opaque(id TEXT PRIMARY KEY,scope_id TEXT,payload_json TEXT)')
  f.store.db.execute('INSERT INTO scope_opaque VALUES (?,?,?)',('synthetic',f.scope,json.dumps({'entity':self.h.ids[0],'private':'SYNTHETIC_OPAQUE_PRIVATE_BODY'})))
  value=self.h.preview();gate=value['scope_reference_contract']
  self.assertFalse(gate['supported']);self.assertEqual(gate['unreviewed_tables'],['scope_opaque'])
  self.assertIn('SCOPED_DATA_CONTRACT_UNREVIEWED',gate['reason_codes']);self.assertNotIn('SYNTHETIC_OPAQUE_PRIVATE_BODY',json.dumps(value));self.reject()
 def test_other_scope_rows_do_not_block_or_disclose_local_preview(self):
  f=self.f;f.store.db.execute('CREATE TABLE scope_opaque(id TEXT PRIMARY KEY,scope_id TEXT,payload_json TEXT)')
  before=self.h.preview();private=f.store.create_scope(f.admin,'Synthetic private scope')
  f.store.db.execute('INSERT INTO scope_opaque VALUES (?,?,?)',('private',private,'SYNTHETIC_OTHER_SCOPE_BODY'))
  after=self.h.preview();self.assertEqual(after['scope_reference_contract'],before['scope_reference_contract'])
  self.assertTrue(after['scope_reference_contract']['supported']);self.assertNotIn(private,json.dumps(after));self.assertNotIn('SYNTHETIC_OTHER_SCOPE_BODY',json.dumps(after))
 def test_failed_tasks_remain_recoverable_but_cancelled_tasks_release_gate(self):
  f=self.f;job=JobQueue(f.store).enqueue(f.admin,f.scope,kind='synthetic.scope-review',dedupe_key='state-job',payload={})
  f.store.db.execute("UPDATE jobs SET state='failed' WHERE id=?",(job['id'],))
  self.assertEqual(self.read()['recoverable_task_states'],['failed']);self.reject()
  f.store.db.execute("UPDATE jobs SET state='cancelled' WHERE id=?",(job['id'],))
  self.assertTrue(self.read()['supported'])
 def test_gate_requires_existing_transaction_and_bounds_unknown_schema(self):
  with self.assertRaises(PlatformError):scope_reference_contract(self.f.store,self.f.scope)
  for n in range(513):self.f.store.db.execute('CREATE TABLE synthetic_scope_'+str(n)+'(id TEXT)')
  with self.f.store.transaction(read_only=True),self.assertRaises(PlatformError) as error:scope_reference_contract(self.f.store,self.f.scope)
  self.assertEqual(error.exception.code,'MERGE_PREVIEW_LIMIT')

 def test_own_running_queue_task_does_not_waive_native_migration_scope_gate(self):
  queue=JobQueue(self.f.store);job=queue.enqueue(self.f.admin,self.f.scope,kind='synthetic.identity-migration',dedupe_key='own-running-migration',payload={'source':self.h.ids[0],'target':self.h.ids[1]});lease=queue.claim(self.f.admin,self.f.scope,kinds=['synthetic.identity-migration'])
  before=list(self.f.store.db.iterdump());plan=self.h.preview();self.assertEqual(plan['scope_reference_contract']['recoverable_task_states'],['running']);self.assertFalse(plan['scope_reference_contract']['supported'])
  with self.assertRaises(PlatformError) as caught:queue.complete(self.f.admin,self.f.scope,job['id'],lease['fencing_token'],result={'intent':'same-task-migration'},effect=self.h.apply)
  self.assertEqual(caught.exception.code,'MERGE_SCOPE_UNSUPPORTED');self.assertEqual(before,list(self.f.store.db.iterdump()))

 def test_guarded_executor_completion_still_requires_native_scope_review(self):
  from seraph_platform.identity_task_census import IdentityTaskCensus
  queue=JobQueue(self.f.store);api=IdentityTaskCensus(self.f.store)
  job=queue.enqueue(self.f.admin,self.f.scope,kind='synthetic.guarded-migration',dedupe_key='guarded-migration',payload={'source':self.h.ids[0],'target':self.h.ids[1]})
  lease=queue.claim(self.f.admin,self.f.scope,kinds=['synthetic.guarded-migration'])
  snapshot=api.inspect(self.f.admin,self.f.scope,entity_ids=list(self.h.ids));before=list(self.f.store.db.iterdump())
  with self.assertRaises(PlatformError) as caught:
   api.complete_executor(self.f.admin,self.f.scope,entity_ids=list(self.h.ids),expected_digest=snapshot['input_digest'],job_id=job['id'],fencing_token=lease['fencing_token'],result={'intent':'native-merge'},effect=self.h.apply)
  self.assertEqual(caught.exception.code,'MERGE_SCOPE_UNSUPPORTED');self.assertEqual(before,list(self.f.store.db.iterdump()))
