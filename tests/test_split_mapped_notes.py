"""Explicit preservation atomically pauses existing notes during a candidate split."""
import unittest
from unittest.mock import patch
from seraph_platform import PlatformError
from seraph_platform.core import encode,request_authority
from seraph_platform.entity_split_commands import EntitySplitCommands
from seraph_platform.trilium_sync_pause import TriliumSyncPause
from seraph_platform.trust import EvidenceTrust
from seraph_platform.promotion import Promotion
import test_entity_merge_imports as fixtures

class SplitMappedNoteTests(unittest.TestCase):
 def setUp(self):
  self.h=h=fixtures.ImportedMergeTests();self.addCleanup(h.doCleanups);h.setUp()
  self.store=h.store;self.f=h.f;self.sync,self.document,self.mapping=h.bind_sync_note(0);self.api=EntitySplitCommands(self.store);self.pause=TriliumSyncPause(self.store);self.reviews=[]
  plan=self.preview(routes=None);self.routes=[dict(assertion_id=r['assertion_id'],expected_revision=r['revision'],field=f,target_entity_id=h.ids[1]) for r in plan['current_assertions'] for f in r['source_fields']]
  for index,t in enumerate(self.preview()['target_support_reviews']['review_templates']):
   name='mapped-split-support:'+str(index);src=self.store.record_source(self.f.admin,self.f.scope,system='manual.split',external_id=name,content=encode(t),operation_id=name)
   EvidenceTrust(self.store).source_attest(self.f.admin,self.f.scope,src['source_id'],source_revision=1,expected_attestation_revision=0,status='verified',origin_family='manual',origin_ref='synthetic://'+name,reason='Synthetic exact split support',operation_id=name+':attest')
   self.reviews.append(dict(assertion_id=t['assertion_id'],decision_source_id=src['source_id'],decision_source_revision=1))
  self.drain()
 def drain(self):
  for _ in range(50):
   if Promotion(self.store).run_one(self.f.admin,self.f.scope)['state']=='idle':return
  self.fail('Synthetic task drain incomplete')
 def args(self,**kw):
  args=dict(source_entity_id=self.h.ids[0],expected_source_revision=1,targets=[dict(entity_id=self.h.ids[1],expected_revision=1)],routes=getattr(self,'routes',None),support_reviews=self.reviews,preserve_notes=True);
  if getattr(self,'endpoint_reviews',None) is not None:args['endpoint_reviews']=self.endpoint_reviews
  args.update(kw);return args
 def preview(self,**kw):return self.api.preview(self.f.admin,self.f.scope,**self.args(**kw))
 def apply(self,plan,**kw):
  args=dict(**self.args(),plan_digest=plan['plan_digest'],reason='Synthetic existing notes preserved',operation_id='mapped-public-split',confirm_split=True);args.update(kw)
  return self.api.apply(self.f.admin,self.f.scope,**args)
 def undo_plan(self):return self.api.compensation_preview(self.f.admin,self.f.scope,original_operation_id='mapped-public-split')
 def undo(self,plan):return self.api.compensate(self.f.admin,self.f.scope,original_operation_id='mapped-public-split',plan_digest=plan['plan_digest'],reason='Synthetic restore with notes retained',operation_id='mapped-public-undo',confirm_compensation=True)
 def originals(self):return {t:[tuple(r) for r in self.store.db.execute('SELECT * FROM '+t)] for t in ('trilium_sync_maps','trilium_sync_baselines','migration_decision_events','trilium_notes','trilium_bindings')}
 def state(self,mapping=None):return self.pause.get(self.f.admin,self.f.scope,mapping_id=mapping or self.mapping)
 def test_preview_requires_explicit_preservation_and_does_not_pause(self):
  before=self.store.db.total_changes;blocked=self.preview(preserve_notes=False);self.assertIn('SPLIT_NOTE_DISPOSITION_REQUIRED',blocked['blockers']);plan=self.preview();self.assertTrue(plan['execution_available'],plan['blockers']);self.assertEqual(plan['note_obligations']['notes'][0]['disposition'],'preserve_paused');self.assertEqual(before,self.store.db.total_changes);self.assertFalse(self.state()['paused'])
 def test_complete_existing_notes_are_paused_and_retained_with_native_history(self):
  _,_,target=self.h.bind_sync_note(1);plan=self.preview();before=self.originals();result=self.apply(plan)
  self.assertEqual(result['notes_preserved'],2);self.assertTrue(self.state()['paused']);self.assertTrue(self.state(target)['paused']);self.assertEqual(before,self.originals())
  changes=self.store.db.total_changes;self.assertEqual(result,self.apply(plan));self.assertEqual(changes,self.store.db.total_changes);self.assertEqual(self.api.get(self.f.admin,self.f.scope,operation_id='mapped-public-split')['record'],result)
 def test_compensation_restores_knowledge_but_never_resumes_or_rewrites_notes(self):
  before=self.originals();plan=self.preview();aid=plan['current_assertions'][0]['assertion_id'];old=self.store.get_assertion(self.f.admin,self.f.scope,aid)['body'];self.apply(plan);self.drain();undo=self.undo_plan();self.assertTrue(undo['execution_available'],undo['blockers']);result=self.undo(undo);self.assertEqual(result,self.undo(undo))
  self.assertEqual(self.store.get_assertion(self.f.admin,self.f.scope,aid)['body'],old);self.assertEqual(before,self.originals());self.assertTrue(self.state()['paused']);self.assertEqual(self.state()['revision'],1)
 def test_preexisting_pause_is_reused_without_a_second_pause_transition(self):
  self.pause.set(self.f.admin,self.f.scope,mapping_id=self.mapping,expected_mapping_revision=1,expected_pause_revision=0,paused=True,reason='Synthetic prior pause',operation_id='preexisting-note-pause',confirm_change=True)
  command=self.state()['command'];self.apply(self.preview());self.assertEqual(self.state()['command'],command);self.assertEqual(self.state()['revision'],1)
 def test_note_pause_change_invalidates_old_plan_before_partial_effects(self):
  plan=self.preview();self.pause.set(self.f.admin,self.f.scope,mapping_id=self.mapping,expected_mapping_revision=1,expected_pause_revision=0,paused=True,reason='Synthetic later pause',operation_id='later-pause-before-split',confirm_change=True);before=self.store.db.total_changes
  with self.assertRaises(PlatformError) as error:self.apply(plan)
  self.assertEqual(error.exception.code,'REVISION_CONFLICT');self.assertEqual(before,self.store.db.total_changes)
 def test_manual_release_blocks_old_compensation_but_keeps_historical_receipt(self):
  result=self.apply(self.preview());self.drain();undo=self.undo_plan();self.pause.set(self.f.admin,self.f.scope,mapping_id=self.mapping,expected_mapping_revision=1,expected_pause_revision=1,paused=False,reason='Synthetic explicit release',operation_id='release-after-split',confirm_change=True)
  self.assertFalse(self.undo_plan()['execution_available']);self.assertEqual(self.api.get(self.f.admin,self.f.scope,operation_id='mapped-public-split')['record'],result)
  with self.assertRaises(PlatformError):self.undo(undo)
  self.assertFalse(self.state()['paused'])
 def test_pause_release_and_repause_cannot_restore_old_compensation_guard(self):
  self.apply(self.preview());self.drain()
  for state,version,op in ((False,1,'release-note'),(True,2,'repause-note')):self.pause.set(self.f.admin,self.f.scope,mapping_id=self.mapping,expected_mapping_revision=1,expected_pause_revision=version,paused=state,reason='Synthetic later transition',operation_id=op,confirm_change=True)
  self.assertFalse(self.undo_plan()['execution_available']);self.assertTrue(self.state()['paused'])
 def test_late_public_failure_rolls_back_every_pause_and_knowledge_child(self):
  plan=self.preview();before=self.originals();ops=[tuple(r) for r in self.store.db.execute('SELECT * FROM operations')];native=self.store._event
  def event(*args,**kw):
   if args[1]=='entity_split_command':raise RuntimeError('Synthetic late mapped-note split failure')
   return native(*args,**kw)
  with patch.object(self.store,'_event',side_effect=event),self.assertRaises(RuntimeError):self.apply(plan)
  self.assertEqual(before,self.originals());self.assertEqual(ops,[tuple(r) for r in self.store.db.execute('SELECT * FROM operations')]);self.assertFalse(self.state()['paused'])
 def test_new_target_mapping_after_preview_requires_complete_recheck(self):
  plan=self.preview();_,_,target=self.h.bind_sync_note(1)
  with self.assertRaises(PlatformError) as error:self.apply(plan)
  self.assertEqual(error.exception.code,'REVISION_CONFLICT');self.assertFalse(self.state()['paused']);self.assertFalse(self.state(target)['paused'])
 def test_read_admin_preview_does_not_grant_pause_or_split_authority(self):
  with request_authority([self.f.scope],{'admin','read'}):
   plan=self.preview();self.assertTrue(plan['execution_available'])
   with self.assertRaises(PlatformError):self.apply(plan)
  self.assertFalse(self.state()['paused'])
 def test_baseline_advance_invalidates_plan_without_pausing_otherwise_unchanged_notes(self):
  plan=self.preview();prepared=self.sync.prepare(self.f.admin,self.f.scope,mapping_id=self.mapping,expected_revision=1,note_document=self.document,manual_html='<p>Synthetic manual</p>',remote_revision='synthetic-v1',operation_id='mapped-note-later-plan')
  self.sync.acknowledge(self.f.admin,self.f.scope,plan_id=prepared['plan_id'],expected_revision=1,operation_id='mapped-note-later-ack')
  with self.assertRaises(PlatformError) as error:self.apply(plan)
  self.assertEqual(error.exception.code,'REVISION_CONFLICT');self.assertFalse(self.state()['paused'])
 def test_a_second_pause_failure_rolls_back_the_first_pause(self):
  _,_,target=self.h.bind_sync_note(1);plan=self.preview();original=TriliumSyncPause.set;calls=[];before=self.originals()
  def paused(api,*args,**kw):
   calls.append(kw['mapping_id'])
   if len(calls)==2:raise RuntimeError('Synthetic second note pause failure')
   return original(api,*args,**kw)
  with patch.object(TriliumSyncPause,'set',paused),self.assertRaises(RuntimeError):self.apply(plan)
  self.assertEqual(before,self.originals());self.assertFalse(self.state()['paused']);self.assertFalse(self.state(target)['paused'])
 def test_missing_pause_native_proof_cannot_become_a_successful_public_history(self):
  self.apply(self.preview());operation=self.state()['command']['operation_id'];self.store.db.execute('DROP TRIGGER immutable_operations_update');self.store.db.execute("UPDATE operations SET result_json='{}' WHERE operation_id=?",(operation,))
  with self.assertRaises(PlatformError):self.api.get(self.f.admin,self.f.scope,operation_id='mapped-public-split')
  with self.assertRaises(PlatformError):self.undo_plan()
 def test_preservation_choice_never_waives_an_uncertain_remote_attempt(self):
  import test_sync_identity_interlock as attempts
  h=attempts.SyncIdentityInterlockTests();self.addCleanup(h.doCleanups);h.setUp();delivery=h.h;respond=delivery.remote.respond
  def response(payload):
   if payload['action']=='compare_replace':return 503,{'error':'SYNTHETIC'}
   return respond(payload)
  delivery.remote.respond=response;self.assertEqual(delivery.send()['state'],'expected_present');calls=len(delivery.remote.calls)
  plan=EntitySplitCommands(delivery.store).preview(delivery.session,delivery.scope,source_entity_id=h.entity,expected_source_revision=h.source_revision,targets=[dict(entity_id=h.target,expected_revision=1)],preserve_notes=True)
  self.assertIn('SYNCHRONIZATION_IN_FLIGHT',plan['blockers']);self.assertFalse(plan['execution_available']);self.assertEqual(calls,len(delivery.remote.calls))

 def prepare_fixed(self):
  from seraph_platform.assertion_interpretation import AssertionInterpretation
  from seraph_platform.core import digest
  self.reviews=[];plan=self.preview();aid=plan['current_assertions'][0]['assertion_id'];row=self.store.get_assertion(self.f.admin,self.f.scope,aid)
  with self.store.transaction():AssertionInterpretation(self.store)._capture_in_transaction(self.f.admin,self.f.scope,assertion_id=aid,assertion_revision=1,expected_body_fingerprint=digest(row['body']),basis_digest='synthetic-mapped-fixed',operation_id='mapped-fixed-capture')
  self.endpoint_reviews=[]
  def proof(document,name):
   src=self.store.record_source(self.f.admin,self.f.scope,system='manual.split',external_id=name,content=encode(document),operation_id=name)
   EvidenceTrust(self.store).source_attest(self.f.admin,self.f.scope,src['source_id'],source_revision=1,expected_attestation_revision=0,status='verified',origin_family='manual',origin_ref='synthetic://'+name,reason='Synthetic combined fixed and note review',operation_id=name+':attest')
   return src['source_id']
  for i,item in enumerate(self.preview()['fixed_endpoint_reviews']['items']):self.endpoint_reviews.append(dict(assertion_id=item['assertion_id'],assertion_revision=item['assertion_revision'],source_id=proof(item['review_template'],'mapped-fixed-review:'+str(i)),source_revision=1,fields=item['fields']))
  for i,t in enumerate(self.preview()['target_support_reviews']['review_templates']):self.reviews.append(dict(assertion_id=t['assertion_id'],decision_source_id=proof(t,'mapped-fixed-support:'+str(i)),decision_source_revision=1))
  self.drain();return aid
 def test_fixed_endpoint_review_and_note_pauses_share_one_reversible_transaction(self):
  from seraph_platform.assertion_interpretation import AssertionInterpretation
  from seraph_platform.interpretation_decision import inspect
  aid=self.prepare_fixed();api=AssertionInterpretation(self.store);old=api.read(self.f.admin,self.f.scope,assertion_id=aid,assertion_revision=1);before=self.originals();plan=self.preview();self.assertTrue(plan['execution_available'],plan['blockers']);self.apply(plan)
  self.assertTrue(inspect(self.store,self.f.admin,self.f.scope,aid,2)['native_binding_verified']);self.assertTrue(self.state()['paused']);self.assertEqual(before,self.originals())
  self.drain();undo=self.undo_plan();self.assertTrue(undo['execution_available'],undo['blockers']);self.undo(undo);self.assertEqual(api.read(self.f.admin,self.f.scope,assertion_id=aid,assertion_revision=3)['endpoints'],old['endpoints']);self.assertTrue(self.state()['paused']);self.assertEqual(before,self.originals())
