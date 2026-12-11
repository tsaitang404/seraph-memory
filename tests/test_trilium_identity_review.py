"""Read-only review of existing frozen mappings, never remote note creation."""
import json,unittest
from unittest.mock import patch
from seraph_platform import PlatformError
from seraph_platform.trilium_identity_review import TriliumIdentityReview
from seraph_platform.core import request_authority
import test_entity_merge_imports as fixtures

class IdentityReviewTests(unittest.TestCase):
 def setUp(self):
  f=self.f=fixtures.ImportedMergeTests();f.setUp();self.addCleanup(f.doCleanups)
  self.store=f.store;self.scope=f.f.scope;self.session=f.f.admin
  self.sync,self.document,self.mapping=f.bind_sync_note(0);f.plan=f.preview();f.apply()
  self.api=TriliumIdentityReview(self.store)
 def preview(self):return self.api.preview(self.session,self.scope,mapping_id=self.mapping,expected_revision=1)
 def test_complete_local_review_keeps_mapping_id_and_never_calls_or_rebinds(self):
  before=self.store.db.total_changes;result=self.preview()
  self.assertEqual(result['mapping']['id'],self.mapping);self.assertEqual(result['mapping']['entity_id'],self.f.ids[0]);self.assertEqual(result['canonical_entity_id'],self.f.ids[1])
  self.assertEqual(result['proposed_operation'],'rebind_existing_mapping');self.assertTrue(result['execution_available']);self.assertFalse(result['new_notes_required']);self.assertFalse(result['remote_observation_performed'])
  self.assertEqual(result['blockers'],[]);self.assertTrue(result['mapping_reconciliation_implemented']);self.assertTrue(result['automatic_sync_resume_available']);self.assertEqual(before,self.store.db.total_changes)
  self.assertNotIn('Synthetic host note',json.dumps(result));self.assertNotIn('Synthetic manual',json.dumps(result));self.assertEqual(self.sync.get(self.session,self.scope,mapping_id=self.mapping)['baseline'],self.document)
 def test_accepted_old_endpoint_is_not_silently_transferred_to_canonical_note(self):
  # Accept the immutable original version explicitly for this review test.
  relation=self.f.resolve('relation',8)['targets'][0]['id'];current=self.store.get_assertion(self.session,self.scope,relation)['revision']
  self.store.accept(self.session,self.scope,relation,assertion_revision=1,expected_assertion_revision=current,expected_acceptance_revision=0,reason='Synthetic original-version decision',operation_id='accept-original-endpoint')
  result=self.preview();self.assertIn('ACCEPTED_ENDPOINT_REVIEW_REQUIRED',result['blockers']);ref=result['accepted_endpoint_reviews'][0]
  self.assertEqual(ref['assertion_id'],relation);self.assertEqual(ref['assertion_revision'],1);self.assertEqual(ref['endpoints']['subject_id']['original_id'],self.f.ids[0]);self.assertEqual(ref['endpoints']['subject_id']['canonical_id'],self.f.ids[1])
 def test_competing_notes_are_not_automatically_selected(self):
  # A pre-existing second binding is a review conflict, never a deletion choice.
  self.f.undo();self.f.bind_sync_note(1)
  from seraph_platform.entity_redirects import EntityRedirects
  with self.store.transaction():EntityRedirects(self.store)._append_in_transaction(self.session,self.scope,source_id=self.f.ids[0],target_id=self.f.ids[1],state='active',expected_redirect_revision=2,expected_source_revision=1,expected_target_revision=1,reason='Synthetic restored component',operation_id='review-two-notes')
  result=self.preview();self.assertIn('MULTIPLE_NOTES_REQUIRE_SELECTION',result['blockers']);self.assertEqual(len(result['note_bindings']),2)
 def test_full_inventory_budget_never_returns_partial_review(self):
  with patch.object(self.api,'MAX_MAPPINGS',0):
   with self.assertRaises(PlatformError) as error:self.preview()
   self.assertEqual(error.exception.code,'TRILIUM_IDENTITY_REVIEW_LIMIT')
 def test_wrong_revision_scope_and_read_delegation_do_not_authorize_review(self):
  with self.assertRaises(PlatformError) as error:self.api.preview(self.session,self.scope,mapping_id=self.mapping,expected_revision=2)
  self.assertEqual(error.exception.code,'REVISION_CONFLICT')
  with request_authority([self.scope],['read']),self.assertRaises(PlatformError) as error:self.preview()
  self.assertEqual(error.exception.code,'INSUFFICIENT_SCOPE')
  with self.assertRaises(PlatformError):self.api.preview(self.session,self.f.f.private,mapping_id=self.mapping,expected_revision=1)
 def test_native_context_is_readonly_and_digest_changes_when_identity_changes(self):
  first=self.preview();self.f.undo();second=self.preview()
  self.assertNotEqual(first['plan_digest'],second['plan_digest']);self.assertIn('IDENTITY_REVIEW_NOT_REQUIRED',second['blockers'])
  with self.store.transaction(),self.assertRaises(PlatformError) as error:self.preview()
  self.assertEqual(error.exception.code,'ENTITY_REDIRECT_CONTEXT')
 def test_service_exposes_readonly_tool_with_exact_mapping_revision(self):
  from seraph_platform.service import ToolService
  service=ToolService(self.store,[]);method,description=service.tools['trilium_identity_review_preview']
  self.assertIn('read-only',description);self.assertTrue(method(self.session,self.scope,mapping_id=self.mapping,expected_revision=1)['execution_available'])

 def test_authenticated_http_descriptor_and_response_keep_readonly_boundary(self):
  import hashlib,threading
  from seraph_platform.service import Credential,ToolService,local_server
  from seraph_platform.client import PlatformClient,ClientError
  token='synthetic-identity-review-only-token';readonly='synthetic-identity-review-read-token'
  credentials=[Credential(hashlib.sha256(value.encode()).hexdigest(),self.session.principal_id,frozenset({self.scope}),self.store.clock()+900,permissions=frozenset(rights)) for value,rights in ((token,['read','admin']),(readonly,['read']))]
  server=local_server(ToolService(self.store,credentials));thread=threading.Thread(target=server.serve_forever,kwargs={'poll_interval':.01},daemon=True);thread.start()
  try:
   endpoint='http://127.0.0.1:'+str(server.server_port)
   client=PlatformClient(endpoint,self.scope,'secret://synthetic-review',lambda _:token)
   schema=next(tool['inputSchema'] for tool in client.tools()['tools'] if tool['name']=='trilium_identity_review_preview')
   self.assertEqual(schema['properties']['mapping_id']['type'],'string');self.assertEqual(schema['properties']['expected_revision']['type'],'integer')
   self.assertEqual(schema['properties']['expected_revision']['minimum'],1)
   before=self.store.db.total_changes;result=client.call('trilium_identity_review_preview',{'mapping_id':self.mapping,'expected_revision':1})
   self.assertEqual(result['mapping']['id'],self.mapping);self.assertTrue(result['execution_available']);self.assertEqual(before,self.store.db.total_changes)
   denied=PlatformClient(endpoint,self.scope,'secret://synthetic-denied',lambda _:readonly)
   with self.assertRaises(ClientError):denied.call('trilium_identity_review_preview',{'mapping_id':self.mapping,'expected_revision':1})
  finally:server.shutdown();thread.join();server.server_close()
