"""Tag heads bind generation separately from entity revisions and retain history."""
import unittest,json,copy
from unittest.mock import patch
import test_adjustment_tasks as fixtures
from seraph_platform import PlatformError
from seraph_platform.knowledge_views import KnowledgeViews
from seraph_platform.adjustment_views import AdjustmentViews
from seraph_platform.adjustment_tasks import inputs_current,versions,SCHEMA
from seraph_platform.core import digest,encode
from seraph_platform.skills import SkillRegistry,CONTRACTS
from seraph_platform.adjustment_skills import resolve
from seraph_platform.tool_outputs import validate

class AdjustmentTagBindingTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.AdjustmentTaskTests();self.h.setUp();self.addCleanup(self.h.doCleanups);self.f=self.h.f;self.tags=KnowledgeViews(self.f.store);self.views=AdjustmentViews(self.f.store);self.entity=self.h.h.entity
 def set(self,tags,expected=0):return self.tags.tags_set(self.f.agent,self.f.scope,entity_id=self.entity,tags=tags,expected_revision=expected,reason='Synthetic independent tag change',operation_id='tag-binding-'+str(expected))
 def test_current_tags_are_visible_and_pinned_to_their_source_revision(self):
  self.set(['production']);job=self.h.enqueue();head=job['payload']['tag_heads'][0]
  self.assertEqual(job['payload']['schema'],SCHEMA);self.assertEqual(head['revision'],1);self.assertEqual(head['content_digest'],digest(['production']));self.assertIn(dict(type='source',id=head['source_id'],revision=1),job['input_versions'])
  self.assertEqual(self.h.process()['state'],'succeeded');self.assertEqual(self.h.h.calls[0]['targets'][0]['fields']['tags'],['production']);self.assertEqual(self.h.h.calls[0]['schema'],'seraph.adjustment-context/3')
 def test_absence_is_not_missing_input_and_first_assignment_supersedes_generation(self):
  job=self.h.enqueue();self.assertEqual(job['payload']['tag_heads'],[dict(entity_id=self.entity,source_id=None,revision=0,content_digest=digest([]))]);self.set(['production'])
  self.assertEqual(self.h.process(),{'state':'idle'});self.assertEqual(self.h.api.get(self.f.agent,self.f.scope,job['id'])['state'],'superseded');self.assertEqual(self.h.h.calls,[])
 def test_concurrent_tag_edit_without_entity_revision_rejects_model_result(self):
  self.set(['host']);self.h.enqueue();self.h.h.hook=lambda:self.set(['host','human'],1)
  self.assertEqual(self.h.process()['state'],'superseded');self.assertEqual(self.f.store.get_entity(self.f.agent,self.f.scope,self.entity)['current_revision'],1);self.assertEqual(self.tags.tags_get(self.f.agent,self.f.scope,entity_id=self.entity)['revision'],2)
 def test_original_tag_snapshot_stays_readable_after_later_assignment(self):
  job=self.h.enqueue();self.h.process();saved=self.views.get(self.f.agent,self.f.scope,job['id'])['plan'];self.set(['human'])
  value=self.views.get(self.f.agent,self.f.scope,job['id']);self.assertEqual(value['plan_state'],'available');self.assertEqual(value['current_inputs']['state'],'stale');self.assertEqual(value['plan'],saved)
 def test_positive_tag_history_and_incomplete_or_forged_heads(self):
  self.set(['host']);job=self.h.enqueue();self.h.process();self.set(['human'],1)
  self.assertEqual(self.views.get(self.f.agent,self.f.scope,job['id'])['plan_state'],'available')
  for change in ([],[dict(job['payload']['tag_heads'][0],revision=True)],[dict(job['payload']['tag_heads'][0],content_digest='0'*64)]):
   payload=dict(job['payload'],tag_heads=change)
   self.assertFalse(inputs_current(self.f.store,self.f.scope,payload,versions(payload,self.f.scope)))
 def test_native_add_tags_proposal_can_only_use_loaded_existing_metadata(self):
  self.set(['host']);outer=self
  class Language:
   def language(self,config,*,instructions,content):
    context=json.loads(content);target=context['targets'][0];outer.assertEqual(target['fields']['tags'],['host'])
    return encode(dict(schema='seraph.adjustment-proposal/1',changes=[dict(target={k:target[k] for k in ('kind','id','revision')},patch={'add_tags':['host','production']},evidence_ids=[context['evidence'][0]['id']],reason='Synthetic tag classification proposal',confidence=.99)]))
  from seraph_platform.adjustment_tasks import AdjustmentTasks
  tasks=AdjustmentTasks(self.f.store,transport=Language());job=tasks.enqueue(self.f.agent,self.f.scope,**self.h.args());done=tasks.run_one(self.f.agent,self.f.scope)
  self.assertEqual(done['state'],'succeeded');self.assertEqual(done['result']['proposal']['changes'][0]['patch'],{'add_tags':['production']});self.assertEqual(self.tags.tags_get(self.f.agent,self.f.scope,entity_id=self.entity)['tags'],['host'])
 def test_legacy_published_skill_is_readable_but_not_silently_upgraded_or_executed(self):
  f=self.f;registry=SkillRegistry(f.store);args=dict(purpose='adjust',instructions='Historical context guidance',expected_revision=0,reason='Synthetic old context',operation_id='old-context-draft')
  with patch.dict(CONTRACTS,adjust=('seraph.adjustment-context/1','seraph.adjustment-proposal/1')):
   draft=registry.save_draft(f.admin,f.scope,'team.adjust',**args);published=registry.publish(f.admin,f.scope,'team.adjust',expected_revision=1,release_version='1.0.0',reason='Old release',operation_id='old-context-publish')
  validate('skill_get',registry.get(f.agent,f.scope,'team.adjust'),arguments=dict(skill_id='team.adjust'))
  self.assertEqual(registry.save_draft(f.admin,f.scope,'team.adjust',**args),draft)
  self.assertEqual(registry.publish(f.admin,f.scope,'team.adjust',expected_revision=1,release_version='1.0.0',reason='Old release',operation_id='old-context-publish'),published)
  with self.assertRaises(PlatformError):resolve(f.store,f.agent,f.scope,'team.adjust')
  updated=registry.save_draft(f.admin,f.scope,'team.adjust',purpose='adjust',instructions='Current context guidance',expected_revision=2,reason='Explicit contract update',operation_id='current-context-draft');self.assertEqual(updated['manifest']['input_contract'],'seraph.adjustment-context/3')
  registry.publish(f.admin,f.scope,'team.adjust',expected_revision=3,release_version='1.1.0',reason='New contract release',operation_id='current-context-publish');self.assertEqual(resolve(f.store,f.agent,f.scope,'team.adjust')['revision'],4)

 def _historical_read_observation(self,number):
  from seraph_platform.adjustment_proposals import validate_proposal,LEGACY_INSTRUCTIONS as INSTRUCTIONS
  from seraph_platform.adjustment_tasks import KIND
  self.h.enqueue();done=self.h.process();f=self.f;native=f.store.db;before=list(native.iterdump())
  p=copy.deepcopy(done['payload']);p.pop('alias_heads')
  if number==4:p.pop('tag_heads')
  p['schema']='seraph.adjustment-task/'+str(number);p['recipe_digest']=digest(dict(schema=p['schema'],recipe='native-adjustment-planning-v'+str(number),instructions=INSTRUCTIONS))
  p['skill']['manifest']['input_contract']='seraph.adjustment-context/'+str(number-3);p['skill']['content_digest']=digest(p['skill']['manifest'])
  context=self.views._context(f.agent,f.scope,p);p['snapshot_digest']=digest(context);plan=copy.deepcopy(done['result']);plan['input_digest']=digest(context);plan['skill']={k:p['skill'][k] for k in ('skill_id','revision','release_version','content_digest')}
  raw=[dict(target=c['target'],patch=c['patch'],evidence_ids=c['evidence_ids'],reason=c['reason'],confidence=c['confidence_hint']) for c in plan['proposal']['changes']]
  plan['proposal']=validate_proposal(encode(dict(schema='seraph.adjustment-proposal/1',changes=raw)),targets=context['targets'],evidence_ids=[e['id'] for e in context['evidence']])
  instructions='Additional planning guidance (never permission to change knowledge):\n'+p['skill']['manifest']['instructions']+'\n\nMandatory platform contract:\n'+INSTRUCTIONS
  plan['request_digest']=digest(dict(context=context,skill=p['skill'],instructions=instructions));refs=versions(p,f.scope)
  class Cursor:
   def __init__(self,cur):self.cur=cur
   def fetchone(self):
    row=dict(self.cur.fetchone());row.update(payload_json=encode(p),input_versions_json=encode(refs),result_json=encode(plan),format_name=p['schema'],completion_digest=digest(plan),dedupe_key='adjust-plan:'+digest(p),input_digest=digest(dict(kind=KIND,payload=p,input_versions=refs,max_attempts=3,run_after=None)));return row
  class HistoricalObservation:
   def __getattr__(self,name):return getattr(native,name)
   def execute(self,sql,*args,**kwargs):
    result=native.execute(sql,*args,**kwargs)
    return Cursor(result) if 'AS budget_exceeded FROM jobs WHERE' in sql else result
  f.store.db=HistoricalObservation()
  try:value=self.views.get(f.agent,f.scope,done['id'])
  finally:f.store.db=native
  self.assertEqual(value['task']['format'],p['schema']);self.assertEqual(value['plan_state'],'available');self.assertEqual(value['current_inputs']['state'],'stale');self.assertEqual(value['plan'],plan);self.assertEqual(context['schema'],'seraph.adjustment-context/'+str(number-3));self.assertEqual('tags' in context['targets'][0]['fields'],number==5);self.assertNotIn('aliases',context['targets'][0]['fields']);self.assertNotIn('alias_heads',context);self.assertEqual(list(native.iterdump()),before)

 def test_legacy_task4_read_observation_preserves_original_context_without_tags(self):self._historical_read_observation(4)
 def test_legacy_task5_read_observation_preserves_original_context_without_aliases(self):self._historical_read_observation(5)

 def test_create_then_clear_is_not_equivalent_to_original_absence(self):
  job=self.h.enqueue();self.set(['host']);self.set([],1);self.assertEqual(self.tags.tags_get(self.f.agent,self.f.scope,entity_id=self.entity)['tags'],[])
  self.assertEqual(self.h.process(),{'state':'idle'});self.assertEqual(self.h.api.get(self.f.agent,self.f.scope,job['id'])['state'],'superseded')
 def test_tag_stop_after_enqueue_is_not_treated_as_empty_metadata(self):
  from seraph_platform.forgetting_requests import ForgettingRequests
  from seraph_platform.forgetting_stop import ForgettingStop
  self.set(['host']);job=self.h.enqueue();f=self.f;source=job['payload']['tag_heads'][0]['source_id'];requests=ForgettingRequests(f.store);review=requests.plans.preview(f.admin,f.scope,source_id=source)
  record=requests.record(f.admin,f.scope,review=review,reason='Synthetic tag data stop',operation_id='binding-stop-record',confirm_record_only=True)
  ForgettingStop(requests).apply(f.admin,f.scope,request_id=record['receipt']['request_id'],expected_revision=1,review=review,reason='Synthetic stop',operation_id='binding-stop',confirm_local_stop=True)
  self.assertEqual(self.h.process(),{'state':'idle'});self.assertEqual(self.h.api.get(f.agent,f.scope,job['id'])['state'],'superseded');self.assertEqual(self.h.h.calls,[])

 def test_old_draft_is_not_published_as_if_it_supported_new_context(self):
  f=self.f;registry=SkillRegistry(f.store)
  with patch.dict(CONTRACTS,adjust=('seraph.adjustment-context/1','seraph.adjustment-proposal/1')):
   registry.save_draft(f.admin,f.scope,'old.draft',purpose='adjust',instructions='Old draft context',expected_revision=0,reason='Historical draft',operation_id='old-unpublished-adjust-draft')
  before=list(f.store.db.iterdump())
  with self.assertRaises(PlatformError) as error:registry.publish(f.admin,f.scope,'old.draft',expected_revision=1,release_version='1.0.0',reason='New publication attempt',operation_id='old-draft-publish-new')
  self.assertEqual(error.exception.code,'SKILL_CONTRACT');self.assertEqual(list(f.store.db.iterdump()),before)
