"""Scoped profile configuration commits atomically without host delivery or private-file leaks."""
import unittest
import test_mcp_knowledge_output as fixtures
import test_mcp_record_output as wire
from seraph_platform.tool_outputs import metadata
from seraph_platform.core import encode

class ProfileWriteOutputTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.KnowledgeOutputTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f;self.p=self.f.service.profiles
 def rpc(self,name,args,**kw):return self.h.rpc(name,args,**kw)
 def preset(self,name='Synthetic profile',operation='profile-write-create'):
  return self.rpc('profile_preset_create',dict(name=name,description='',operation_id=operation))['preset_id']
 def file_args(self,preset,**kw):
  args=dict(preset_id=preset,path='USER.md',category='user',visibility='shared',content='用户偏好🙂\n  Preserve whitespace',enabled=True,load_order=20,operation_id='profile-write-file');args.update(kw);return args
 def snapshot(self):return list(self.f.store.db.iterdump())
 def test_preset_creation_replays_and_duplicate_name_is_not_another_preset(self):
  args=dict(name='Synthetic profile',description='Synthetic',operation_id='profile-write-create')
  first=self.rpc('profile_preset_create',args);self.assertEqual((first['revision'],first['copied_files']),(1,0))
  before=self.snapshot();self.assertEqual(self.rpc('profile_preset_create',args,version='2025-03-26'),first);self.assertEqual(self.snapshot(),before)
  result=wire.RecordOutputTests.raw(self,'profile_preset_create',dict(args,operation_id='profile-write-duplicate'));self.assertTrue(result['isError']);self.assertEqual(self.snapshot(),before)
 def test_preset_edit_keeps_original_id_history_and_old_receipt(self):
  key=self.preset();args=dict(preset_id=key,name='Renamed profile',description='New description',expected_revision=1,reason='Synthetic',operation_id='profile-write-edit')
  old=self.rpc('profile_preset_edit',args);self.assertEqual(old,dict(preset_id=key,revision=2))
  self.rpc('profile_preset_edit',dict(args,name='Latest name',expected_revision=2,operation_id='profile-write-next'))
  before=self.snapshot();self.assertEqual(self.rpc('profile_preset_edit',args),old);self.assertEqual(self.snapshot(),before)
  self.assertEqual(self.p.get(self.f.agent,self.f.scope,preset_id=key)['preset']['name'],'Latest name')
 def test_file_and_preset_versions_remain_independent_and_history_is_complete(self):
  key=self.preset();file=self.rpc('profile_file_create',self.file_args(key));self.assertEqual((file['revision'],file['preset_revision']),(1,2))
  self.rpc('profile_file_create',self.file_args(key,path='SOUL.md',category='identity',operation_id='profile-write-soul'))
  edited=self.rpc('profile_file_edit',dict(file_id=file['file_id'],content='Changed preferences',enabled=True,load_order=10,expected_revision=1,reason='Synthetic',operation_id='profile-write-file-edit'))
  self.assertEqual((edited['revision'],edited['preset_revision']),(2,4))
  old=self.rpc('profile_file_get',dict(file_id=file['file_id'],file_revision=1));self.assertEqual(old['content'],self.file_args(key)['content']);self.assertEqual(old['current_revision'],2)
 def test_switching_is_caller_local_and_does_not_enqueue_or_claim_host_delivery(self):
  first=self.preset();second=self.preset('Other profile','profile-write-other')
  self.p.select(self.f.owner,self.f.scope,preset_id=first,expected_revision=0,expected_preset_revision=1,reason='Owner selection',operation_id='profile-write-owner-select')
  args=dict(preset_id=first,expected_revision=0,expected_preset_revision=1,reason='Synthetic switch',operation_id='profile-write-select')
  old=self.rpc('profile_selection_set',args);self.assertFalse(old['host_files_changed'])
  current=self.rpc('profile_selection_set',dict(args,preset_id=second,expected_revision=1,operation_id='profile-write-switch'))
  self.assertEqual(current['revision'],2);self.assertEqual(self.p.selection(self.f.owner,self.f.scope)['preset_id'],first)
  before=self.snapshot();self.assertEqual(self.rpc('profile_selection_set',args),old);self.assertEqual(self.snapshot(),before)
  self.assertEqual(self.rpc('profile_selection_get',{})['preset_id'],second)
  self.assertEqual(self.f.store.db.execute('SELECT count(*) FROM jobs').fetchone()[0],0)
  self.assertEqual(self.f.store.db.execute('SELECT count(*) FROM profile_delivery_requests').fetchone()[0],0)
 def test_copy_preserves_only_caller_visible_files_with_independent_identities(self):
  key=self.preset();shared=self.rpc('profile_file_create',self.file_args(key))
  own=self.rpc('profile_file_create',self.file_args(key,path='PREF.md',visibility='private',operation_id='profile-write-private'))
  self.p.file_create(self.f.owner,self.f.scope,**self.file_args(key,path='SOUL.md',category='identity',visibility='private',content='Other principal private original',operation_id='profile-write-owner-private'))
  copy=self.rpc('profile_preset_create',dict(name='Copied profile',description='',copy_from=key,expected_copy_revision=4,operation_id='profile-write-copy'))
  self.assertEqual((copy['revision'],copy['copied_files']),(1,2))
  context=self.rpc('profile_context',dict(preset_id=copy['preset_id']));self.assertNotIn('Other principal private original',encode(context))
  self.assertEqual({f['copied_from']['file_id'] for f in context['files']},{shared['file_id'],own['file_id']})
  self.assertTrue(all(f['id']!=f['copied_from']['file_id'] for f in context['files']))
 def rollback(self,name,args):
  original,description=self.f.service.tools[name]
  key='file_id' if name in ('profile_file_create','profile_file_edit') else 'preset_id'
  self.f.service.tools[name]=(lambda *a,**kw:dict(original(*a,**kw),**{key:'typed-wrong-identity'}),description);before=self.snapshot()
  try:
   value=wire.RecordOutputTests.raw(self,name,args);self.assertTrue(value['isError']);self.assertNotIn('structuredContent',value)
   self.assertEqual(value['content'][0]['text'],'OUTPUT_CONTRACT_INVALID');self.assertEqual(self.snapshot(),before)
  finally:self.f.service.tools[name]=(original,description)
  value=self.rpc(name,args);before=self.snapshot();self.assertEqual(self.rpc(name,args,version='2025-03-26'),value);self.assertEqual(self.snapshot(),before);return value
 def test_all_five_bad_results_roll_back_histories_touches_selection_and_receipts(self):
  key=self.rollback('profile_preset_create',dict(name='Rollback profile',description='',operation_id='profile-write-rollback-create'))['preset_id']
  self.rollback('profile_preset_edit',dict(preset_id=key,name='Rollback renamed',description='',expected_revision=1,reason='Synthetic',operation_id='profile-write-rollback-edit'))
  file=self.rollback('profile_file_create',self.file_args(key))
  self.rollback('profile_file_edit',dict(file_id=file['file_id'],content='New text',enabled=False,load_order=30,expected_revision=1,reason='Synthetic',operation_id='profile-write-rollback-file'))
  self.rollback('profile_selection_set',dict(preset_id=key,expected_revision=0,expected_preset_revision=4,reason='Synthetic',operation_id='profile-write-rollback-select'))
 def test_write_only_create_preserves_native_authority_and_cannot_copy_without_read(self):
  key=self.preset();self.f.store.set_grants(self.f.owner,self.f.agent.principal_id,self.f.scope,['write'])
  result=self.rpc('profile_preset_create',dict(name='Write only profile',description='',operation_id='profile-write-only'))
  self.assertEqual(result['revision'],1)
  before=self.snapshot();value=wire.RecordOutputTests.raw(self,'profile_preset_create',dict(name='Unauthorized copy',description='',copy_from=key,expected_copy_revision=1,operation_id='profile-write-only-copy'))
  self.assertTrue(value['isError']);self.assertEqual(self.snapshot(),before)
 def test_stale_selection_and_private_file_edit_are_rejected_without_mutation(self):
  key=self.preset();self.p.file_create(self.f.owner,self.f.scope,**self.file_args(key,visibility='private',operation_id='profile-write-hidden'))
  before=self.snapshot();value=wire.RecordOutputTests.raw(self,'profile_selection_set',dict(preset_id=key,expected_revision=0,expected_preset_revision=1,reason='Synthetic',operation_id='profile-write-stale'))
  self.assertTrue(value['isError']);self.assertEqual(self.snapshot(),before)
  hidden=self.f.store.db.execute('SELECT id FROM profile_files WHERE preset_id=?',(key,)).fetchone()[0]
  value=wire.RecordOutputTests.raw(self,'profile_file_edit',dict(file_id=hidden,content='Forbidden edit',enabled=True,load_order=1,expected_revision=1,reason='Synthetic',operation_id='profile-write-forbidden'))
  self.assertTrue(value['isError']);self.assertEqual(self.snapshot(),before)
  for name in ('profile_preset_create','profile_preset_edit','profile_file_create','profile_file_edit','profile_selection_set'):
   self.assertFalse(metadata(name)['annotations']['readOnlyHint']);self.assertTrue(metadata(name)['annotations']['idempotentHint'])
