"""Public HTTP/MCP choice commands share native CAS, evidence and permission gates."""
import hashlib
import json
import threading
import unittest
from unittest.mock import patch
from seraph_platform import PlatformError
from seraph_platform.service import ToolService,Credential,local_server
from seraph_platform.client import PlatformClient
from seraph_platform.mcp import dispatch
from seraph_platform.trilium_sync_identity import TriliumSyncIdentity
import test_trilium_note_selection_storage as fixtures


class NoteSelectionToolTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.StoredSelectionTests();self.h.setUp();self.addCleanup(self.h.doCleanups)
  self.store=self.h.store;self.scope=self.h.scope;self.session=self.h.session;self.token='synthetic-note-selection-http-token-0123456789'
  self.credential=self.credential_for({'read','write','accept','admin'})
  self.service=ToolService(self.store,[self.credential])
 def credential_for(self,permissions):return Credential(hashlib.sha256(self.token.encode()).hexdigest(),self.session.principal_id,frozenset({self.scope}),self.store.clock()+900,permissions=frozenset(permissions))
 def args(self,**changes):
  preferred=self.h.h.maps[0];plan=self.h.h.preview(preferred)
  value=dict(mapping_id=self.h.h.h.mapping,expected_revision=1,preferred_mapping_id=preferred,preview_digest=plan['plan_digest'],expected_selection_revision=0,decision_source_id=self.h.h.h.f.proof['source_id'],decision_source_revision=1,reason='Synthetic explicit tool choice',operation_id='tool-choice',confirm_selection=True)
  value.update(changes);return value
 def call(self,name,args,credential=None):return self.service.call(credential or self.credential,name,dict(scope_id=self.scope,**args))
 def get(self):return self.call('trilium_note_selection_get',dict(canonical_entity_id=self.h.root,instance_id=self.h.instance))
 def cancel_args(self,**changes):
  args=dict(canonical_entity_id=self.h.root,instance_id=self.h.instance,expected_selection_revision=1,reason='Synthetic explicit tool cancellation',operation_id='tool-cancel',confirm_cancel=True);args.update(changes);return args
 def test_schema_declares_integer_revisions_boolean_confirmation_and_no_generic_mutator(self):
  tools={row['name']:row for row in self.service.descriptors()}
  for name,confirmation,minimum in (('select','confirm_selection',0),('cancel','confirm_cancel',1)):
   props=tools['trilium_note_selection_'+name]['inputSchema']['properties']
   self.assertEqual(props['expected_selection_revision'],{'type':'integer','minimum':minimum});self.assertEqual(props[confirmation]['type'],'boolean')
  self.assertNotIn('_record_local',tools);self.assertNotIn('_cancel_local',tools)
 def test_public_selection_and_cancellation_are_local_idempotent_and_keep_all_notes(self):
  before={t:list(map(tuple,self.store.db.execute('SELECT * FROM '+t))) for t in ('trilium_sync_maps','trilium_sync_baselines','trilium_notes')};args=self.args()
  with patch('seraph_platform.trilium_connector.TriliumConnector.observe',side_effect=AssertionError('Choice must not observe remote notes')):
   chosen=self.call('trilium_note_selection_select',args);self.assertEqual(self.call('trilium_note_selection_select',args),chosen)
   self.assertEqual(self.get()['revision'],1);self.assertFalse(chosen['synchronization_resumed'])
   cancelled=self.call('trilium_note_selection_cancel',self.cancel_args());self.assertEqual(cancelled['action'],'cancel');self.assertEqual(self.call('trilium_note_selection_cancel',self.cancel_args()),cancelled)
   self.assertEqual(self.call('trilium_note_selection_select',args),chosen);self.assertEqual(self.get()['revision'],2)
  self.assertEqual(before,{t:list(map(tuple,self.store.db.execute('SELECT * FROM '+t))) for t in before})
  for key in self.h.h.maps:self.assertFalse(TriliumSyncIdentity(self.store).get(self.session,self.scope,mapping_id=key)['resume_eligible'])
 def test_actual_http_select_and_mcp_get_use_same_native_history(self):
  server=local_server(self.service);thread=threading.Thread(target=server.serve_forever,kwargs={'poll_interval':.01},daemon=True);thread.start()
  try:
   client=PlatformClient('http://127.0.0.1:'+str(server.server_port),self.scope,'secret://synthetic-choice',lambda _:self.token)
   result=client.call('trilium_note_selection_select',self.args());self.assertEqual(result['revision'],1)
   response=dispatch(self.service,self.credential,dict(jsonrpc='2.0',id=1,method='tools/call',params=dict(name='trilium_note_selection_get',arguments=dict(scope_id=self.scope,canonical_entity_id=self.h.root,instance_id=self.h.instance))))
   self.assertFalse(response['result']['isError']);state=json.loads(response['result']['content'][0]['text']);self.assertEqual(state['selection'],result)
   self.assertNotIn('_choice_basis',json.dumps(state));self.assertNotIn('plan_json',json.dumps(state))
  finally:server.shutdown();thread.join();server.server_close()
 def test_exact_valid_requests_cannot_exceed_delegated_permissions(self):
  args=self.args()
  for permissions in ({'read'},{'read','write','admin'},{'read','accept','admin'}):
   with self.subTest(permissions=permissions),self.assertRaises(PlatformError):self.call('trilium_note_selection_select',args,self.credential_for(permissions))
  self.assertEqual(self.h.state()['revision'],0)
  self.call('trilium_note_selection_select',args)
  with self.assertRaises(PlatformError):self.call('trilium_note_selection_cancel',self.cancel_args(),self.credential_for({'read','write','admin'}))
  self.assertEqual(self.h.state()['revision'],1)
 def test_confirmation_and_fresh_selection_version_are_required(self):
  with self.assertRaises(PlatformError):self.call('trilium_note_selection_select',self.args(confirm_selection=False))
  self.call('trilium_note_selection_select',self.args())
  with self.assertRaises(PlatformError) as error:self.call('trilium_note_selection_select',self.args(operation_id='stale-tool-choice'))
  self.assertEqual(error.exception.code,'REVISION_CONFLICT')
  with self.assertRaises(PlatformError):self.call('trilium_note_selection_cancel',self.cancel_args(confirm_cancel=False))
  self.assertEqual(self.h.state()['revision'],1)
 def test_unknown_effects_and_stale_preview_cannot_be_bypassed_by_tools(self):
  with self.assertRaises(PlatformError):self.call('trilium_note_selection_select',self.args(preview_digest='0'*64))
  self.call('trilium_note_selection_select',self.args())
  with patch('seraph_platform.sync_identity_interlock.inspect_sync_interlock',return_value={'blocked':True}),self.assertRaises(PlatformError) as error:self.call('trilium_note_selection_cancel',self.cancel_args())
  self.assertEqual(error.exception.code,'SYNCHRONIZATION_IN_FLIGHT');self.assertEqual(self.h.state()['revision'],1)
 def test_public_command_waits_for_other_thread_but_refuses_own_nested_context(self):
  args=self.args();started=threading.Event();finished=threading.Event();values=[];errors=[]
  def worker():
   started.set()
   try:values.append(self.call('trilium_note_selection_select',args))
   except Exception as error:errors.append(error)
   finally:finished.set()
  thread=threading.Thread(target=worker)
  with self.store.transaction():
   with self.assertRaises(PlatformError) as error:self.call('trilium_note_selection_select',args)
   self.assertEqual(error.exception.code,'ENTITY_REDIRECT_CONTEXT')
   thread.start();self.assertTrue(started.wait(2));self.assertFalse(finished.wait(.05))
  thread.join(5);self.assertFalse(thread.is_alive());self.assertEqual(errors,[]);self.assertEqual(values[0]['revision'],1)
