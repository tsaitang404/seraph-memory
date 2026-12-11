"""Scoped review metadata, exact target pickers and native receipt recovery."""
import json,unittest
from seraph_platform import PlatformError
from seraph_platform.core import digest,request_authority
from seraph_platform.quarantine_views import QuarantineViews
from seraph_platform.migration_quarantine import MigrationQuarantine
from seraph_platform.service import ToolService
import test_quarantine_resolution as fixtures


class QuarantineViewTests(unittest.TestCase):
 def setUp(self):
  h=self.h=fixtures.QuarantineResolutionTests();h.setUp();self.addCleanup(h.doCleanups)
  self.store=h.store;self.session=h.owner;self.scope=h.scope;self.q=h.q;self.api=QuarantineViews(self.store)
 def get(self,**kw):return self.q.get(self.session,self.scope,instance_id='fixture',review_id='note:unbound',**kw)
 def test_inventory_and_targets_are_read_only_scoped_and_do_not_infer_identity(self):
  before=self.store.db.total_changes;page=self.api.inventory(self.session,self.scope);self.assertEqual(page['instance_id'],'fixture');self.assertEqual(page['total'],1)
  target=self.api.targets(self.session,self.scope,instance_id='fixture')['items'][0];self.assertEqual(target['legacy_entity_id'],'1');self.assertTrue(target['eligible']);self.assertEqual(target['name'],'Service')
  self.assertEqual(self.store.db.total_changes,before)
  for callback in (lambda:self.api.inventory(self.session,self.scope,after='other'),lambda:self.api.targets(self.session,self.scope,instance_id='fixture',after='other')):
   with self.assertRaises(PlatformError) as error:callback()
   self.assertEqual(error.exception.code,'INPUT_INVALID')
 def test_explicit_evidence_is_complete_and_defaults_do_not_return_record(self):
  before=self.store.db.total_changes;small=self.get();self.assertNotIn('ledger_record',small);full=self.get(include_record=True)
  self.assertEqual(full['ledger_record'],self.h.f.note);self.assertEqual(full['expected_record_digest'],small['expected_record_digest']);self.assertIsNone(full['resolution_status']);self.assertEqual(self.store.db.total_changes,before)
  with self.assertRaises(PlatformError):self.get(include_record=1)
 def test_resolved_status_is_original_native_receipt_and_matches_exact_input_digest(self):
  result=self.h.resolve();after=self.store.db.total_changes;status=self.get()['resolution_status'];self.assertEqual(status['receipt'],result);self.assertTrue(status['current_head_matches']);self.assertTrue(status['current_source_matches'])
  args=self.h.args();args.pop('operation_id');self.assertEqual(status['operation_input_digest'],digest(dict(kind='migration.quarantine.resolve',scope_id=self.scope,payload=dict(args,allow_create=False))))
  self.assertEqual(self.store.db.total_changes,after)
 def test_later_source_is_historical_not_a_current_release_receipt(self):
  self.h.resolve();source=self.store.db.execute('SELECT system,external_id FROM sources WHERE id=?',(self.h.source,)).fetchone()
  self.store.record_source(self.session,self.scope,system=source['system'],external_id=source['external_id'],content='Later source',expected_revision=1,operation_id='later-source')
  status=self.get()['resolution_status'];self.assertFalse(status['current_source_matches']);self.assertEqual(status['source_revision'],1);self.assertTrue(status['historical_receipt_only'])
 def test_missing_or_damaged_parent_receipt_is_not_silently_treated_as_reviewed(self):
  self.h.resolve();self.store.db.execute('DROP TRIGGER immutable_operations_delete');self.store.db.execute("DELETE FROM operations WHERE operation_id='resolve'")
  with self.assertRaises(PlatformError) as error:self.get()
  self.assertEqual(error.exception.code,'MAPPING_INTEGRITY')
 def test_no_import_is_explicit_and_cannot_reuse_foreign_cursor(self):
  scope=self.store.create_scope(self.session,'Synthetic empty');page=self.api.inventory(self.session,scope);self.assertEqual(page['items'],[]);self.assertIsNone(page['instance_id'])
  with self.assertRaises(PlatformError):self.api.inventory(self.session,scope,after='note:unbound')
 def test_independent_registration_receipt_is_verified_without_creating_another_entity(self):
  import test_note_registration as registration
  f=registration.RegistrationTests();f.setUp();self.addCleanup(f.doCleanups);q=MigrationQuarantine(f.store)
  q.apply(f.session,f.batch,f.report,reviewer='User',reason='Defer',evidence_ref='user:policy',operation_id='hold')
  held=q.get(f.session,f.scope,instance_id='fixture',review_id='note:asset-note');q.resolve(f.session,f.scope,instance_id='fixture',review_id='note:asset-note',report=f.report,document=f.doc,expected_record_digest=held['expected_record_digest'],expected_hold_operation_id='hold',reviewed_source_revision=1,operation_id='register-from-hold',allow_create=True)
  changes=f.store.db.total_changes;current=q.get(f.session,f.scope,instance_id='fixture',review_id='note:asset-note');self.assertEqual(current['resolution_status']['receipt']['disposition'],'independent_entity');self.assertEqual(f.store.db.total_changes,changes)
 def test_service_boolean_and_admin_read_ceiling_are_preserved(self):
  service=ToolService(self.store,[]);descriptors={r['name']:r for r in service.descriptors()}
  self.assertEqual(descriptors['migration_quarantine_get']['inputSchema']['properties']['include_record']['type'],'boolean')
  with request_authority([self.scope],{'read'}),self.assertRaises(PlatformError) as error:self.api.inventory(self.session,self.scope)
  self.assertEqual(error.exception.code,'INSUFFICIENT_SCOPE')
 def test_oversize_or_corrupt_ledger_is_refused_before_any_partial_evidence(self):
  self.store.db.execute("UPDATE import_items SET record_json=? WHERE kind='note'",(' '*900001,))
  with self.assertRaises(PlatformError) as error:self.get(include_record=True)
  self.assertEqual(error.exception.code,'QUARANTINE_VIEW_LIMIT')
  self.store.db.execute("UPDATE import_items SET record_json='{' WHERE kind='note'")
  with self.assertRaises(PlatformError) as error:self.get()
  self.assertEqual(error.exception.code,'DECISION_EVIDENCE')
 def test_redirected_legacy_target_is_visible_but_not_implicitly_replaced(self):
  from seraph_platform.entity_redirects import EntityRedirects
  original=self.api.targets(self.session,self.scope,instance_id='fixture')['items'][0]['entity_id']
  target=self.store.create_entity(self.session,self.scope,namespace='synthetic',external_key='other',type_key='service',name='Other existing service',operation_id='other')['entity_id']
  with self.store.transaction():EntityRedirects(self.store)._append_in_transaction(self.session,self.scope,source_id=original,target_id=target,state='active',expected_redirect_revision=0,expected_source_revision=1,expected_target_revision=1,reason='Synthetic redirected target',operation_id='redirect')
  before=self.store.db.total_changes;row=self.api.targets(self.session,self.scope,instance_id='fixture')['items'][0]
  self.assertEqual(row['entity_id'],original);self.assertEqual(row['canonical_id'],target);self.assertFalse(row['eligible']);self.assertEqual(self.store.db.total_changes,before)
 def test_oversize_original_resolution_receipt_does_not_become_unverified_status(self):
  self.h.resolve();self.store.db.execute('DROP TRIGGER immutable_operations_update');self.store.db.execute("UPDATE operations SET result_json=? WHERE operation_id='resolve'",(' '*65537,))
  with self.assertRaises(PlatformError) as error:self.get()
  self.assertEqual(error.exception.code,'QUARANTINE_VIEW_LIMIT')
