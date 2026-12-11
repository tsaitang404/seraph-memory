"""Native planning settings are administrative, durable and non-evidentiary."""
import copy,json,unittest
import test_adjustment_tasks as fixtures
from seraph_platform import PlatformError,PlatformStore
from seraph_platform.core import encode
from seraph_platform.adjustment_policy import AdjustmentPolicy,DEFAULTS,SYSTEM
from seraph_platform.adjustment_tasks import AdjustmentTasks,inputs_current
from seraph_platform.skills import SkillRegistry
from seraph_platform.trust import EvidenceTrust

class AdjustmentPolicyTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.AdjustmentTaskTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f;self.policy=AdjustmentPolicy(self.f.store)
 def configure(self,expected=0,**values):return self.policy.configure(self.f.admin,self.f.scope,values={**DEFAULTS,**values},expected_revision=expected,reason='Synthetic scope planning policy',operation_id='planning-policy-'+str(expected))
 def test_defaults_and_historical_zero_are_read_only(self):
  before=list(self.f.store.db.iterdump());value=self.policy.get(self.f.agent,self.f.scope)
  self.assertEqual((value['revision'],value['source_id'],value['values']),(0,None,DEFAULTS));self.assertEqual(list(self.f.store.db.iterdump()),before)
  self.configure();self.assertEqual(self.policy.get(self.f.agent,self.f.scope,policy_revision=0),value)
 def test_admin_configuration_cas_idempotency_history_and_reopen(self):
  first=self.configure();self.assertEqual(first,self.configure());self.assertTrue(first['policy_recorded']);self.assertFalse(first['knowledge_changed']);self.assertFalse(first['model_called'])
  second=self.configure(expected=1,enabled=False);self.assertEqual(first,self.configure());self.assertEqual(second['revision'],2)
  old=self.policy.get(self.f.agent,self.f.scope,policy_revision=1);self.assertTrue(old['values']['enabled'])
  with self.assertRaises(PlatformError):self.policy.configure(self.f.admin,self.f.scope,values=DEFAULTS,expected_revision=0,reason='Stale',operation_id='stale-planning-policy')
  other=PlatformStore(self.f.store.path,clock=self.f.clock)
  try:self.assertEqual(AdjustmentPolicy(other).get(self.f.agent,self.f.scope)['revision'],2)
  finally:other.close()
 def test_nonadmin_and_cross_scope_configuration_are_denied_without_changes(self):
  f=self.f;before=list(f.store.db.iterdump())
  with self.assertRaises(PlatformError):self.policy.configure(f.agent,f.scope,values=DEFAULTS,expected_revision=0,reason='Not administrative',operation_id='agent-planning-policy')
  with self.assertRaises(PlatformError):self.policy.get(f.agent,f.private)
  self.assertEqual(list(f.store.db.iterdump()),before)
 def test_disabled_policy_retires_queued_task_and_refuses_new_task(self):
  job=self.h.enqueue();self.configure(enabled=False)
  with self.assertRaises(PlatformError) as error:self.h.enqueue()
  self.assertEqual(error.exception.code,'ADJUSTMENT_DISABLED');self.assertEqual(self.h.process(),dict(state='idle'))
  self.assertEqual(self.h.api.get(self.f.agent,self.f.scope,job['id'])['state'],'superseded');self.assertEqual(self.h.h.calls,[])
 def test_disable_during_provider_call_cannot_save_planning_result(self):
  self.h.enqueue();self.h.h.hook=lambda:self.configure(enabled=False)
  done=self.h.process();self.assertEqual(done['state'],'superseded');self.assertIsNone(done['result']);self.assertEqual(len(self.h.h.calls),1)
  self.assertEqual(self.f.store.get_entity(self.f.admin,self.f.scope,self.h.h.entity)['current_revision'],1)
 def test_selected_existing_published_skill_is_used_and_policy_source_is_bound(self):
  f=self.f;registry=SkillRegistry(f.store)
  registry.save_draft(f.admin,f.scope,'team.adjust',purpose='adjust',instructions='Synthetic team adjustment guidance',expected_revision=0,reason='Synthetic',operation_id='policy-team-draft')
  registry.publish(f.admin,f.scope,'team.adjust',expected_revision=1,release_version='1.0.0',reason='Synthetic',operation_id='policy-team-publish')
  configured=self.configure(skill_id='team.adjust');job=self.h.enqueue()
  self.assertEqual(job['payload']['skill']['skill_id'],'team.adjust');self.assertIn(dict(type='source',id=configured['source_id'],revision=1),job['input_versions'])
  done=self.h.process();self.assertEqual(done['state'],'succeeded');self.assertEqual(done['result']['skill']['skill_id'],'team.adjust')
  self.assertEqual(self.h.h.plan()['skill']['skill_id'],'team.adjust')
 def test_missing_skill_extra_fields_invalid_values_and_credentials_are_rejected(self):
  f=self.f;before=list(f.store.db.iterdump())
  for values in ({**DEFAULTS,'enabled':1},{**DEFAULTS,'confidence':1},{**DEFAULTS,'skill_id':'missing.adjust'},{**DEFAULTS,'skill_id':'memory.verify'}):
   with self.assertRaises(PlatformError):self.policy.configure(f.admin,f.scope,values=values,expected_revision=0,reason='Synthetic invalid',operation_id='invalid-planning-policy')
  with self.assertRaises(PlatformError):self.policy.configure(f.admin,f.scope,values=DEFAULTS,expected_revision=0,reason='password=synthetic-private',operation_id='secret-planning-policy')
  self.assertEqual(list(f.store.db.iterdump()),before);self.assertEqual(self.h.h.calls,[])
 def test_configuration_is_not_evidence_or_trilium_business_change(self):
  from seraph_platform.trilium_mapping import TriliumMapping
  f=self.f;mapping=TriliumMapping(f.store);before=mapping.snapshot(f.admin,f.scope,self.h.h.entity)
  configured=self.configure();after=mapping.snapshot(f.admin,f.scope,self.h.h.entity)
  self.assertEqual(before['version'],after['version']);self.assertTrue(EvidenceTrust(f.store).lineage(f.scope,configured['source_id'],1)['invalid_ancestor'])
 def test_generic_remote_source_write_cannot_create_policy_and_native_forgery_is_not_authoritative(self):
  from seraph_platform.service import ToolService
  f=self.f;service=ToolService(f.store,[]);before=list(f.store.db.iterdump())
  with self.assertRaises(PlatformError) as error:service.tools['source_record'][0](f.agent,f.scope,system=SYSTEM,external_id=f.scope,content='{}',operation_id='generic-policy')
  self.assertEqual(error.exception.code,'CACHE_MANAGED');self.assertEqual(list(f.store.db.iterdump()),before)
  configured=self.configure();job=self.h.enqueue();source=f.store.get_source(f.admin,f.scope,configured['source_id'],1);doc=json.loads(source['content']);doc['values']['enabled']=False
  # The trusted low-level library can retain a synthetic foreign record; it is
  # not a valid administrative policy command and must not acquire that meaning.
  f.store.record_source(f.agent,f.scope,system=SYSTEM,external_id=f.scope,content=encode(doc),expected_revision=1,operation_id=source['operation_id'])
  with self.assertRaises(PlatformError) as error:self.policy.get(f.agent,f.scope)
  self.assertEqual(error.exception.code,'IMPORT_INTEGRITY');self.assertEqual(self.policy.get(f.agent,f.scope,policy_revision=1)['values'],DEFAULTS)
  self.assertEqual(self.h.process(),dict(state='idle'));self.assertEqual(self.h.api.get(f.agent,f.scope,job['id'])['state'],'superseded');self.assertEqual(self.h.h.calls,[])
 def test_bool_zero_cannot_masquerade_as_default_policy_revision(self):
  job=self.h.enqueue();payload=copy.deepcopy(job['payload']);payload['policy']['revision']=False
  with self.f.store.transaction(read_only=True):self.assertFalse(inputs_current(self.f.store,self.f.scope,payload,job['input_versions']))
