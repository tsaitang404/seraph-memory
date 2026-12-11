"""Public identity migration: exact previews, atomic receipts and guarded undo."""
import json
import unittest
from unittest.mock import patch
from seraph_platform import PlatformError,Session
from seraph_platform.core import request_authority,encode,digest
from seraph_platform.entity_merge_commands import EntityMergeCommands,APPLY,COMPENSATE,native_id
from seraph_platform.promotion import Promotion
import test_entity_merge_core as core_fixture
import test_entity_merge_imports as import_fixture


class PublicMergeTests(unittest.TestCase):
 def setUp(self):
  h=self.h=core_fixture.CoreMergeTests();h.setUp();self.addCleanup(h.doCleanups)
  self.f=h.f;self.store=h.f.store;self.api=EntityMergeCommands(self.store)
 def preview(self,**kw):
  args=dict(source_entity_id=self.h.ids[0],target_entity_id=self.h.ids[1],expected_source_revision=1,expected_target_revision=1);args.update(kw)
  return self.api.preview(self.f.admin,self.f.scope,**args)
 def apply(self,**kw):
  args=dict(source_entity_id=self.h.ids[0],target_entity_id=self.h.ids[1],expected_source_revision=1,expected_target_revision=1,
   plan_digest=kw['plan_digest'] if 'plan_digest' in kw else self.preview()['plan_digest'],decision_source_id=self.h.proof['source_id'],decision_source_revision=1,decision='same_real_entity',
   reason='Synthetic public identity decision',operation_id='public-merge',confirm_merge=True);args.update(kw)
  return self.api.apply(self.f.admin,self.f.scope,**args)
 def drain(self):
  worker=Promotion(self.store)
  for _ in range(50):
   if worker.run_one(self.f.admin,self.f.scope)['state']=='idle':return
  self.fail('Synthetic jobs did not drain')
 def comp_plan(self):return self.api.compensation_preview(self.f.admin,self.f.scope,original_operation_id='public-merge')
 def compensate(self,**kw):
  args=dict(original_operation_id='public-merge',plan_digest=kw['plan_digest'] if 'plan_digest' in kw else self.comp_plan()['plan_digest'],reason='Synthetic explicit compensation',operation_id='public-undo',confirm_compensation=True);args.update(kw)
  return self.api.compensate(self.f.admin,self.f.scope,**args)
 def rejected(self,call,code=None):
  with self.assertRaises(PlatformError) as error:call()
  if code:self.assertEqual(error.exception.code,code)
  return error.exception.code
 def snapshot(self):
  return {table:[tuple(row) for row in self.store.db.execute('SELECT * FROM '+table)] for table in
   ('assertions','assertion_revisions','assertion_evidence','evidence_contributions','entity_redirect_heads','entity_redirect_revisions','outbox','operations')}
 def test_preview_is_read_only_and_raw_digest_cannot_authorize(self):
  before=self.snapshot();plan=self.preview();self.assertEqual(before,self.snapshot())
  self.assertTrue(plan['execution_available']);self.assertEqual(plan['blockers'],[]);self.assertFalse(plan['authorization_granted'])
  self.assertNotEqual(plan['plan_digest'],plan['core_plan_digest'])
  self.rejected(lambda:self.apply(plan_digest=plan['core_plan_digest']),'REVISION_CONFLICT');self.assertEqual(before,self.snapshot())
 def test_public_merge_and_compensation_preserve_l3_history_and_exact_retry(self):
  plan=self.preview();result=self.apply();self.assertEqual(result['schema'],APPLY)
  before=self.snapshot();self.assertEqual(result,self.apply(plan_digest=plan['plan_digest']));self.assertEqual(before,self.snapshot())
  self.assertEqual(self.api.get(self.f.admin,self.f.scope,operation_id='public-merge')['record'],result)
  self.assertEqual(self.api.list(self.f.admin,self.f.scope)['items'],[result])
  self.drain();before=self.snapshot();undo_plan=self.comp_plan();self.assertTrue(undo_plan['execution_available']);self.assertEqual(before,self.snapshot())
  undo=self.compensate();self.assertEqual(undo['schema'],COMPENSATE);self.assertFalse(undo['full_split_complete'])
  record=self.store.get_assertion(self.f.admin,self.f.scope,self.h.claim['assertion_id']);self.assertEqual(record['revision'],3);self.assertEqual(record['body']['subject_id'],self.h.ids[0])
  self.assertEqual(self.store.db.execute('SELECT accepted_revision FROM acceptances WHERE assertion_id=?',(record['assertion_id'],)).fetchone()[0],1)
  before=self.snapshot();self.assertEqual(result,self.apply(plan_digest=plan['plan_digest']));self.assertEqual(undo,self.compensate(plan_digest=undo_plan['plan_digest']));self.assertEqual(before,self.snapshot())
  first=self.api.list(self.f.admin,self.f.scope,limit=1);self.assertEqual(first['items'],[result]);self.assertTrue(first['has_more'])
  last=self.api.list(self.f.admin,self.f.scope,after=first['next_after'],limit=1);self.assertEqual(last['items'],[undo]);self.assertFalse(last['has_more'])
  self.assertNotIn('memory original claim',json.dumps(last))
 def test_explicit_decision_permissions_top_level_and_stable_operation_required(self):
  before=self.snapshot()
  for args in ({'confirm_merge':False},{'confirm_merge':1},{'preserve_competing_notes':1},{'decision':'probably'},{'operation_id':' public-merge'}):self.rejected(lambda args=args:self.apply(**args))
  for permissions in ({'read'},{'read','admin'},{'read','admin','write'}):
   with request_authority([self.f.scope],permissions):self.rejected(self.apply,'INSUFFICIENT_SCOPE')
  plan=self.preview()
  with self.store.transaction():self.rejected(lambda:self.apply(plan_digest=plan['plan_digest']),'ENTITY_REDIRECT_CONTEXT')
  self.assertEqual(before,self.snapshot())
 def test_unknown_scoped_contract_and_assertion_collision_remain_blocked(self):
  self.store.db.execute('CREATE TABLE public_unknown(id TEXT,scope_id TEXT,payload_json TEXT)')
  self.store.db.execute('INSERT INTO public_unknown VALUES (?,?,?)',('row',self.f.scope,'{}'))
  self.assertFalse(self.preview()['execution_available']);before=self.snapshot();self.rejected(self.apply,'IDENTITY_REVIEW_REQUIRED');self.assertEqual(before,self.snapshot())
 def test_late_public_event_failure_rolls_back_child_and_all_revisions(self):
  before=self.snapshot();original=self.store._event
  def event(*args,**kw):
   if len(args)>1 and args[1]=='entity_merge_command':raise PlatformError('TEST_ABORT','Synthetic late public receipt failure')
   return original(*args,**kw)
  with patch.object(self.store,'_event',side_effect=event):self.rejected(self.apply,'TEST_ABORT')
  self.assertEqual(before,self.snapshot());self.assertFalse(self.store.db.execute('PRAGMA foreign_key_check').fetchall())
 def test_later_correction_blocks_preview_and_stale_compensation(self):
  self.apply();self.drain();plan=self.comp_plan();self.assertTrue(plan['execution_available'])
  body=self.store.get_assertion(self.f.admin,self.f.scope,self.h.claim['assertion_id'])['body'];body['text']='Later independent human correction'
  self.store.revise_assertion(self.f.admin,self.f.scope,self.h.claim['assertion_id'],body=body,source_id=self.h.evidence['source_id'],source_revision=1,expected_revision=2,reason='Human correction',operation_id='later-human')
  self.drain();before=self.snapshot();self.assertFalse(self.comp_plan()['execution_available']);self.assertEqual(before,self.snapshot())
  self.rejected(lambda:self.compensate(plan_digest=plan['plan_digest']),'REVISION_CONFLICT');self.assertEqual(before,self.snapshot())
 def test_get_and_history_require_native_receipt_and_exact_parent_fields(self):
  self.apply();child=native_id(APPLY,self.f.admin.principal_id,'public-merge')
  # Simulated storage damage in an isolated synthetic database only.
  self.store.db.execute('DROP TRIGGER immutable_operations_delete')
  self.store.db.execute('DELETE FROM operations WHERE operation_id=?',(child,))
  self.rejected(lambda:self.api.get(self.f.admin,self.f.scope,operation_id='public-merge'),'NOT_FOUND')
  self.rejected(lambda:self.api.list(self.f.admin,self.f.scope),'NOT_FOUND')
 def test_second_admin_compensates_with_explicit_original_actor(self):
  result=self.apply();self.drain();other=Session(self.store.provision_principal(self.f.admin,'Synthetic second admin',admin=True))
  args=dict(original_operation_id='public-merge',original_principal_id=self.f.admin.principal_id)
  plan=self.api.compensation_preview(other,self.f.scope,**args);self.assertTrue(plan['execution_available'])
  undone=self.api.compensate(other,self.f.scope,**args,plan_digest=plan['plan_digest'],reason='Second admin reconciliation',operation_id='second-admin-undo',confirm_compensation=True)
  self.assertEqual(undone['principal_id'],other.principal_id);self.assertEqual(self.api.list(other,self.f.scope)['items'],[result,undone])
 def test_service_descriptors_and_authenticated_call_ceiling(self):
  from seraph_platform.service import ToolService,Credential
  service=ToolService(self.store,[]);descriptors={r['name']:r for r in service.descriptors()}
  for name,fields in {'entity_merge_preview':['preserve_competing_notes'],'entity_merge_apply':['preserve_competing_notes','confirm_merge'],'entity_merge_compensate':['confirm_compensation']}.items():
   for field in fields:self.assertEqual(descriptors[name]['inputSchema']['properties'][field]['type'],'boolean')
  self.assertEqual(descriptors['entity_merge_apply']['inputSchema']['properties']['expected_source_revision']['type'],'integer')
  credential=Credential('0'*64,self.f.admin.principal_id,frozenset({self.f.scope}),self.store.clock()+60,permissions=frozenset({'read'}))
  self.rejected(lambda:service.call(credential,'entity_merge_list',{'scope_id':self.f.scope}),'INSUFFICIENT_SCOPE')
 def test_malformed_parent_receipt_is_refused_without_unhandled_key_error(self):
  self.apply();operation='public-merge';row=self.store.db.execute('SELECT result_json FROM operations WHERE operation_id=?',(operation,)).fetchone()
  record=json.loads(row[0]);del record['request']['source_entity_id']
  fingerprint=digest(dict(kind='entity.merge_apply',scope_id=self.f.scope,payload=record['request']))
  self.store.db.execute('DROP TRIGGER immutable_operations_update')
  self.store.db.execute('UPDATE operations SET input_digest=?,result_json=? WHERE operation_id=?',(fingerprint,encode(record),operation))
  self.rejected(lambda:self.api.get(self.f.admin,self.f.scope,operation_id=operation),'MAPPING_INTEGRITY')
 def test_compensation_public_event_failure_rolls_back_then_exact_retry_succeeds(self):
  self.apply();self.drain();plan=self.comp_plan();before=self.snapshot();original=self.store._event
  def event(*args,**kw):
   if len(args)>1 and args[1]=='entity_merge_command':raise PlatformError('TEST_ABORT','Synthetic compensation event failure')
   return original(*args,**kw)
  with patch.object(self.store,'_event',side_effect=event):self.rejected(lambda:self.compensate(plan_digest=plan['plan_digest']),'TEST_ABORT')
  self.assertEqual(before,self.snapshot());self.assertTrue(self.compensate(plan_digest=plan['plan_digest'])['compensation_applied'])
 def test_parent_receipt_insertion_failure_rolls_back_child(self):
  self.store.db.execute("CREATE TRIGGER synthetic_public_receipt_failure BEFORE INSERT ON operations WHEN NEW.operation_id='public-merge' BEGIN SELECT RAISE(ABORT,'synthetic receipt failure'); END")
  import sqlite3
  before=self.snapshot()
  with self.assertRaises(sqlite3.IntegrityError):self.apply()
  self.assertEqual(before,self.snapshot())
 def test_changed_retry_inputs_and_missing_independent_proof_do_not_write(self):
  plan=self.preview();self.rejected(lambda:self.apply(decision_source_id=self.h.evidence['source_id']),'IDENTITY_REVIEW_REQUIRED')
  result=self.apply();before=self.snapshot()
  self.rejected(lambda:self.apply(plan_digest=plan['plan_digest'],reason='Changed reason'),'OPERATION_REUSED')
  self.assertEqual(before,self.snapshot());self.assertEqual(self.api.get(self.f.admin,self.f.scope,operation_id='public-merge')['record'],result)
 def test_http_public_merge_round_trip_and_credential_ceiling(self):
  import hashlib,secrets,threading,http.client
  from seraph_platform.service import ToolService,Credential,local_server
  tokens=[secrets.token_urlsafe(32) for _ in range(3)]
  rights=[frozenset({'read','write','accept','admin'}),frozenset({'read','admin'}),frozenset({'read'})]
  credentials=[Credential(hashlib.sha256(token.encode()).hexdigest(),self.f.admin.principal_id,frozenset({self.f.scope}),self.store.clock()+60,permissions=permissions) for token,permissions in zip(tokens,rights)]
  server=local_server(ToolService(self.store,credentials));thread=threading.Thread(target=server.serve_forever,kwargs={'poll_interval':.01},daemon=True);thread.start()
  def call(index,name,args):
   connection=http.client.HTTPConnection('127.0.0.1',server.server_port,timeout=5)
   try:
    connection.request('POST','/v1/tools/call',body=json.dumps(dict(name=name,arguments=dict(scope_id=self.f.scope,**args))),headers={'Authorization':'Bearer '+tokens[index],'Content-Type':'application/json'})
    response=connection.getresponse();value=json.loads(response.read());self.assertEqual(response.getheader('Cache-Control'),'no-store');return response.status,value
   finally:connection.close()
  try:
   args=dict(source_entity_id=self.h.ids[0],target_entity_id=self.h.ids[1],expected_source_revision=1,expected_target_revision=1)
   status,value=call(1,'entity_merge_preview',args);self.assertEqual(status,200);plan=value['result'];self.assertTrue(plan['execution_available'])
   args.update(plan_digest=plan['plan_digest'],decision_source_id=self.h.proof['source_id'],decision_source_revision=1,decision='same_real_entity',reason='Synthetic HTTP decision',operation_id='http-merge',confirm_merge=True)
   before=self.snapshot();status,value=call(1,'entity_merge_apply',args);self.assertEqual(value['error'],'INSUFFICIENT_SCOPE');self.assertEqual(before,self.snapshot())
   status,value=call(0,'entity_merge_apply',dict(args,principal_id=self.f.admin.principal_id));self.assertEqual(value['error'],'INPUT_INVALID');self.assertEqual(before,self.snapshot())
   status,value=call(0,'entity_merge_apply',args);self.assertEqual(status,200);result=value['result'];self.assertTrue(result['identity_merge_applied'])
   status,value=call(1,'entity_merge_get',dict(operation_id='http-merge'));self.assertEqual(value['result']['record'],result)
   status,value=call(2,'entity_merge_list',{});self.assertEqual(value['error'],'INSUFFICIENT_SCOPE')
  finally:server.shutdown();thread.join(5);server.server_close()


class PreservedNoteMergeTests(unittest.TestCase):
 def setUp(self):
  h=self.h=import_fixture.ImportedMergeTests();h.setUp();self.addCleanup(h.doCleanups);self.f=h.f;self.store=h.store;self.api=EntityMergeCommands(self.store)
  self.mappings=[h.bind_sync_note(index) for index in (0,1)]
 def preview(self,preserve=False):
  return self.api.preview(self.f.admin,self.f.scope,source_entity_id=self.h.ids[0],target_entity_id=self.h.ids[1],expected_source_revision=1,expected_target_revision=1,preserve_competing_notes=preserve)
 def apply(self,plan,preserve=False):
  return self.api.apply(self.f.admin,self.f.scope,source_entity_id=self.h.ids[0],target_entity_id=self.h.ids[1],expected_source_revision=1,expected_target_revision=1,plan_digest=plan['plan_digest'],decision_source_id=self.h.proof['source_id'],decision_source_revision=1,decision='same_real_entity',reason='Synthetic preserve all notes decision',operation_id='public-note-merge',confirm_merge=True,preserve_competing_notes=preserve)
 def test_competing_notes_preserved_exactly_and_both_paused(self):
  self.assertFalse(self.preview()['execution_available']);self.assertIn('NOTE_PRESERVATION_CONFIRMATION_REQUIRED',self.preview()['blockers'])
  self.h.plan=self.h.preview()
  with self.assertRaises(PlatformError):self.h.apply()
  plan=self.preview(True);self.assertTrue(plan['execution_available']);self.assertEqual(plan['note_preservation']['notes_checked'],2)
  before=self.h.snapshot();result=self.apply(plan,True);self.assertEqual(result['notes_preserved'],2);self.assertEqual(before,self.h.snapshot())
  for sync,document,mapping in self.mappings:
   current=sync.get(self.f.admin,self.f.scope,mapping_id=mapping);self.assertEqual(current['baseline'],document);self.assertTrue(current['sync_write_blocked'])
  self.assertFalse(result['synchronization_resumed']);self.assertNotIn('Synthetic manual',json.dumps(result))
 def test_note_baseline_drift_invalidates_public_plan(self):
  plan=self.preview(True);self.store.db.execute("UPDATE trilium_sync_baselines SET remote_revision='changed' WHERE mapping_id=?",(self.mappings[0][2],))
  before=self.h.snapshot()
  with self.assertRaises(PlatformError) as error:self.apply(plan,True)
  self.assertEqual(error.exception.code,'REVISION_CONFLICT');self.assertEqual(before,self.h.snapshot())
