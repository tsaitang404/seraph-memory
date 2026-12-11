"""Transactional low-impact native execution; models never grant knowledge authority.

Executes equivalent descriptions and additive labels/aliases atomically.
Other actions stay explicit holds pending their native workflows; no partial patch.
"""
import re
from .core import fail,digest,encode,text,PlatformError
from .queue import JobQueue
from .adjustment_assessment import AdjustmentAssessment,validate
from .adjustment_assessment_tasks import KIND,inputs_current
from .adjustment_views import AdjustmentViews
from .adjustment_policy import AdjustmentPolicy,execution_values,threshold_order
from .knowledge_locks import KnowledgeLocks
from .promotion import Promotion
from .automation import AutomationPolicy
from .knowledge_views import KnowledgeViews,normalize_tag_additions,plan_tag_append
from .entity_aliases import EntityAliases,normalize_many,plan_append as plan_alias_append
from .adjustment_actions import classify


def tag_summary(value):
 return {**{k:value[k] for k in ('previous_revision','revision','changed')},'added_count':len(value['added_tags'])}


def alias_summary(value):
 previous={a['normalized_alias'] for a in value['previous_aliases']}
 return {**{k:value[k] for k in ('previous_revision','revision','changed')},'added_count':sum(a['normalized_alias'] not in previous for a in value['aliases'])}


class AdjustmentExecution:
 def __init__(self,store):self.store=store;self.queue=JobQueue(store)

 def _assessment(self,session,scope,key):
  row=self.store.db.execute("SELECT * FROM jobs WHERE scope_id=? AND id=? AND kind=? AND length(CAST(payload_json AS BLOB))<=262144 AND length(CAST(input_versions_json AS BLOB))<=32768 AND length(CAST(result_json AS BLOB))<=262144",(scope,key,KIND)).fetchone()
  if not row or row['state']!='succeeded':fail('ADJUSTMENT_ASSESSMENT_UNAVAILABLE','Use a bounded successful native assessment task.')
  job=self.queue._decode(row);payload=job['payload'];result=job['result']
  if (not inputs_current(self.store,scope,payload,job['input_versions']) or not self.queue._versions(scope,job['input_versions'])):fail('REVISION_CONFLICT','Assessment dependencies are no longer current.')
  if (job['dedupe_key']!='adjust-assess:'+digest(payload) or job['max_attempts']!=3 or job['input_digest']!=digest(dict(kind=KIND,payload=payload,input_versions=job['input_versions'],max_attempts=3,run_after=None)) or digest(result)!=job['completion_digest']):fail('IMPORT_INTEGRITY','Assessment differs from its native task binding.')
  context,_,binding=AdjustmentAssessment(self.store)._snapshot(session,scope,payload['binding']['job_id'])
  if encode(binding)!=encode(payload['binding']):fail('REVISION_CONFLICT','Assessment context changed.')
  try:
   raw=[{k:v for k,v in item.items() if k!='automatic_write_authorized'} for item in result['assessments']]
   assessments=validate(encode(dict(schema='seraph.adjustment-assessment-response/2',assessments=raw)),context)
   expected=dict(schema='seraph.adjustment-assessment/2',scope_id=scope,**binding,assessments=assessments,model_called=True,knowledge_changed=False,automatic_write_authorized=False,commit_time_recheck_required=True)
   if encode(result)!=encode(expected):raise ValueError()
  except (ValueError,TypeError,KeyError,RecursionError):fail('IMPORT_INTEGRITY','Assessment result is not the complete supported native observation.')
  plan=AdjustmentViews(self.store).get(session,scope,binding['job_id'])['plan']
  return context,plan,assessments,job['completion_digest']

 def _snapshot(self,session,scope,key,*,_metadata_projection=False,_assertion_projection=False):
  self.store._authorize(session,scope,'read');self.store._authorize(session,scope,'work')
  context,plan,assessments,assessment_digest=self._assessment(session,scope,key)
  policy=AdjustmentPolicy(self.store).binding(scope);rules=execution_values(policy['values']);locks=KnowledgeLocks(self.store);promotion=Promotion(self.store)
  locks_read={};reports={};holds={}
  def lock(kind,identity):
   pair=(kind,identity)
   if pair not in locks_read:locks_read[pair]=locks.get(session,scope,target_kind=kind,target_id=identity)
   return locks_read[pair]['locked']
  decisions=[];tag_plans={};alias_plans={}
  alias_baselines={t['id']:EntityAliases(self.store).get(session,scope,entity_id=t['id']) for t in context['targets'] if t['kind']=='entity'}
  for index,change in enumerate(plan['proposal']['changes']):
   target=change['target'];patch=change['patch'];assessment=assessments[index];reason=None;confidence=None;tag_change=None;alias_change=None
   if _assertion_projection and target['kind']=='assertion':patch={}
   if _metadata_projection and target['kind']=='entity':patch={k:v for k,v in patch.items() if k not in ('name','type_key')}
   is_tags=target['kind']=='entity' and 'add_tags' in patch
   is_aliases=target['kind']=='entity' and 'add_aliases' in patch
   has_description=target['kind']=='entity' and 'description' in patch
   if not patch:action='no_change'
   else:
    action='held'
    if not policy['values']['enabled']:reason='ADJUSTMENT_DISABLED'
    elif not threshold_order(self.store,scope,policy['values']):reason='THRESHOLD_ORDER'
    elif lock(target['kind'],target['id']):reason='MANUAL_LOCK'
    elif classify(target['kind'],patch)['impact']!='low':reason='ACTION_WORKFLOW_REQUIRED'
    elif (is_tags and not rules['auto_tags']) or (has_description and not rules['auto_description']) or (is_aliases and not rules['auto_aliases']):reason='ACTION_DISABLED'
    elif assessment['verdict']!='supported':reason='SEMANTIC_SUPPORT_REQUIRED'
    elif assessment['meaning']!='equivalent':reason='MEANING_EQUIVALENCE_REQUIRED'
    else:
     related=[t for t in context['targets'] if t['kind']=='assertion' and target['id'] in (t['fields'].get('subject_id'),t['fields'].get('object_entity_id'))]
     if not related:reason='NATIVE_REVIEW_REQUIRED'
     scores=[]
     evidence={e['id']:e['reference'] for e in context['evidence']}
     quoted={(evidence[e]['source_id'],evidence[e]['source_revision']) for e in assessment['evidence_ids']}
     for assertion in related:
      aid=assertion['id']
      if lock('assertion',aid):reason='MANUAL_LOCK';break
      if aid not in reports:
       reports[aid]=promotion.check(session,scope,aid)
       row=self.store.db.execute('SELECT revision,status FROM acceptances WHERE scope_id=? AND assertion_id=?',(scope,aid)).fetchone();holds[aid]=dict(row) if row else None
      report=reports[aid];hold=holds[aid]
      if hold and hold['status'] in ('disputed','retracted'):reason='MANUAL_OR_ACCEPTANCE_HOLD';break
      if set(report['reasons'])-{'CONFIDENCE_BELOW_THRESHOLD','INDEPENDENT_EVIDENCE_REQUIRED'}:reason='NATIVE_ELIGIBILITY_REQUIRED';break
      from .review import KnowledgeReview
      review=KnowledgeReview(self.store).get(session,scope,aid)
      if review['status']!='verified' or review['confidence'] is None:reason='NATIVE_REVIEW_REQUIRED';break
      if review['confidence']<rules['adjust_at']:reason='CONFIDENCE_BELOW_THRESHOLD';break
      eligible={(s['source_id'],s['source_revision']) for s in report['eligible_sources']}
      if not quoted.intersection(eligible):reason='REVIEWED_ORIGINAL_EVIDENCE_REQUIRED';break
      scores.append(review['confidence'])
     if reason is None:
      action='apply';confidence=min(scores)
      if is_tags:
       try:
        current=KnowledgeViews(self.store).tags_get(session,scope,entity_id=target['id'])
        value=plan_tag_append(target['id'],current,normalize_tag_additions(patch['add_tags']))
        tag_plans[index]=value;tag_change=tag_summary(value)
       except PlatformError as error:
        if error.code not in ('INPUT_INVALID','CREDENTIAL_CONTENT'):raise
        action='held';reason='TAG_CAPACITY_OR_FORMAT';confidence=None
      if is_aliases and action=='apply':
       try:
        value=plan_alias_append(target['id'],alias_baselines[target['id']],normalize_many(patch['add_aliases'],append=True))
        alias_plans[index]=value;alias_change=alias_summary(value)
       except PlatformError as error:
        if error.code not in ('INPUT_INVALID','CREDENTIAL_CONTENT'):raise
        action='held';reason='ALIAS_CAPACITY_OR_FORMAT';confidence=None;tag_change=None
      if action=='apply' and not (has_description or bool(tag_change and tag_change['changed']) or bool(alias_change and alias_change['changed'])):action='no_change';confidence=None
   item=dict(change_index=index,target=target,action=action,reason=reason,confidence=confidence,description_change=has_description)
   if tag_change is not None:item['tag_change']=tag_change
   if alias_change is not None:item['alias_change']=alias_change
   decisions.append(item)
  binding=dict(assessment_digest=assessment_digest,policy=policy,verification_policy=AutomationPolicy(self.store)._read(scope),promotion_policy=promotion._policy(scope),locks=[locks_read[k] for k in sorted(locks_read)],reports=reports,acceptance_holds=holds,decisions=decisions)
  if _metadata_projection:binding['projection']='entity-metadata-composition/1'
  if _assertion_projection:binding['assertion_projection']='mixed-knowledge-composition/1'
  return decisions,digest(binding),plan,dict(context=context,locks=list(locks_read.values()),verification_policy=binding['verification_policy'],promotion_policy=binding['promotion_policy'],tag_plans=tag_plans,alias_plans=alias_plans,alias_baselines=alias_baselines)

 def preview(self,session,scope_id,*,assessment_job_id):
  key=text(assessment_job_id,'assessment_job_id')
  with self.store.transaction(read_only=True):
   decisions,stamp,_,_=self._snapshot(session,scope_id,key)
   return dict(schema='seraph.adjustment-execution-preview/4',scope_id=scope_id,assessment_job_id=key,input_digest=stamp,items=decisions,read_only=True,knowledge_changed=False,automatic_write_authorized=False)

 def apply(self,session,scope_id,*,assessment_job_id,expected_digest,operation_id):
  key=text(assessment_job_id,'assessment_job_id')
  if not isinstance(expected_digest,str) or not re.fullmatch('[0-9a-f]{64}',expected_digest):fail('INPUT_INVALID','Supply the unchanged native execution preview digest.')
  with self.store.transaction():
   self.store._authorize(session,scope_id,'read');self.store._authorize(session,scope_id,'work')
   def action():
    decisions,stamp,plan,guards=self._snapshot(session,scope_id,key)
    if stamp!=expected_digest:fail('REVISION_CONFLICT','Execution prerequisites changed; obtain a new preview.')
    # All prerequisites are read in this write transaction before any edits.
    results=[]
    for decision in decisions:
     item=dict(decision)
     if decision['action']=='apply':
      change=plan['proposal']['changes'][decision['change_index']];target=change['target']
      if 'tag_change' in decision and decision['tag_change']['changed']:
       value=KnowledgeViews(self.store).tags_append(session,scope_id,entity_id=target['id'],tags=change['patch']['add_tags'],expected_revision=decision['tag_change']['previous_revision'],reason='Native reviewed existing-knowledge label classification',operation_id='adjustment-native-tags:'+digest(dict(operation_id=operation_id,target=target)))
       if encode(value)!=encode(guards['tag_plans'][decision['change_index']]):fail('REVISION_CONFLICT','Label append differs from its native execution preview.')
       item.update(action='applied',tag_change=tag_summary(value))
      if 'alias_change' in decision and decision['alias_change']['changed']:
       value=EntityAliases(self.store).append(session,scope_id,entity_id=target['id'],aliases=change['patch']['add_aliases'],expected_revision=decision['alias_change']['previous_revision'],reason='Native reviewed existing-knowledge alias completion',operation_id='adjustment-native-aliases:'+digest(dict(operation_id=operation_id,target=target)))
       if encode(value)!=encode(guards['alias_plans'][decision['change_index']]):fail('REVISION_CONFLICT','Alias append differs from its native execution preview.')
       item.update(action='applied',alias_change=alias_summary(value))
      if decision['description_change']:
       current=self.store.get_entity(session,scope_id,target['id'])
       outcome=self.store.revise_entity(session,scope_id,target['id'],name=current['name'],description=change['patch']['description'],expected_revision=target['revision'],reason='Native reviewed equivalent-description adjustment',operation_id='adjustment-native-revision:'+digest(dict(operation_id=operation_id,target=target)))
       item.update(action='applied',revision=outcome['revision'])
     results.append(item)
    if any(i['action']=='applied' for i in results):
     from .retrieval_time import TemporalEligibility
     window=TemporalEligibility(self.store.clock())
     if any(not window.observe(t['fields']) for t in guards['context']['targets'] if t['kind']=='assertion'):fail('REVISION_CONFLICT','Evidence validity changed before transaction completion.')
     for item in results:
      if item['action']=='applied' and 'tag_change' in item:
       original=guards['tag_plans'][item['change_index']];current=KnowledgeViews(self.store).tags_get(session,scope_id,entity_id=item['target']['id'])
       if current!={k:original[k] for k in ('entity_id','revision','tags')} or self.store.get_entity(session,scope_id,item['target']['id'])['current_revision']!=item.get('revision',item['target']['revision']):fail('REVISION_CONFLICT','Label or entity state changed during native execution.')
     expected_aliases=dict(guards['alias_baselines'])
     for item in results:
      if item['action']=='applied' and 'alias_change' in item:
       original=guards['alias_plans'][item['change_index']]
       expected_aliases[item['target']['id']]={k:original[k] for k in ('entity_id','revision','aliases')}
      if item['action']=='applied' and self.store.get_entity(session,scope_id,item['target']['id'])['current_revision']!=item.get('revision',item['target']['revision']):fail('REVISION_CONFLICT','Entity changed during native execution.')
     for entity_id,expected in expected_aliases.items():
      if EntityAliases(self.store).get(session,scope_id,entity_id=entity_id)!=expected:fail('REVISION_CONFLICT','Aliases changed during native execution.')
     locks=KnowledgeLocks(self.store)
     if any(encode(locks._read(scope_id,l['target_kind'],l['target_id']))!=encode(l) for l in guards['locks']):fail('REVISION_CONFLICT','Automatic-edit locks changed during execution.')
    return dict(schema='seraph.adjustment-execution-result/4',scope_id=scope_id,assessment_job_id=key,input_digest=stamp,items=results,knowledge_changed=any(i['action']=='applied' and i['description_change'] for i in results),labels_changed=any(i['action']=='applied' and i.get('tag_change',{}).get('changed',False) for i in results),aliases_changed=any(i['action']=='applied' and i.get('alias_change',{}).get('changed',False) for i in results),model_called=False)
   return self.store._command(session,scope_id,'write',operation_id,'adjustment.execute',dict(assessment_job_id=key,expected_digest=expected_digest),action)
