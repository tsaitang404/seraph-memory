"""Management reads preserve disabled and private configurations without changing active context."""
import copy,unittest
from dataclasses import replace
from unittest.mock import patch
import test_mcp_profile_output as fixtures
import test_mcp_record_output as wire
from seraph_platform import PlatformError
from seraph_platform.tool_outputs import validate,metadata
from seraph_platform.core import encode

class ProfileManagementOutputTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.ProfileOutputTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f;self.p=self.h.p
 def rpc(self,name,args=None,**kw):return self.h.h.rpc(name,args,**kw)
 def invalid(self,name,value,args=None):
  with self.assertRaises(PlatformError) as error:validate(name,value,arguments=args)
  self.assertEqual(error.exception.code,'OUTPUT_CONTRACT_INVALID')
 def test_profile_list_pages_are_stable_scope_bound_and_readonly(self):
  keys=[self.h.preset('Profile '+str(i),'profile-management-'+str(i)) for i in range(3)]
  before=self.f.store.db.total_changes;after='';seen=[]
  while True:
   value=self.rpc('profile_preset_list',dict(after=after,limit=1));seen.extend(r['preset_id'] for r in value['items'])
   if value['next_after'] is None:break
   after=value['next_after']
  self.assertEqual(seen,sorted(keys));self.assertEqual(self.f.store.db.total_changes,before)
  empty=self.rpc('profile_preset_list',dict(after=max(keys)));self.assertEqual(empty,dict(items=[],next_after=None))
 def test_management_keeps_disabled_private_override_while_context_omits_it(self):
  key=self.h.preset();shared=self.h.file(key)
  private=self.h.file(key,visibility='private',enabled=False,operation_id='profile-management-private')
  before=self.f.store.db.total_changes
  value=self.rpc('profile_preset_get',dict(preset_id=key));self.assertEqual({f['id'] for f in value['files']},{shared,private})
  self.assertFalse(next(f for f in value['files'] if f['id']==private)['enabled'])
  self.assertEqual(self.rpc('profile_context',dict(preset_id=key))['files'],[])
  self.assertEqual(self.f.store.db.total_changes,before)
  self.assertEqual(self.rpc('profile_preset_get',dict(preset_id=key),version='2025-03-26'),value)
 def test_other_principal_private_file_is_absent_from_full_management(self):
  key=self.h.preset();self.h.file(key,session=self.f.owner,path='SOUL.md',category='identity',visibility='private',content='Other principal private content',operation_id='profile-management-owner')
  own=self.h.file(key,visibility='private',operation_id='profile-management-own')
  value=self.rpc('profile_preset_get',dict(preset_id=key));self.assertEqual([f['id'] for f in value['files']],[own])
  self.assertNotIn('Other principal private content',encode(value))
 def test_file_history_keeps_native_integer_flags_and_exact_revision_pages(self):
  preset=self.h.preset();key=self.h.file(preset)
  for expected,enabled in ((1,False),(2,True)):
   self.p.file_edit(self.f.agent,self.f.scope,file_id=key,content='Version '+str(expected+1),enabled=enabled,load_order=expected,expected_revision=expected,reason='Synthetic history',operation_id='profile-management-edit-'+str(expected))
  before=self.f.store.db.total_changes
  first=self.rpc('profile_file_history',dict(file_id=key,limit=2));self.assertEqual([r['revision'] for r in first['items']],[3,2]);self.assertEqual(first['next_before'],2)
  self.assertEqual([r['enabled'] for r in first['items']],[1,0]);self.assertTrue(all(type(r['enabled']) is int for r in first['items']))
  last=self.rpc('profile_file_history',dict(file_id=key,limit=2,before_revision=2));self.assertEqual([r['revision'] for r in last['items']],[1]);self.assertIsNone(last['next_before'])
  self.assertEqual(self.f.store.db.total_changes,before)
  bad=copy.deepcopy(first);bad['items'][0]['enabled']=True;self.invalid('profile_file_history',bad)
 def test_scope_cursor_identity_and_file_revision_inconsistencies_are_rejected(self):
  preset=self.h.preset();self.h.file(preset)
  listing=self.rpc('profile_preset_list');bad=copy.deepcopy(listing);bad['next_after']='wrong';self.invalid('profile_preset_list',bad)
  bad=copy.deepcopy(listing);bad['items'][0]['name_key']='wrong';self.invalid('profile_preset_list',bad)
  value=self.rpc('profile_preset_get',dict(preset_id=preset))
  bad=copy.deepcopy(value);bad['files'][0]['current_revision']=2;self.invalid('profile_preset_get',bad)
  bad=copy.deepcopy(value);bad['files']*=2;self.invalid('profile_preset_get',bad)
  self.invalid('profile_preset_get',value,dict(scope_id='wrong',preset_id=preset))
 def test_management_wire_failure_never_returns_partial_private_context(self):
  preset=self.h.preset();self.h.file(preset)
  original,description=self.f.service.tools['profile_preset_get']
  def broken(*a,**kw):
   result=original(*a,**kw);result['files'][0]['preset_id']='wrong';return result
  self.f.service.tools['profile_preset_get']=(broken,description)
  try:
   value=wire.RecordOutputTests.raw(self,'profile_preset_get',dict(preset_id=preset));self.assertTrue(value['isError']);self.assertNotIn('structuredContent',value)
   self.assertEqual(value['content'][0]['text'],'OUTPUT_CONTRACT_INVALID')
  finally:self.f.service.tools['profile_preset_get']=(original,description)
 def test_private_history_remains_unavailable_to_other_scope_admin_and_revoked_reader(self):
  preset=self.h.preset();key=self.h.file(preset,visibility='private')
  owner=tuple(replace(c,principal_id=self.f.owner.principal_id) for c in self.f.service.credentials)
  before=self.f.store.db.total_changes
  with patch.object(self.f.service,'credentials',owner):
   result=wire.RecordOutputTests.raw(self,'profile_file_history',dict(file_id=key));self.assertTrue(result['isError']);self.assertEqual(result['content'][0]['text'],'NOT_FOUND')
  self.assertEqual(self.f.store.db.total_changes,before)
  self.f.store.set_grants(self.f.owner,self.f.agent.principal_id,self.f.scope,[]);before=self.f.store.db.total_changes
  for name,args in (('profile_preset_list',{}),('profile_preset_get',dict(preset_id=preset)),('profile_file_history',dict(file_id=key))):
   self.assertTrue(wire.RecordOutputTests.raw(self,name,args)['isError']);self.assertTrue(metadata(name)['annotations']['readOnlyHint'])
  self.assertEqual(self.f.store.db.total_changes,before)
