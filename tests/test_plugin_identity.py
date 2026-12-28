"""Native SDK and scheduler observe identity history, never remap notes implicitly."""
import json,unittest
from seraph_platform import PlatformError
from seraph_platform.entity_redirects import EntityRedirects
from seraph_platform.plugin_sdk import NativePluginHost
import test_native_plugin_worker as fixtures

class PluginIdentityTests(unittest.TestCase):
 def setUp(self):
  f=self.f=fixtures.NativeWorkerTests();f.setUp();self.addCleanup(f.doCleanups)
  self.store=f.store;self.session=f.owner;self.scope=f.scope;self.worker=f.worker
  self.mapped=f.f.entity
  self.alias=self.store.create_entity(self.session,self.scope,namespace='plugin-identity',external_key='alias',type_key='service',name='SYNTHETIC_PRIVATE_PLUGIN_NAME',operation_id='plugin-alias')['entity_id']
  self.binding=NativePluginHost(self.store).bind(self.session,self.scope,plugin_id='trilium',configuration_revision=1,capabilities=['graph.sync'])
 def link(self):
  version=self.store.get_entity(self.session,self.scope,self.mapped)['current_revision']
  with self.store.transaction():return EntityRedirects(self.store)._append_in_transaction(self.session,self.scope,source_id=self.alias,target_id=self.mapped,state='active',expected_redirect_revision=0,expected_source_revision=1,expected_target_revision=version,reason='Synthetic private identity review',operation_id='plugin-identity-link')
 def release(self):
  with self.store.transaction():return EntityRedirects(self.store)._append_in_transaction(self.session,self.scope,source_id=self.alias,target_id=None,state='released',expected_redirect_revision=1,expected_source_revision=1,expected_target_revision=None,reason='Synthetic identity release',operation_id='plugin-identity-release')
 def test_sdk_resolves_canonical_identity_and_exposes_exact_transition_metadata(self):
  self.link();before=self.store.db.total_changes
  resolved=self.binding.core('entity.resolve',{'entity_id':self.alias});self.assertEqual(resolved['canonical_id'],self.mapped)
  self.assertFalse(resolved['identity_verification_transferred']);self.assertEqual(self.binding.core('entity.get',{'entity_id':self.alias})['entity_id'],self.alias)
  events=self.binding.events(event_types=['entity.identity_changed']);transition=events['items'][0]['identity_transition']
  self.assertEqual(transition['source_id'],self.alias);self.assertEqual(transition['target_id'],self.mapped);self.assertEqual(transition['redirect_revision'],1)
  self.assertNotIn('SYNTHETIC_PRIVATE_PLUGIN_NAME',json.dumps(events));self.assertEqual(before,self.store.db.total_changes)
  self.release();last=self.binding.events(event_types=['entity.identity_changed'],after_sequence=events['last_sequence'])['items'][0]['identity_transition']
  self.assertIsNone(last['target_id']);self.assertEqual(last['previous_target_id'],self.mapped);self.assertEqual(last['redirect_revision'],2)
 def test_sdk_does_not_expand_scope_or_binding_capabilities(self):
  other=self.store.create_scope(self.session,'Synthetic private scope')
  private=self.store.create_entity(self.session,other,namespace='private-plugin',external_key='private',type_key='service',name='Private',operation_id='private-plugin-entity')['entity_id']
  with self.assertRaises(PlatformError) as error:self.binding.core('entity.resolve',{'entity_id':private})
  self.assertEqual(error.exception.code,'NOT_FOUND')
  with self.assertRaises(PlatformError) as error:self.binding.core('entity.resolve',{'entity_id':self.alias,'scope_id':other})
  self.assertEqual(error.exception.code,'PLUGIN_SDK_COMMAND')
 def test_scheduler_prioritizes_target_only_mapping_on_merge_and_release(self):
  self.worker._priority(self.session,self.scope,'graph');self.link()
  mapping=self.store.db.execute('SELECT id FROM trilium_sync_maps WHERE entity_id=?',(self.mapped,)).fetchone()[0]
  self.assertEqual(self.worker._priority(self.session,self.scope,'graph'),[mapping])
  self.worker._save(self.session,self.scope,'graph_inflight',[]);self.worker._save(self.session,self.scope,'graph_pending',[])
  self.release();self.assertEqual(self.worker._priority(self.session,self.scope,'graph'),[mapping])
 def test_plugin_reports_review_hold_before_any_remote_observation(self):
  self.worker._priority(self.session,self.scope,'graph');self.link();calls=len(self.f.f.remote.calls)
  result=self.worker.graphs(self.session,self.scope)
  self.assertEqual(result['checked'][0]['error_code'],'TRILIUM_IDENTITY_REVIEW_REQUIRED');self.assertEqual(len(self.f.f.remote.calls),calls)
 def test_missing_history_does_not_advance_plugin_cursor(self):
  self.worker._priority(self.session,self.scope,'graph');cursor=self.worker._state(self.session,self.scope,'graph_signal_cursor',None)
  with self.store.transaction():self.store._event(self.scope,'entity',self.alias,1,'entity.identity_changed','synthetic-missing-history')
  before=self.store.db.total_changes
  for call in (lambda:self.binding.events(event_types=['entity.identity_changed']),lambda:self.worker._priority(self.session,self.scope,'graph')):
   with self.assertRaises(PlatformError) as error:call()
   self.assertEqual(error.exception.code,'ENTITY_REDIRECT_INTEGRITY')
  self.assertEqual(self.worker._state(self.session,self.scope,'graph_signal_cursor',None),cursor);self.assertEqual(before,self.store.db.total_changes)

class NoGraphCapabilityTests(unittest.TestCase):
 def test_new_identity_operations_require_existing_graph_capability(self):
  import test_plugin_sdk as sdk_fixtures
  f=sdk_fixtures.SDKTests();f.setUp();self.addCleanup(f.doCleanups)
  for call in (lambda:f.binding.core('entity.resolve',{'entity_id':'unavailable'}),lambda:f.binding.events(event_types=['entity.identity_changed'])):
   with self.assertRaises(PlatformError) as error:call()
   self.assertEqual(error.exception.code,'PLUGIN_SDK_CAPABILITY')
