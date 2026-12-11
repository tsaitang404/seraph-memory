"""Initial-note browsing is local, bounded and reuses existing native plans."""
import json
import hashlib
import threading
import unittest
from unittest.mock import patch
from seraph_platform import PlatformError
from seraph_platform.core import request_authority
from seraph_platform.trilium_note_inventory import TriliumNoteInventory
from seraph_platform.trilium_connector import TriliumConnector
import test_trilium_adoption as fixtures


class NoteInventoryTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.AdoptionTests();self.h.setUp();self.addCleanup(self.h.doCleanups)
  self.store=self.h.store;self.session=self.h.session;self.scope=self.h.scope;self.api=TriliumNoteInventory(self.store)
 def page(self,**kwargs):return self.api.list(self.session,self.scope,**kwargs)
 def test_inventory_returns_local_title_and_identity_without_observation_or_body(self):
  before=self.store.db.total_changes;calls=len(self.h.remote.calls);page=self.page();row=page['items'][0]
  self.assertEqual(row['note_id'],'unbound');self.assertEqual(row['title'],'Service');self.assertEqual(row['entity_id'],self.h.entity);self.assertEqual(row['state'],'available')
  self.assertFalse(page['remote_observation_performed']);self.assertEqual(self.store.db.total_changes,before);self.assertEqual(calls,len(self.h.remote.calls))
  self.assertNotIn('Evidence',json.dumps(page));self.assertNotIn('metadata_json',json.dumps(page))
 def test_existing_stage_attempt_cancel_and_confirm_are_metadata_only(self):
  staged=self.h.stage();key=staged['adoption_id'];page=self.page()
  self.assertEqual(page['items'][0]['state'],'existing_plan');self.assertEqual(page['items'][0]['existing_adoption']['adoption_id'],key)
  before=len(self.h.remote.calls);state=self.h.host.status(self.session,self.scope,adoption_id=key)
  self.assertEqual(state['state'],'staged');self.assertEqual(before,len(self.h.remote.calls))
  for hidden in ('expected_content','target_content','configuration_json','credential_ref',self.h.raw):self.assertNotIn(hidden,json.dumps(state))
  self.h.host.cancel(self.session,self.scope,adoption_id=key,expected_content_digest=state['content_digest'],reason='Synthetic cancellation',operation_id='inventory-cancel')
  self.assertEqual(self.h.host.status(self.session,self.scope,adoption_id=key)['state'],'cancelled');self.assertEqual(self.page()['items'][0]['state'],'available')
  next_plan=self.h.stage(operation_id='inventory-new-stage');self.h.send(next_plan['adoption_id'])
  self.assertEqual(self.h.host.status(self.session,self.scope,adoption_id=next_plan['adoption_id'])['state'],'confirmed')
  mapped=self.page()['items'][0];self.assertEqual(mapped['state'],'mapped');self.assertEqual(len(mapped['existing_mappings']),1)
 def test_unknown_delivery_is_recoverable_and_not_presented_as_new_adoption(self):
  staged=self.h.stage()
  with patch.object(TriliumConnector,'compare_replace',side_effect=RuntimeError('Synthetic unknown outcome')),self.assertRaises(RuntimeError):self.h.send(staged['adoption_id'])
  self.assertEqual(self.h.host.status(self.session,self.scope,adoption_id=staged['adoption_id'])['state'],'attempted')
  self.assertEqual(self.page()['items'][0]['existing_adoption']['adoption_id'],staged['adoption_id']);self.assertEqual(self.h.changed,0)
 def test_pagination_cursor_is_scoped_and_titles_do_not_approve_unknown_bindings(self):
  with self.store.transaction():
   for note in ('zzFirst','zzSecond'):self.store.db.execute('INSERT INTO trilium_notes VALUES (?,?,?,NULL,?)',(self.h.f.batch,note,self.scope,json.dumps({'variants':[{'title':'Untrusted title','content':'Private synthetic HTML'}]})))
  first=self.page(limit=1);self.assertTrue(first['has_more']);second=self.page(limit=1,after=first['next_after']);third=self.page(limit=1,after=second['next_after'])
  self.assertEqual([p['items'][0]['note_id'] for p in (first,second,third)],['unbound','zzFirst','zzSecond']);self.assertFalse(third['has_more'])
  self.assertEqual(second['items'][0]['state'],'needs_review');self.assertIsNone(second['items'][0]['entity_id'])
  self.assertNotIn('Private synthetic HTML',json.dumps(second))
  for kwargs in ({'after':'missing'},{'limit':True},{'limit':0},{'limit':101}):
   with self.assertRaises(PlatformError):self.page(**kwargs)
 def test_large_or_malformed_private_metadata_is_not_loaded_as_title_or_body(self):
  for metadata in ('not-json',json.dumps({'variants':[{'title':'Do not parse large private variants','content':'x'*70000}]})):
   self.store.db.execute('UPDATE trilium_notes SET metadata_json=? WHERE note_id=?',(metadata,'unbound'))
   row=self.page()['items'][0];self.assertEqual(row['title'],'unbound');self.assertEqual(row['state'],'available');self.assertLess(len(json.dumps(row)),2000)
 def test_read_ceiling_scope_and_status_archive_limits_are_enforced(self):
  with request_authority([self.scope],['read']),self.assertRaises(PlatformError):self.page()
  other=self.store.create_scope(self.session,'Other inventory');self.assertEqual(self.api.list(self.session,other)['items'],[])
  staged=self.h.stage()
  with self.assertRaises(PlatformError):self.h.host.status(self.session,other,adoption_id=staged['adoption_id'])
 def test_network_commands_refuse_a_caller_transaction_before_any_observation(self):
  staged=self.h.stage();before=len(self.h.remote.calls)
  methods=(lambda:self.h.stage(operation_id='nested-stage'),lambda:self.h.send(staged['adoption_id']),lambda:self.h.host.confirm(self.session,self.scope,adoption_id=staged['adoption_id'],operation_id='nested-confirm'))
  for method in methods:
   with self.store.transaction(),self.assertRaises(PlatformError) as error:method()
   self.assertEqual(error.exception.code,'TRILIUM_ADOPTION_CONTEXT')
  self.assertEqual(len(self.h.remote.calls),before);self.assertEqual(self.h.changed,0)
 def test_http_metadata_read_uses_read_admin_ceiling_without_host_network_gate(self):
  from seraph_platform.service import ToolService,Credential,local_server
  from seraph_platform.client import PlatformClient,ClientError
  staged=self.h.stage();token='synthetic-read-admin-note-inventory-token-0123456789'
  credential=Credential(hashlib.sha256(token.encode()).hexdigest(),self.session.principal_id,frozenset({self.scope}),self.store.clock()+900,permissions=frozenset({'read','admin'}))
  service=ToolService(self.store,[credential]);server=local_server(service);thread=threading.Thread(target=server.serve_forever,kwargs={'poll_interval':.01},daemon=True);thread.start()
  try:
   client=PlatformClient('http://127.0.0.1:'+str(server.server_port),self.scope,'secret://synthetic-inventory',lambda _:token);before=self.store.db.total_changes;calls=len(self.h.remote.calls)
   page=client.call('trilium_note_inventory',dict(limit=1));status=client.call('trilium_adoption_status',dict(adoption_id=staged['adoption_id']))
   self.assertEqual(page['items'][0]['existing_adoption']['adoption_id'],status['adoption_id']);self.assertEqual(status['state'],'staged')
   self.assertEqual(before,self.store.db.total_changes);self.assertEqual(calls,len(self.h.remote.calls));self.assertNotIn('expected_content',json.dumps(status))
   with self.assertRaises(ClientError):client.call('trilium_adoption_cancel',dict(adoption_id=staged['adoption_id'],expected_content_digest=status['content_digest'],reason='Synthetic forbidden read-only cancellation',operation_id='must-not-cancel'))
   self.assertEqual(self.h.host.status(self.session,self.scope,adoption_id=staged['adoption_id'])['state'],'staged')
  finally:server.shutdown();thread.join();server.server_close()
