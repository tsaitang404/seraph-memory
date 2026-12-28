"""Audited graph-plugin state survives merge, including later cursor progress."""
import unittest
from seraph_platform import PlatformError
from seraph_platform.plugins import PluginRegistry
from seraph_platform.plugin_worker import NativePluginWorker
from seraph_platform.plugin_identity_retention import plugin_reference_contract
import test_entity_merge_adoption_history as fixtures

class PluginStateMergeTests(unittest.TestCase):
 def setUp(self):
  f=self.f=fixtures.AdoptionHistoryMergeTests();f.setUp();self.addCleanup(f.doCleanups)
  self.store=f.store;self.session=f.session;self.scope=f.scope
  done=f.h.send(f.staged['adoption_id']);self.mapping=done['mapping_id']
  self.registry=PluginRegistry(self.store);self.config={'instance_id':'fixture','endpoint':f.h.remote.endpoint,'credential_ref':'secret://fixture'}
  self.registry.configure(self.session,self.scope,plugin_id='trilium',enabled=True,grants=['notes.read','notes.write','graph.sync'],config=self.config,expected_revision=0,reason='Synthetic existing plugin',operation_id='merge-plugin-config')
  self.worker=NativePluginWorker(self.store,resolver=lambda _:f.h.remote.token)
  self.worker._priority(self.session,self.scope,'graph');self.worker._save(self.session,self.scope,'graph_cursor',self.mapping)
 def semantic_snapshot(self):return {key:value for key,value in self.f.snapshot().items() if key!='plugin_runtime_state'}
 def test_audited_plugin_config_and_runtime_stay_exact_during_merge(self):
  plan=self.f.preview();self.assertTrue(plan['import_reference_guard']['plugin_reference_contract']['supported'])
  before=self.f.snapshot();calls=len(self.f.h.remote.calls);self.f.apply(plan)
  self.assertEqual(before,self.f.snapshot());self.assertEqual(len(self.f.h.remote.calls),calls)
 def test_worker_progress_does_not_block_compensation_or_get_rewound(self):
  self.f.apply(self.f.preview());before=self.semantic_snapshot();calls=len(self.f.h.remote.calls)
  result=self.worker.graphs(self.session,self.scope)
  self.assertEqual(result['checked'][0]['error_code'],'TRILIUM_IDENTITY_REVIEW_REQUIRED');self.assertEqual(len(self.f.h.remote.calls),calls)
  progressed=self.f.snapshot()['plugin_runtime_state'];self.f.undo()
  self.assertEqual(before,self.semantic_snapshot());self.assertEqual(progressed,self.f.snapshot()['plugin_runtime_state'])
  self.assertEqual(len(self.f.h.remote.calls),calls)
 def test_unknown_runtime_key_blocks_merge_without_interpreting_embedded_entity_id(self):
  self.worker._save(self.session,self.scope,'unknown_entity_reference',{'entity_id':self.f.source})
  plan=self.f.preview();self.assertFalse(plan['import_reference_guard']['plugin_reference_contract']['supported']);self.assertIn('PLUGIN_REFERENCE_REVIEW_REQUIRED',plan['blockers']);before=self.f.snapshot()
  with self.assertRaises(PlatformError) as error:self.f.apply(plan)
  self.assertEqual(error.exception.code,'MERGE_SCOPE_UNSUPPORTED');self.assertEqual(before,self.f.snapshot())
 def test_entity_id_in_mapping_queue_is_not_a_valid_typed_reference(self):
  self.worker._save(self.session,self.scope,'graph_pending',[self.f.source]);plan=self.f.preview();before=self.f.snapshot()
  with self.assertRaises(PlatformError) as error:self.f.apply(plan)
  self.assertEqual(error.exception.code,'MERGE_SCOPE_UNSUPPORTED');self.assertEqual(before,self.f.snapshot())
 def test_other_disabled_plugin_still_needs_its_own_reference_contract(self):
  self.registry.configure(self.session,self.scope,plugin_id='hermes',enabled=False,grants=['files.read'],config={'profile_id':'synthetic','home':'/synthetic/not-accessed'},expected_revision=0,reason='Synthetic retained disabled plugin',operation_id='other-plugin')
  with self.store.transaction():self.assertFalse(plugin_reference_contract(self.store,self.scope)['supported'])
  plan=self.f.preview()
  with self.assertRaises(PlatformError) as error:self.f.apply(plan)
  self.assertEqual(error.exception.code,'MERGE_SCOPE_UNSUPPORTED')
 def test_later_plugin_disable_prevents_compensation_overwrite(self):
  self.f.apply(self.f.preview())
  self.registry.configure(self.session,self.scope,plugin_id='trilium',enabled=False,grants=['notes.read','notes.write','graph.sync'],config=self.config,expected_revision=1,reason='Synthetic later disable',operation_id='disable-after-merge')
  before=self.f.snapshot()
  with self.assertRaises(PlatformError) as error:self.f.undo()
  self.assertEqual(error.exception.code,'REVISION_CONFLICT');self.assertEqual(before,self.f.snapshot())
  self.assertFalse(self.registry.get(self.session,self.scope,plugin_id='trilium')['enabled'])

 def test_generic_sdk_state_is_not_mistaken_for_audited_native_queue_state(self):
  from seraph_platform.plugin_sdk import NativePluginHost
  binding=NativePluginHost(self.store).bind(self.session,self.scope,plugin_id='trilium',configuration_revision=1,capabilities=['graph.sync'])
  binding.state_put('cursor/entity',{'entity_id':self.f.source},expected_revision=0,reason='Synthetic generic state',operation_id='generic-sdk-state')
  plan=self.f.preview();contract=plan['import_reference_guard']['plugin_reference_contract']
  self.assertFalse(contract['supported']);self.assertIn('PLUGIN_SDK_STATE_REVIEW_REQUIRED',contract['reason_codes'])
  with self.assertRaises(PlatformError) as error:self.f.apply(plan)
  self.assertEqual(error.exception.code,'MERGE_SCOPE_UNSUPPORTED')
