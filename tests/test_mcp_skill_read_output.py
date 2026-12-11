"""Skill wire packets retain immutable history and separate active publication from drafts."""
import copy,unittest
import test_mcp_knowledge_output as fixtures
import test_mcp_record_output as wire
from seraph_platform import PlatformError
from seraph_platform.skills import SkillRegistry
from seraph_platform.tool_outputs import validate,metadata

class SkillReadOutputTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.KnowledgeOutputTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f;self.skills=SkillRegistry(self.f.store)
 def draft(self,key='memory.extract',expected=0,instructions='保留决定🙂\n  Keep uncertainty.'):
  return self.skills.save_draft(self.f.owner,self.f.scope,key,purpose='extract',instructions=instructions,expected_revision=expected,reason='Synthetic',operation_id='skill-read-draft-'+key+str(expected))
 def publish(self,key='memory.extract'):
  return self.skills.publish(self.f.owner,self.f.scope,key,expected_revision=1,release_version='1.0.0',reason='Synthetic',operation_id='skill-read-publish-'+key)
 def invalid(self,name,value,args=None):
  with self.assertRaises(PlatformError) as error:validate(name,value,arguments=args)
  self.assertEqual(error.exception.code,'OUTPUT_CONTRACT_INVALID')
 def test_all_builtin_templates_have_zero_version_and_history_availability(self):
  before=self.f.store.db.total_changes
  for key in ('memory.adjust','memory.compress','memory.extract','memory.source-adjudicate','memory.source-review','memory.verify'):
   for protocol in ('2025-11-25','2025-03-26'):
    value=self.h.rpc('skill_get',dict(skill_id=key),version=protocol)
    self.assertEqual(value['revision'],0);self.assertEqual(value['state'],'builtin')
   history=self.h.rpc('skill_history',dict(skill_id=key));self.assertTrue(history['builtin_available']);self.assertEqual(history['items'],[])
  self.assertEqual(self.f.store.db.total_changes,before)
 def test_draft_active_release_and_historical_builtin_are_distinct(self):
  self.draft();self.publish();self.draft(expected=2,instructions='New unpublished instructions')
  before=self.f.store.db.total_changes
  active=self.h.rpc('skill_get',dict(skill_id='memory.extract'));draft=self.h.rpc('skill_get',dict(skill_id='memory.extract',published=False))
  old=self.h.rpc('skill_get',dict(skill_id='memory.extract',skill_revision=0))
  self.assertEqual((active['revision'],active['head_revision'],draft['revision'],old['revision']),(2,3,3,0))
  self.assertEqual(active['manifest']['instructions'],'保留决定🙂\n  Keep uncertainty.')
  self.assertEqual(draft['state'],'draft');self.assertIsNone(draft['release_version'])
  self.assertEqual(self.f.store.db.total_changes,before)
 def test_custom_draft_only_and_pagination_keep_exact_keys(self):
  self.draft('synthetic.extract')
  before=self.f.store.db.total_changes;seen=[];after=None
  while True:
   result=self.h.rpc('skill_list',dict(limit=1,**({'after':after} if after else {})))
   seen+=result['items']
   if not result['has_more']:break
   after=result['next_after']
  self.assertEqual([r['skill_id'] for r in seen],['memory.adjust','memory.compress','memory.extract','memory.source-adjudicate','memory.source-review','memory.verify','synthetic.extract'])
  row=seen[-1];self.assertEqual(row['state'],'draft_only');self.assertIsNone(row['published_revision']);self.assertIsNone(row['release_version'])
  self.assertEqual(self.f.store.db.total_changes,before)
 def test_history_uses_canonical_key_and_paginates_without_zero_as_stored_revision(self):
  self.draft();self.publish();self.draft(expected=2)
  first=self.h.rpc('skill_history',dict(skill_id=' memory.extract ',limit=2))
  self.assertEqual([r['revision'] for r in first['items']],[3,2]);self.assertEqual(first['next_before'],2)
  last=self.h.rpc('skill_history',dict(skill_id='memory.extract',limit=2,before_revision=2))
  self.assertEqual([r['revision'] for r in last['items']],[1]);self.assertIsNone(last['next_before'])
  self.assertEqual(self.h.rpc('skill_get',dict(skill_id=' memory.extract ',published=False))['revision'],3)
 def test_invalid_digest_state_revision_and_manifest_are_rejected(self):
  value=self.h.rpc('skill_get',dict(skill_id='memory.extract'))
  for changes in ({'content_digest':'0'*64},{'state':'published'},{'head_revision':-1},{'revision':1}):
   bad=copy.deepcopy(value);bad.update(changes);self.invalid('skill_get',bad)
  bad=copy.deepcopy(value);bad['manifest']['instructions']='Wrong builtin';self.invalid('skill_get',bad)
  self.invalid('skill_get',value,dict(skill_id='memory.verify'))
  self.draft();draft=self.h.rpc('skill_get',dict(skill_id='memory.extract',published=False))
  self.invalid('skill_get',draft,dict(skill_id='memory.extract'))
 def test_list_history_bad_metadata_and_safe_wire_error(self):
  listing=self.h.rpc('skill_list');bad=copy.deepcopy(listing);bad['items']*=2;self.invalid('skill_list',bad)
  bad=copy.deepcopy(listing);bad['next_after']='wrong';self.invalid('skill_list',bad)
  self.draft();history=self.h.rpc('skill_history',dict(skill_id='memory.extract'))
  bad=copy.deepcopy(history);bad['items'][0]['release_version']='1.0.0';self.invalid('skill_history',bad)
  bad=copy.deepcopy(history);bad['builtin_available']=False;self.invalid('skill_history',bad,dict(skill_id='memory.extract'))
  original,description=self.f.service.tools['skill_get']
  def broken(*a,**kw):
   result=original(*a,**kw);result['content_digest']='0'*64;return result
  self.f.service.tools['skill_get']=(broken,description)
  try:
   result=wire.RecordOutputTests.raw(self,'skill_get',dict(skill_id='memory.extract'))
   self.assertTrue(result['isError']);self.assertNotIn('structuredContent',result);self.assertEqual(result['content'][0]['text'],'OUTPUT_CONTRACT_INVALID')
  finally:self.f.service.tools['skill_get']=(original,description)
 def test_read_permission_and_descriptor_do_not_grant_execution(self):
  for key in ('skill_get','skill_list','skill_history'):self.assertTrue(metadata(key)['annotations']['readOnlyHint'])
  self.f.store.set_grants(self.f.owner,self.f.agent.principal_id,self.f.scope,[]);before=self.f.store.db.total_changes
  for key,args in (('skill_get',dict(skill_id='memory.extract')),('skill_list',{}),('skill_history',dict(skill_id='memory.extract'))):
   self.assertTrue(wire.RecordOutputTests.raw(self,key,args)['isError'])
  self.assertEqual(self.f.store.db.total_changes,before)
