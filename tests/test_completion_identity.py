"""A local completion effect must not rewrite the task that authorized it."""
import unittest
import test_platform_core as fixtures
from seraph_platform import PlatformError
from seraph_platform.queue import JobQueue


class CompletionIdentityTests(unittest.TestCase):
 def setUp(self):
  self.f=fixtures.PlatformCase();self.f.setUp();self.addCleanup(self.f.doCleanups);self.store=self.f.store;self.q=JobQueue(self.store)
  self.entity=self.store.create_entity(self.f.admin,self.f.scope,namespace='completion',external_key='entity',type_key='host',name='Synthetic completion host',operation_id='completion-host')['entity_id']
  self.job=self.q.enqueue(self.f.admin,self.f.scope,kind='synthetic.transactional',dedupe_key='completion-identity',payload={'action':'planned'},input_versions=[dict(type='entity',id=self.entity,revision=1)])
  self.lease=self.q.claim(self.f.admin,self.f.scope,kinds=['synthetic.transactional'],lease_seconds=10)
 def domain(self):return self.store.revise_entity(self.f.admin,self.f.scope,self.entity,name='Synthetic revised host',description='Synthetic local effect',expected_revision=1,reason='Synthetic completion effect',operation_id='completion-domain-write')
 def complete(self,effect):return self.q.complete(self.f.admin,self.f.scope,self.job['id'],self.lease['fencing_token'],result={'intent':'exact'},effect=effect)
 def test_changed_payload_during_effect_rolls_back_domain_and_completion(self):
  before=list(self.store.db.iterdump())
  def effect():
   result=self.domain();self.store.db.execute('UPDATE jobs SET payload_json=? WHERE id=?',('{"action":"unplanned"}',self.job['id']));return result
  with self.assertRaises(PlatformError) as caught:self.complete(effect)
  self.assertEqual(caught.exception.code,'JOB_CHANGED_DURING_COMPLETION');self.assertEqual(before,list(self.store.db.iterdump()))

 def test_all_reserved_identity_and_input_fields_are_immutable_in_effect(self):
  mutations={'kind':'synthetic.changed','dedupe_key':'changed-key','input_digest':'0'*64,'input_versions_json':'[]','max_attempts':100,'attempts':2,'run_after':2000,'result_json':'{}','completion_digest':'0'*64,'retry_digest':'0'*64,'error_code':'UNEXPECTED','created_at':1}
  for field,value in mutations.items():
   with self.subTest(field=field):
    before=list(self.store.db.iterdump())
    def effect():
     result=self.domain();self.store.db.execute('UPDATE jobs SET '+field+'=? WHERE id=?',(value,self.job['id']));return result
    with self.assertRaises(PlatformError) as caught:self.complete(effect)
    self.assertEqual(caught.exception.code,'JOB_CHANGED_DURING_COMPLETION');self.assertEqual(before,list(self.store.db.iterdump()))

 def test_normal_effect_may_advance_the_domain_version_it_was_bound_to(self):
  result=self.complete(self.domain);self.assertEqual(result['state'],'succeeded');self.assertEqual(result['input_versions'][0]['revision'],1);self.assertEqual(self.store.get_entity(self.f.admin,self.f.scope,self.entity)['revision'],2)
  before=list(self.store.db.iterdump());self.assertEqual(self.complete(lambda: self.fail('Exact completion retry must not execute again')),result);self.assertEqual(before,list(self.store.db.iterdump()))

 def test_native_heartbeat_can_extend_the_same_live_generation(self):
  def effect():
   self.q.heartbeat(self.f.admin,self.f.scope,self.job['id'],self.lease['fencing_token'],lease_seconds=20);result=self.domain();self.f.clock.now+=11;return result
  result=self.complete(effect);self.assertEqual(result['state'],'succeeded');self.assertEqual(result['fencing_token'],self.lease['fencing_token']);self.assertEqual(self.store.get_entity(self.f.admin,self.f.scope,self.entity)['revision'],2)

 def test_expired_lease_still_rolls_back_an_unmodified_task_effect(self):
  before=list(self.store.db.iterdump())
  def effect():result=self.domain();self.f.clock.now+=11;return result
  with self.assertRaises(PlatformError) as caught:self.complete(effect)
  self.assertEqual(caught.exception.code,'STALE_LEASE');self.assertEqual(before,list(self.store.db.iterdump()))

 def test_rejected_self_rewrite_can_be_retried_with_original_input(self):
  def changed():
   result=self.domain();self.store.db.execute('UPDATE jobs SET max_attempts=100 WHERE id=?',(self.job['id'],));return result
  with self.assertRaises(PlatformError):self.complete(changed)
  done=self.complete(self.domain);self.assertEqual(done['state'],'succeeded');self.assertEqual(done['attempts'],1);self.assertEqual(done['max_attempts'],3)
