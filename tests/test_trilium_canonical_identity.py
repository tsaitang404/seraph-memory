"""Synthetic notes and local fake CAS only; no online Trilium access."""
import unittest
from seraph_platform import PlatformError
import test_trilium_mapping as mappings
import test_trilium_delivery as deliveries


def redirect(store,session,scope,entity):
 target=store.create_entity(session,scope,namespace='sync-canonical',external_key='target',type_key='service',name='Canonical',operation_id='sync-canonical-target')['entity_id']
 with store.transaction():
  store.db.execute('INSERT INTO entity_redirect_revisions VALUES (?,?,1,?,?,?,?,?)',(entity,scope,target,'active','Synthetic','sync-redirect',0))
  store.db.execute('INSERT INTO entity_redirect_heads VALUES (?,?,1)',(entity,scope))
 return target

class TriliumCanonicalMappingTests(unittest.TestCase):
 def setUp(self):
  f=self.f=mappings.TriliumMappingTests();f.setUp();self.addCleanup(f.doCleanups)
 def rejected(self,code,call):
  before=self.f.store.db.total_changes
  with self.assertRaises(PlatformError) as error:call()
  self.assertEqual(error.exception.code,code);self.assertEqual(before,self.f.store.db.total_changes)
 def test_read_snapshot_preserves_original_note_document_and_exposes_hold(self):
  f=self.f;redirect(f.store,f.session,f.scope,f.entity);before=f.store.db.total_changes
  snapshot=f.sync.snapshot(f.session,f.scope,f.entity);self.assertEqual(snapshot['document']['entity_id'],f.entity);self.assertTrue(snapshot['sync_write_blocked']);self.assertEqual(snapshot['version']['entity_identity_path'][0]['revision'],1)
  self.assertEqual(f.sync.get(f.session,f.scope,mapping_id=f.mapping)['entity_id'],f.entity);self.assertEqual(before,f.store.db.total_changes)
 def test_new_plan_and_old_plan_acknowledgement_are_fenced(self):
  f=self.f;prepared=f.prepare();redirect(f.store,f.session,f.scope,f.entity)
  self.rejected('TRILIUM_IDENTITY_REVIEW_REQUIRED',lambda:f.prepare(operation_id='after-redirect'))
  self.rejected('TRILIUM_IDENTITY_REVIEW_REQUIRED',lambda:f.sync.acknowledge(f.session,f.scope,plan_id=prepared['plan_id'],expected_revision=1,operation_id='ack-after-redirect'))
  self.rejected('TRILIUM_IDENTITY_REVIEW_REQUIRED',lambda:f.sync.apply_pull(f.session,f.scope,plan_id=prepared['plan_id'],expected_revision=1,expected_remote_revision='blob-v1',reason='Synthetic',operation_id='pull-after-redirect'))
 def test_incoming_alias_with_existing_note_blocks_target_binding_writes(self):
  f=self.f;target=redirect(f.store,f.session,f.scope,f.entity)
  self.rejected('TRILIUM_IDENTITY_REVIEW_REQUIRED',lambda:f.sync.bind(f.session,f.scope,instance_id='fixture',entity_id=target,note_id='other-note',note_document=f.document,manual_html='',remote_revision='synthetic',operation_id='bind-canonical'))
 def test_release_does_not_revive_a_pre_redirect_plan(self):
  f=self.f;prepared=f.prepare();redirect(f.store,f.session,f.scope,f.entity)
  with f.store.transaction():
   f.store.db.execute('INSERT INTO entity_redirect_revisions VALUES (?,?,2,NULL,?,?,?,?)',(f.entity,f.scope,'released','Synthetic','sync-release',0))
   f.store.db.execute('UPDATE entity_redirect_heads SET revision=2 WHERE source_id=?',(f.entity,))
  self.rejected('TRILIUM_PLAN_STALE',lambda:f.sync.acknowledge(f.session,f.scope,plan_id=prepared['plan_id'],expected_revision=1,operation_id='ack-released'))
  self.assertEqual(f.prepare(),prepared) # Original completed command receipt.

class TriliumCanonicalDeliveryTests(unittest.TestCase):
 def setUp(self):
  h=self.h=deliveries.DeliveryTests();h.setUp();self.addCleanup(h.doCleanups)
 def test_staged_send_is_rejected_before_any_remote_call_or_attempt(self):
  h=self.h;f=h.base.f;redirect(h.store,h.session,h.scope,f.entity);calls=len(h.remote.calls)
  attempts=h.store.db.execute('SELECT COUNT(*) FROM trilium_push_attempts').fetchone()[0]
  with self.assertRaises(PlatformError) as error:h.send()
  self.assertEqual(error.exception.code,'TRILIUM_IDENTITY_REVIEW_REQUIRED');self.assertEqual(len(h.remote.calls),calls);self.assertEqual(h.store.db.execute('SELECT COUNT(*) FROM trilium_push_attempts').fetchone()[0],attempts)
 def test_redirect_during_capability_probe_prevents_remote_compare_replace(self):
  h=self.h;native=h.remote.respond;done=False
  def respond(payload):
   nonlocal done
   if payload['action']=='capabilities' and not done:done=True;redirect(h.store,h.session,h.scope,h.base.f.entity)
   return native(payload)
  h.remote.respond=respond
  with self.assertRaises(PlatformError) as error:h.send()
  self.assertEqual(error.exception.code,'TRILIUM_IDENTITY_REVIEW_REQUIRED');self.assertTrue(done)
  self.assertFalse(any(call[3]['action']=='compare_replace' for call in h.remote.calls))
  self.assertEqual(h.store.db.execute('SELECT COUNT(*) FROM trilium_push_attempts').fetchone()[0],1)

 def test_completed_delivery_replays_after_identity_change_without_network(self):
  h=self.h;saved=h.send();redirect(h.store,h.session,h.scope,h.base.f.entity);calls=len(h.remote.calls);before=h.store.db.total_changes
  self.assertEqual(h.send(),saved);self.assertEqual(len(h.remote.calls),calls);self.assertEqual(before,h.store.db.total_changes)

 def test_incoming_unmapped_alias_blocks_canonical_target_before_remote_send(self):
  from seraph_platform.entity_redirects import EntityRedirects
  h=self.h;f=h.base.f
  alias=h.store.create_entity(h.session,h.scope,namespace='unmapped-sync-alias',external_key='alias',type_key='service',name='Synthetic alias',operation_id='unmapped-sync-alias')['entity_id']
  with h.store.transaction():
   EntityRedirects(h.store)._append_in_transaction(h.session,h.scope,source_id=alias,target_id=f.entity,state='active',expected_redirect_revision=0,expected_source_revision=1,expected_target_revision=h.store.get_entity(h.session,h.scope,f.entity)['current_revision'],reason='Synthetic merged component',operation_id='incoming-sync-identity')
  calls=len(h.remote.calls);attempts=h.store.db.execute('SELECT COUNT(*) FROM trilium_push_attempts').fetchone()[0]
  with self.assertRaises(PlatformError) as error:h.send()
  self.assertEqual(error.exception.code,'TRILIUM_IDENTITY_REVIEW_REQUIRED');self.assertEqual(len(h.remote.calls),calls)
  self.assertEqual(h.store.db.execute('SELECT COUNT(*) FROM trilium_push_attempts').fetchone()[0],attempts)

class TriliumCanonicalAdoptionTests(unittest.TestCase):
 def setUp(self):
  import test_trilium_adoption as adoptions
  h=self.h=adoptions.AdoptionTests();h.setUp();self.addCleanup(h.doCleanups)
 def test_redirected_entity_cannot_stage_note_adoption_or_observe_remote(self):
  h=self.h;redirect(h.store,h.session,h.scope,h.entity);calls=len(h.remote.calls);before=h.store.db.total_changes
  with self.assertRaises(PlatformError) as error:h.stage()
  self.assertEqual(error.exception.code,'TRILIUM_IDENTITY_REVIEW_REQUIRED');self.assertEqual(len(h.remote.calls),calls);self.assertEqual(before,h.store.db.total_changes)
 def test_preexisting_adoption_cannot_send_after_redirect(self):
  h=self.h;staged=h.stage();redirect(h.store,h.session,h.scope,h.entity);calls=len(h.remote.calls)
  with self.assertRaises(PlatformError) as error:h.send(staged['adoption_id'])
  self.assertEqual(error.exception.code,'TRILIUM_IDENTITY_REVIEW_REQUIRED');self.assertEqual(len(h.remote.calls),calls);self.assertEqual(h.changed,0)

 def test_completed_adoption_replays_after_identity_change_without_network(self):
  h=self.h;staged=h.stage();saved=h.send(staged['adoption_id']);redirect(h.store,h.session,h.scope,h.entity);calls=len(h.remote.calls);before=h.store.db.total_changes
  self.assertEqual(h.send(staged['adoption_id']),saved);self.assertEqual(len(h.remote.calls),calls);self.assertEqual(before,h.store.db.total_changes)

 def test_unattempted_adoption_remains_locally_cancellable_after_redirect(self):
  h=self.h;staged=h.stage();redirect(h.store,h.session,h.scope,h.entity);calls=len(h.remote.calls)
  intent=h.host.get(h.session,h.scope,adoption_id=staged['adoption_id'])
  result=h.host.cancel(h.session,h.scope,adoption_id=staged['adoption_id'],expected_content_digest=intent['content_digest'],reason='Review changed identity',operation_id='cancel-redirected-adoption')
  self.assertEqual(result['state'],'cancelled');self.assertEqual(len(h.remote.calls),calls);self.assertEqual(h.changed,0)
