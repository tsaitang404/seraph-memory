"""Profile state and private content survive identity corrections unchanged."""
import json,unittest
from unittest.mock import patch
from seraph_platform import PlatformError,JobQueue
from seraph_platform.profiles import Profiles
from seraph_platform.profile_identity_retention import PROFILE_TABLES,profile_reference_contract
import test_entity_merge_core as fixtures

class ProfileRetentionTests(unittest.TestCase):
 def setUp(self):
  h=self.h=fixtures.CoreMergeTests();h.setUp();self.addCleanup(h.doCleanups)
  f=self.f=h.f;self.profiles=Profiles(f.store)
  f.store.set_grants(f.admin,f.agent.principal_id,f.scope,['read','write'])
  self.preset=self.profiles.create(f.admin,f.scope,name='Synthetic profile',description='',operation_id='profile-preset')['preset_id']
  self.shared=self.profiles.file_create(f.admin,f.scope,preset_id=self.preset,path='SOUL.md',category='identity',visibility='shared',content='Synthetic shared style',enabled=True,load_order=10,operation_id='profile-shared')['file_id']
  self.private=self.profiles.file_create(f.agent,f.scope,preset_id=self.preset,path='USER.md',category='user',visibility='private',content='SYNTHETIC_PRIVATE_PREFERENCE',enabled=True,load_order=20,operation_id='profile-private')['file_id']
  self.profiles.select(f.agent,f.scope,preset_id=self.preset,expected_revision=0,expected_preset_revision=3,reason='Synthetic selection',operation_id='profile-select')
  h.plan=h.preview()
 def snapshot(self):
  return {table:[tuple(r) for r in self.f.store.db.execute('SELECT * FROM '+table+' ORDER BY rowid')] for table in sorted(PROFILE_TABLES)}
 def test_native_profiles_do_not_block_merge_or_compensation_and_remain_identical(self):
  f=self.f;before=self.snapshot()
  with patch.object(Profiles,'_file',side_effect=AssertionError('Merge must not read profile content')):
   gate=self.h.preview()['scope_reference_contract'];self.assertTrue(gate['supported']);self.assertTrue(gate['profile_reference_contract']['supported'])
   self.h.apply();self.assertEqual(self.snapshot(),before)
   self.h.api._compensate_local(f.admin,f.scope,original_operation_id='core-merge',reason='Synthetic undo with profiles',operation_id='profile-undo')
  self.assertEqual(self.snapshot(),before)
  self.assertEqual(self.profiles.file_get(f.agent,f.scope,file_id=self.private)['content'],'SYNTHETIC_PRIVATE_PREFERENCE')
  with self.assertRaises(PlatformError):self.profiles.file_get(f.admin,f.scope,file_id=self.private)
 def test_preview_does_not_reveal_private_content_or_profile_ids(self):
  value=self.h.preview();encoded=json.dumps(value)
  for private in ('SYNTHETIC_PRIVATE_PREFERENCE',self.private,self.preset):self.assertNotIn(private,encoded)
  self.assertFalse(value['scope_reference_contract']['profile_reference_contract']['private_content_read'])
  self.assertFalse(value['execution_available'])
 def test_later_preference_edit_is_preserved_by_compensation(self):
  f=self.f;self.h.apply()
  self.profiles.file_edit(f.agent,f.scope,file_id=self.private,content='Synthetic later private preference',enabled=True,load_order=20,expected_revision=1,reason='Synthetic later preference edit',operation_id='profile-later-edit')
  other=self.profiles.create(f.agent,f.scope,name='Synthetic later profile',description='',operation_id='profile-later-preset')['preset_id']
  self.profiles.select(f.agent,f.scope,preset_id=other,expected_revision=1,expected_preset_revision=1,reason='Synthetic later switch',operation_id='profile-later-select')
  after=self.snapshot()
  self.h.api._compensate_local(f.admin,f.scope,original_operation_id='core-merge',reason='Synthetic preserve later preference',operation_id='profile-later-undo')
  self.assertEqual(self.snapshot(),after);self.assertEqual(self.profiles.file_get(f.agent,f.scope,file_id=self.private)['revision'],2)
 def test_new_profile_columns_require_review_before_identity_mutation(self):
  f=self.f;f.store.db.execute('ALTER TABLE profile_files ADD COLUMN unreviewed_entity_id TEXT')
  gate=self.h.preview()['scope_reference_contract'];self.assertFalse(gate['supported']);self.assertIn('PROFILE_REFERENCE_REVIEW_REQUIRED',gate['reason_codes'])
  before=self.snapshot()
  with self.assertRaises(PlatformError) as error:self.h.apply()
  self.assertEqual(error.exception.code,'MERGE_SCOPE_UNSUPPORTED');self.assertEqual(self.snapshot(),before)
 def test_profile_delivery_requests_are_not_implicitly_authorized_by_configuration_contract(self):
  f=self.f;job=JobQueue(f.store).enqueue(f.admin,f.scope,kind='synthetic.profile-delivery',dedupe_key='profile-delivery',payload={})
  f.store.db.execute("UPDATE jobs SET state='cancelled' WHERE id=?",(job['id'],))
  f.store.db.execute('INSERT INTO profile_delivery_requests VALUES (?,?,?,?,?,?,?,?)',
   (job['id'],f.scope,f.admin.principal_id,self.preset,'a'*64,'Synthetic delivery marker','synthetic-delivery-marker',f.store.clock()))
  gate=self.h.preview()['scope_reference_contract'];self.assertFalse(gate['supported'])
  self.assertIn('profile_delivery_requests',gate['unreviewed_tables'])
  with self.assertRaises(PlatformError) as error:self.h.apply()
  self.assertEqual(error.exception.code,'MERGE_SCOPE_UNSUPPORTED')
 def test_profile_schema_contract_requires_an_existing_snapshot(self):
  with self.assertRaises(PlatformError):profile_reference_contract(self.f.store)
