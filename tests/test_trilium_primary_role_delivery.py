"""Real loopback identity CAS and native role continuation; no external service."""
import copy
import json
import unittest
from contextlib import closing
from unittest.mock import patch
from seraph_platform import PlatformStore,PlatformError
from seraph_platform.trilium_connections import TriliumConnections
from seraph_platform.trilium_identity_review import TriliumIdentityReview
from seraph_platform.trilium_identity_intents import TriliumIdentityIntents
from seraph_platform.trilium_identity_delivery import TriliumIdentityDelivery
from seraph_platform.trilium_mapping import TriliumMapping
from seraph_platform.trilium_sync_identity import TriliumSyncIdentity
from seraph_platform.trilium_note_role_steps import routing_state
from seraph_platform.trilium_html import compose,decode,rewrite
import test_trilium_note_selection_storage as fixtures
import test_trilium_connector as transport
import test_entity_merge_imports as imports


class PrimaryRoleDeliveryTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.StoredSelectionTests();self.addCleanup(self.h.doCleanups)
  native=imports.ImportedMergeTests.bind_sync_note
  native_import=imports.OfflineImporter.import_data
  def import_fixture(importer,*args,**kwargs):
   kwargs['data']=copy.deepcopy(kwargs['data'])
   for row in kwargs['data'].get('notes',[]):
    if row['noteId']=='zz-target-note':row['noteId']='targetNote'
   return native_import(importer,*args,**kwargs)
  def bind(imported,index,**kwargs):
   kwargs.setdefault('note_id','hostNote' if index==0 else 'targetNote')
   return native(imported,index,**kwargs)
  with patch.object(imports.ImportedMergeTests,'source_note_id','hostNote',create=True),patch.object(imports.ImportedMergeTests,'bind_sync_note',bind),patch.object(imports.OfflineImporter,'import_data',import_fixture):self.h.setUp()
  self.store=self.h.store;self.session=self.h.session;self.scope=self.h.scope;self.root=self.h.root;self.instance=self.h.instance
  self.primary=self.h.h.h.mapping
  self.secondary=next(key for key in self.h.h.maps if key!=self.primary)
  self.remote=transport.ConnectorTests();self.remote.setUp();self.addCleanup(self.remote.tearDown)
  TriliumConnections(self.store).configure(self.session,self.scope,instance_id=self.instance,endpoint=self.remote.endpoint,credential_ref='secret://synthetic-primary',enabled=True,mode='read_write',expected_revision=0,reason='Synthetic existing connection',operation_id='primary-connection')
  self.h.record(self.primary)
  self.reset_remote()
  self.writes=0;self.remote.respond=self.respond
  self.intents=TriliumIdentityIntents(self.store,resolver=lambda _:self.remote.token,read_enabled=True)
  self.delivery=TriliumIdentityDelivery(self.store,resolver=lambda _:self.remote.token,read_enabled=True,write_enabled=True)
  self.sync=TriliumMapping(self.store);self.api=TriliumSyncIdentity(self.store)
 def reset_remote(self):
  baseline=self.store.db.execute('SELECT document_json,remote_revision FROM trilium_sync_baselines WHERE mapping_id=? ORDER BY revision DESC LIMIT 1',(self.primary,)).fetchone()
  self.note=self.store.db.execute('SELECT note_id FROM trilium_sync_maps WHERE id=?',(self.primary,)).fetchone()[0]
  self.remote.reply.update(note_id=self.note,blob_id=baseline['remote_revision'],content=compose(json.loads(baseline['document_json']),manual_html='<p>Synthetic manual</p>').replace('<figure class="table">','').replace('</figure>',''))
 def respond(self,payload):
  if payload['action']=='capabilities':return 200,dict(protocol='seraph.trilium-cas/1',write_enabled=True,atomic_observe=True,concurrency='synchronous_transaction',replay='desired_state',operation_ledger=False)
  self.assertEqual(payload['note_id'],self.note,'The secondary must never be observed or overwritten')
  if payload['action']=='observe':return 200,self.remote.reply
  if payload['expected_blob_id']!=self.remote.reply['blob_id'] or payload['expected_content']!=self.remote.reply['content']:return 409,{'error':'NOTE_CHANGED'}
  self.writes+=1;self.remote.reply.update(content=payload['content'],blob_id='primary-blob-'+str(self.writes))
  return 200,dict(note_id=self.note,blob_id=self.remote.reply['blob_id'],state='updated')
 def preview(self,mapping=None):
  mapping=mapping or self.primary;rev=self.store.db.execute('SELECT revision FROM trilium_sync_maps WHERE id=?',(mapping,)).fetchone()[0]
  return TriliumIdentityReview(self.store).preview(self.session,self.scope,mapping_id=mapping,expected_revision=rev)
 def stage(self):
  plan=self.preview();self.assertTrue(plan['execution_available'],plan['blockers'])
  return self.intents.stage(self.session,self.scope,mapping_id=self.primary,expected_revision=plan['mapping']['revision'],plan_digest=plan['plan_digest'],configuration_revision=1,decision_source_id=self.h.h.h.f.proof['source_id'],decision_source_revision=1,reason='Synthetic primary review',operation_id='primary-stage')
 def send(self,staged=None):
  staged=staged or self.stage()
  return self.delivery.send(self.session,self.scope,review_id=staged['review_id'],expected_content_digest=staged['content_digest'],operation_id='primary-send')
 def routing(self,store=None):
  store=store or self.store
  with store.transaction(read_only=True):return routing_state(store,self.session,self.scope,self.root,self.instance)
 def secondary_rows(self):
  return (list(map(tuple,self.store.db.execute('SELECT * FROM trilium_sync_maps WHERE id=?',(self.secondary,)))),list(map(tuple,self.store.db.execute('SELECT * FROM trilium_sync_baselines WHERE mapping_id=?',(self.secondary,)))))
 def test_only_selected_primary_can_review_and_native_confirmation_preserves_secondary(self):
  before=self.secondary_rows();raw=self.remote.reply['content'];plan=self.preview();other=self.preview(self.secondary)
  self.assertEqual(plan['note_role']['mapping_role'],'primary');self.assertFalse(other['execution_available']);self.assertIn('NOTE_PRESERVED_PAUSED',other['blockers'])
  result=self.send();self.assertEqual(result['state'],'confirmed');self.assertEqual(self.writes,1)
  self.assertEqual(result['mapping_revision'],2);self.assertEqual(before,self.secondary_rows());self.assertEqual(decode(raw).manual_html,decode(self.remote.reply['content']).manual_html)
  self.assertTrue(self.api.get(self.session,self.scope,mapping_id=self.primary)['resume_eligible'])
  self.assertFalse(self.api.get(self.session,self.scope,mapping_id=self.secondary)['resume_eligible'])
  self.assertEqual(self.routing()['steps'],1);self.assertTrue(self.sync.snapshot(self.session,self.scope,self.root)['sync_identity_admission']['resume_eligible'])
  with closing(PlatformStore(self.store.path,clock=self.store.clock)) as reopened:
   self.assertEqual(self.routing(reopened)['steps'],1);self.assertTrue(TriliumSyncIdentity(reopened).get(self.session,self.scope,mapping_id=self.primary)['resume_eligible'])
  self.assertFalse(self.store.db.execute('PRAGMA foreign_key_check').fetchall())
 def test_fresh_ack_advances_basis_and_replay_does_not_add_another_step(self):
  self.send();before=self.secondary_rows();remote=self.remote.reply
  plan=self.sync.prepare_html(self.session,self.scope,mapping_id=self.primary,expected_revision=2,raw_content=remote['content'],remote_revision=remote['blob_id'],operation_id='primary-observe')
  args=dict(plan_id=plan['plan_id'],expected_revision=2,operation_id='primary-ack')
  result=self.sync.acknowledge(self.session,self.scope,**args);self.assertEqual(result['revision'],3);self.assertEqual(self.sync.acknowledge(self.session,self.scope,**args),result)
  self.assertEqual(self.routing()['steps'],2);self.assertEqual(before,self.secondary_rows());self.assertTrue(self.api.get(self.session,self.scope,mapping_id=self.primary)['resume_eligible'])
 def test_unproven_primary_baseline_does_not_inherit_routing_approval(self):
  self.send()
  with self.store.transaction():self.sync._append(self.session,self.scope,self.primary,3,decode(self.remote.reply['content']).document,'synthetic-unproven-blob','<p>Synthetic manual</p>','unproven-native-operation')
  status=self.api.get(self.session,self.scope,mapping_id=self.primary);self.assertFalse(status['resume_eligible'])
  self.assertFalse(status['note_selection']['selection_current'])
  with self.assertRaises(PlatformError):self.routing()
 def test_secondary_baseline_change_stops_the_primary_without_modifying_history(self):
  self.send();row=dict(self.store.db.execute('SELECT * FROM trilium_sync_baselines WHERE mapping_id=?',(self.secondary,)).fetchone())
  with self.store.transaction():self.sync._append(self.session,self.scope,self.secondary,2,json.loads(row['document_json']),'changed-secondary-blob','<p>Synthetic manual</p>','secondary-change')
  self.assertFalse(self.api.get(self.session,self.scope,mapping_id=self.primary)['resume_eligible']);self.assertEqual(self.h.state()['revision'],1)
 def test_late_role_receipt_failure_rolls_back_local_confirmation_and_recovers_without_resend(self):
  staged=self.stage()
  with patch('seraph_platform.trilium_note_role_steps.finish_step',side_effect=RuntimeError('Synthetic continuation failure')),self.assertRaises(RuntimeError):self.send(staged)
  self.assertEqual(self.writes,1);self.assertEqual(self.store.db.execute('SELECT revision FROM trilium_sync_maps WHERE id=?',(self.primary,)).fetchone()[0],1)
  result=self.delivery.confirm(self.session,self.scope,review_id=staged['review_id'],expected_content_digest=staged['content_digest'],operation_id='recover-primary')
  self.assertEqual(result['state'],'confirmed');self.assertEqual(self.writes,1);self.assertTrue(self.api.get(self.session,self.scope,mapping_id=self.primary)['resume_eligible'])
 def test_cancellation_does_not_fall_back_to_old_primary_or_delete_either_note(self):
  self.send();before=self.secondary_rows();self.h.cancel()
  self.assertFalse(self.api.get(self.session,self.scope,mapping_id=self.primary)['resume_eligible']);self.assertEqual(before,self.secondary_rows());self.assertEqual(self.h.state()['revision'],2)
 def test_normal_push_and_human_assertion_pull_continue_only_the_primary(self):
  from seraph_platform.trilium_intents import TriliumWriteIntents
  from seraph_platform.trilium_delivery import TriliumPushDelivery
  from seraph_platform.trilium_tools import TriliumTools
  self.send();before=self.secondary_rows()
  source=self.store.record_source(self.session,self.scope,system='manual',external_id='primary-knowledge',content='Synthetic new primary knowledge',operation_id='new-source')
  claim=self.store.create_assertion(self.session,self.scope,body={'text':'Synthetic new primary knowledge','subject_id':self.root,'predicate':'state','object_value':{'type':'string','value':'up'}},source_id=source['source_id'],source_revision=1,operation_id='new-claim')
  self.store.accept(self.session,self.scope,claim['assertion_id'],assertion_revision=1,expected_assertion_revision=1,expected_acceptance_revision=0,reason='Synthetic manual L3 acceptance',operation_id='accept-new-claim')
  remote=self.remote.reply
  plan=self.sync.prepare_html(self.session,self.scope,mapping_id=self.primary,expected_revision=2,raw_content=remote['content'],remote_revision=remote['blob_id'],operation_id='normal-primary-push')
  intent=TriliumWriteIntents(self.store).stage(self.session,self.scope,plan_id=plan['plan_id'],configuration_revision=1,reason='Synthetic existing primary push',operation_id='normal-primary-intent')
  delivered=TriliumPushDelivery(self.store,resolver=lambda _:self.remote.token,enabled=True).send(self.session,self.scope,intent_id=intent['intent_id'],operation_id='normal-primary-send')
  self.assertEqual(delivered['state'],'confirmed');self.assertEqual(self.writes,2);self.assertEqual(self.routing()['steps'],2)
  changed=copy.deepcopy(decode(remote['content']).document);changed['assertions'][claim['assertion_id']]['body']['text']='Synthetic human primary correction'
  remote.update(content=rewrite(remote['content'],changed),blob_id='human-primary-blob')
  pull=self.sync.prepare_html(self.session,self.scope,mapping_id=self.primary,expected_revision=3,raw_content=remote['content'],remote_revision=remote['blob_id'],operation_id='normal-primary-pull-plan')
  applied=TriliumTools(self.store,resolver=lambda _:self.remote.token,read_enabled=True).apply_pull(self.session,self.scope,plan_id=pull['plan_id'],configuration_revision=1,expected_revision=3,reason='Synthetic observed human edit',operation_id='normal-primary-pull')
  self.assertTrue(applied['applied']);self.assertEqual(applied['note_role_continuation'],'continued');self.assertEqual(self.routing()['steps'],3)
  self.assertEqual(self.store.get_assertion(self.session,self.scope,claim['assertion_id'])['body']['text'],'Synthetic human primary correction')
  self.assertEqual(before,self.secondary_rows());self.assertTrue(self.api.get(self.session,self.scope,mapping_id=self.primary)['resume_eligible'])
  self.assertFalse(self.api.get(self.session,self.scope,mapping_id=self.secondary)['resume_eligible'])
 def test_human_entity_correction_is_kept_but_cannot_verify_its_own_new_identity(self):
  from seraph_platform.trilium_tools import TriliumTools
  self.send();remote=self.remote.reply;changed=copy.deepcopy(decode(remote['content']).document);changed['entity']['description']='Synthetic human entity description'
  remote.update(content=rewrite(remote['content'],changed),blob_id='human-entity-blob')
  plan=self.sync.prepare_html(self.session,self.scope,mapping_id=self.primary,expected_revision=2,raw_content=remote['content'],remote_revision=remote['blob_id'],operation_id='entity-pull-plan')
  result=TriliumTools(self.store,resolver=lambda _:self.remote.token,read_enabled=True).apply_pull(self.session,self.scope,plan_id=plan['plan_id'],configuration_revision=1,expected_revision=2,reason='Synthetic observed entity edit',operation_id='entity-pull')
  self.assertTrue(result['applied']);self.assertEqual(result['note_role_continuation'],'identity_review_required')
  self.assertEqual(self.store.get_entity(self.session,self.scope,self.root)['description'],'Synthetic human entity description')
  self.assertFalse(self.api.get(self.session,self.scope,mapping_id=self.primary)['resume_eligible']);self.assertEqual(self.h.state()['revision'],1)
  with self.assertRaises(PlatformError) as error:self.routing()
  self.assertEqual(error.exception.code,'NOTE_SELECTION_IDENTITY_REVIEW_REQUIRED')
 def test_missing_parent_receipt_never_resumes_routing(self):
  self.send();row=self.store.db.execute('SELECT principal_id,operation_id FROM trilium_sync_baselines WHERE mapping_id=? AND revision=2',(self.primary,)).fetchone()
  # Deliberately corrupt only this disposable fixture, restoring the immutable
  # guard before any application read. Production commands cannot do this.
  with self.store.transaction():
   guard=self.store.db.execute("SELECT sql FROM sqlite_master WHERE name='immutable_operations_delete'").fetchone()[0]
   self.store.db.execute('DROP TRIGGER immutable_operations_delete')
   self.store.db.execute('DELETE FROM operations WHERE principal_id=? AND operation_id=?',tuple(row))
   self.store.db.execute(guard)
  self.assertFalse(self.api.get(self.session,self.scope,mapping_id=self.primary)['resume_eligible'])
  with self.assertRaises(PlatformError) as error:self.routing()
  self.assertEqual(error.exception.code,'MAPPING_INTEGRITY')
 def test_modified_step_receipt_cannot_be_used_as_native_proof(self):
  self.send()
  row=self.store.db.execute("SELECT operation_id,result_json FROM operations WHERE operation_id LIKE 'trilium-note-role-step:%'").fetchone();value=json.loads(row['result_json']);value['after_basis']['connection_revision']=999
  with self.store.transaction():
   guard=self.store.db.execute("SELECT sql FROM sqlite_master WHERE name='immutable_operations_update'").fetchone()[0]
   self.store.db.execute('DROP TRIGGER immutable_operations_update')
   self.store.db.execute('UPDATE operations SET result_json=? WHERE operation_id=?',(json.dumps(value),row['operation_id']))
   self.store.db.execute(guard)
  self.assertFalse(self.api.get(self.session,self.scope,mapping_id=self.primary)['resume_eligible'])
  with self.assertRaises(PlatformError) as error:self.routing()
  self.assertEqual(error.exception.code,'MAPPING_INTEGRITY')
 def test_receipt_and_sequence_budgets_fail_without_partial_routing(self):
  self.send()
  for budget in ({'MAX_STEPS':0},{'MAX_BYTES':1}):
   with self.subTest(budget=budget),patch.multiple('seraph_platform.trilium_note_role_steps',**budget):
    with self.assertRaises(PlatformError) as error:self.routing()
    self.assertEqual(error.exception.code,'TRILIUM_IDENTITY_REVIEW_LIMIT')
    self.assertFalse(self.api.get(self.session,self.scope,mapping_id=self.primary)['resume_eligible'])
 def test_connection_change_after_stage_stops_before_any_remote_write(self):
  staged=self.stage();calls=len(self.remote.calls)
  TriliumConnections(self.store).configure(self.session,self.scope,instance_id=self.instance,endpoint=self.remote.endpoint,credential_ref='secret://synthetic-primary',enabled=True,mode='read_write',expected_revision=1,reason='Synthetic connection review',operation_id='connection-changed')
  with self.assertRaises(PlatformError):self.send(staged)
  self.assertEqual(self.writes,0);self.assertEqual(len(self.remote.calls),calls)
 def test_step_creation_and_parent_ack_commit_or_rollback_together(self):
  self.send();remote=self.remote.reply
  plan=self.sync.prepare_html(self.session,self.scope,mapping_id=self.primary,expected_revision=2,raw_content=remote['content'],remote_revision=remote['blob_id'],operation_id='atomic-ack-plan')
  native=self.store._command
  def broken(session,scope,permission,operation,kind,payload,action):
   def abort():action();raise RuntimeError('Synthetic outer command rollback')
   return native(session,scope,permission,operation,kind,payload,abort if kind=='trilium.acknowledge' else action)
  with patch.object(self.store,'_command',broken),self.assertRaises(RuntimeError):self.sync.acknowledge(self.session,self.scope,plan_id=plan['plan_id'],expected_revision=2,operation_id='atomic-ack')
  self.assertEqual(self.routing()['steps'],1);self.assertTrue(self.api.get(self.session,self.scope,mapping_id=self.primary)['resume_eligible'])
  self.assertIsNone(self.store.db.execute("SELECT 1 FROM operations WHERE operation_id='atomic-ack'").fetchone())
 def test_existing_native_worker_observes_only_primary_and_continues_its_basis(self):
  from seraph_platform.plugin_worker import NativePluginWorker
  from seraph_platform.plugins import PluginRegistry
  self.send();before=self.secondary_rows();self.remote.reply['blob_id']='fresh-plugin-observation'
  PluginRegistry(self.store).configure(self.session,self.scope,plugin_id='trilium',enabled=True,grants=['notes.read','notes.write','graph.sync'],config=dict(instance_id=self.instance,endpoint=self.remote.endpoint,credential_ref='secret://synthetic-primary'),expected_revision=0,reason='Synthetic existing destination plugin',operation_id='enable-plugin')
  result=NativePluginWorker(self.store,resolver=lambda _:self.remote.token).graphs(self.session,self.scope)
  checked={row['mapping_id']:row for row in result['checked']}
  self.assertEqual(checked[self.primary]['state'],'unchanged');self.assertEqual(checked[self.secondary]['error_code'],'TRILIUM_IDENTITY_REVIEW_REQUIRED')
  self.assertEqual(self.routing()['steps'],2);self.assertEqual(before,self.secondary_rows());self.assertEqual(self.writes,1)
 def test_preserved_secondary_observation_stops_before_credentials_or_network(self):
  from seraph_platform.trilium_tools import TriliumTools
  self.send();before=len(self.remote.calls)
  with self.assertRaises(PlatformError) as error:TriliumTools(self.store,resolver=lambda _:self.fail('No secondary credential access'),read_enabled=True).observe(self.session,self.scope,instance_id=self.instance,configuration_revision=1,mapping_id=self.secondary,expected_revision=1,operation_id='secondary-observe')
  self.assertEqual(error.exception.code,'TRILIUM_IDENTITY_REVIEW_REQUIRED');self.assertEqual(len(self.remote.calls),before)
 def test_already_canonical_note_can_be_primary_without_touching_the_alias_note(self):
  self.h.record(self.secondary,version=1,operation='choose-canonical-primary')
  self.primary,self.secondary=self.secondary,self.primary;self.reset_remote();before=self.secondary_rows()
  result=self.send();self.assertEqual(result['state'],'confirmed');self.assertEqual(self.writes,0)
  self.assertTrue(self.api.get(self.session,self.scope,mapping_id=self.primary)['resume_eligible']);self.assertFalse(self.api.get(self.session,self.scope,mapping_id=self.secondary)['resume_eligible'])
  self.assertEqual(before,self.secondary_rows());self.assertEqual(self.routing()['steps'],1)
 def test_reverification_of_choice_evidence_after_native_progress_requires_a_new_choice(self):
  from seraph_platform.trust import EvidenceTrust
  self.send();proof=self.h.h.h.f.proof['source_id']
  EvidenceTrust(self.store).source_attest(self.session,self.scope,proof,source_revision=1,expected_attestation_revision=1,status='verified',origin_family='manual-review',origin_ref='synthetic://new-choice-review',reason='Synthetic renewed independent evidence',operation_id='renew-choice-proof')
  status=self.api.get(self.session,self.scope,mapping_id=self.primary);self.assertFalse(status['resume_eligible']);self.assertFalse(status['note_role']['selection_current'])
  self.assertEqual(self.writes,1);self.assertEqual(self.h.state()['revision'],1)
 def test_unrelated_merge_and_compensation_preserve_native_role_steps(self):
  import test_note_selection_retention as retention
  from seraph_platform.entity_merge_core import CoreEntityMerge
  self.send();case=retention.ChoiceRetentionTests();case.h=self.h;case.store=self.store;case.session=self.session;case.scope=self.scope;case.engine=CoreEntityMerge(self.store)
  plan=case.prepare();before=self.routing();receipts=list(map(tuple,self.store.db.execute("SELECT * FROM operations WHERE operation_id LIKE 'trilium-note-role-step:%'")))
  case.apply(plan);self.assertTrue(self.api.get(self.session,self.scope,mapping_id=self.primary)['resume_eligible'])
  case.undo();self.assertEqual(before['basis'],self.routing()['basis']);self.assertEqual(self.routing()['steps'],1)
  self.assertEqual(receipts,list(map(tuple,self.store.db.execute("SELECT * FROM operations WHERE operation_id LIKE 'trilium-note-role-step:%'"))))
