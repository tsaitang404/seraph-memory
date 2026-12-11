"""Evidence-bound automatic merge preparation, never a merge authorization.

The existing native migration census and explicit confirmation remain separate.
Names, aliases and a model score cannot establish a same-real-entity decision.
"""
from .core import fail,text,digest
from .adjustment_execution import AdjustmentExecution
from .adjustment_policy import AdjustmentPolicy,execution_values,high_impact_values,threshold_order
from .knowledge_locks import KnowledgeLocks
from .trust import EvidenceTrust
from .review import KnowledgeReview
from .promotion import Promotion
from .entity_merge_commands import EntityMergeCommands
from .assertion_interpretation import AssertionInterpretation

from .identity_fact_retention import PREDICATE


class AdjustmentMergePreparation:
 def __init__(self,store):self.store=store

 def _prepare(self,session,scope,key):
  for permission in ('read','work'):self.store._authorize(session,scope,permission)
  context,plan,observations,assessment_digest=AdjustmentExecution(self.store)._assessment(session,scope,key)
  policy=AdjustmentPolicy(self.store).binding(scope);trust=EvidenceTrust(self.store);review=KnowledgeReview(self.store);promotion=Promotion(self.store);locks=KnowledgeLocks(self.store)
  supplied={t['id']:t for t in context['targets'] if t['kind']=='entity'};evidence={e['id']:e['reference'] for e in context['evidence']}
  from .identity_task_census import IdentityTaskCensus
  census=IdentityTaskCensus(self.store).inspect(session,scope,entity_ids=sorted(supplied)) if self.store._principal(session)['admin'] and supplied else None
  decisions=[];checks=[];prepared={};pairs={}
  for index,change in enumerate(plan['proposal']['changes']):
   target=change['target'];patch=change['patch'];reason=None;dependencies=[];support=None;native=None;pair=None
   if not patch:
    decisions.append(dict(change_index=index,target=target,state='no_change',reason=None,identity_fact_supported=False,native_execution_available=None,native_blockers=[]));checks.append([]);continue
   if target['kind']!='entity' or set(patch)!={'merge_into_id'}:reason='ACTION_WORKFLOW_REQUIRED'
   elif census is not None and not census['complete']:reason='TASK_CENSUS_UNAVAILABLE'
   elif not policy['values']['enabled'] or not high_impact_values(policy['values'])['merge']:reason='ACTION_DISABLED'
   elif not threshold_order(self.store,scope,policy['values']):reason='THRESHOLD_ORDER'
   elif observations[index]['verdict']!='supported' or observations[index]['meaning']!='equivalent':reason='SEMANTIC_REVIEW_REQUIRED'
   else:
    source=target['id'];destination=patch['merge_into_id'];pair={source,destination}
    if source==destination or destination not in supplied:reason='TARGET_ENTITY_REQUIRED'
    else:
     endpoints=[self.store.get_entity(session,scope,identity) for identity in (source,destination)];dependencies.extend(endpoints)
     if any(v['current_revision']!=supplied[identity]['revision'] for identity,v in zip((source,destination),endpoints)):fail('REVISION_CONFLICT','Merge endpoint changed since the original assessment.')
     if endpoints[0]['type_key']!=endpoints[1]['type_key']:reason='ENTITY_TYPE_REVIEW_REQUIRED'
     for identity in sorted(pair):
      identity_proof=trust.identity_get(session,scope,identity);lock=locks.get(session,scope,target_kind='entity',target_id=identity);dependencies.extend([identity_proof,lock])
      if identity_proof['status']!='verified':reason='IDENTITY_REVIEW_REQUIRED'
      if lock['locked']:reason='MANUAL_LOCK'
     quoted=set()
     for eid in observations[index]['evidence_ids']:
      ref=evidence[eid];error,proof=promotion._source_candidate(scope,ref['source_id'],ref['source_revision']);dependencies.append([ref,error,proof])
      if error:reason='REVIEWED_ORIGINAL_EVIDENCE_REQUIRED'
      quoted.add((ref['source_id'],ref['source_revision']))
     if not quoted:reason='REVIEWED_ORIGINAL_EVIDENCE_REQUIRED'
     if reason is None:
      candidates=[t for t in context['targets'] if t['kind']=='assertion' and t['fields'].get('kind')=='fact' and t['fields'].get('predicate')==PREDICATE and {t['fields'].get('subject_id'),t['fields'].get('object_entity_id')}==pair and t['fields'].get('polarity','positive')=='positive' and not t['fields'].get('qualifiers') and not t['fields'].get('episode_id')]
      if not candidates:reason='EXACT_IDENTITY_FACT_REQUIRED'
      for candidate in candidates:
       aid=candidate['id'];assessment=review.get(session,scope,aid);lock=locks.get(session,scope,target_kind='assertion',target_id=aid);report=promotion.check(session,scope,aid);hold=self.store.db.execute('SELECT revision,status FROM acceptances WHERE scope_id=? AND assertion_id=?',(scope,aid)).fetchone();meaning=AssertionInterpretation(self.store)._interpret_in_snapshot(scope,aid,candidate['revision'])
       dependencies.extend([candidate,assessment,lock,report,dict(hold) if hold else None,meaning])
       if lock['locked'] or hold and hold['status'] in ('disputed','retracted'):continue
       if assessment['status']!='verified' or assessment['confidence'] is None or assessment['confidence']<execution_values(policy['values'])['adjust_at']:continue
       if set(report['reasons'])-{'CONFIDENCE_BELOW_THRESHOLD'}:continue
       if {p['interpreted_entity_id'] for p in meaning['endpoints'].values()}!=pair:continue
       eligible={(r['source_id'],r['source_revision']) for r in report['eligible_sources']}
       refs=sorted(quoted&eligible)
       if not refs:continue
       support=dict(assertion_id=aid,assertion_revision=candidate['revision'],review_revision=assessment['review_revision'],decision_evidence=[dict(source_id=s,source_revision=r) for s,r in refs]);break
      if candidates and support is None:reason='VERIFIED_IDENTITY_FACT_REQUIRED'
     if reason is None:
      if not self.store._principal(session)['admin']:reason='NATIVE_ADMIN_REQUIRED'
      else:
       native=EntityMergeCommands(self.store).preview(session,scope,source_entity_id=source,target_entity_id=destination,expected_source_revision=target['revision'],expected_target_revision=supplied[destination]['revision'])
       dependencies.append(native)
       if not native['execution_available']:reason='NATIVE_MERGE_BLOCKED'
       for side in ('source','target'):
        for member in native['identity_components'][side]['members']:
         lock=locks.get(session,scope,target_kind='entity',target_id=member['entity_id']);dependencies.append(lock)
         if lock['locked']:reason='MANUAL_LOCK'
       for aid in sorted({r['assertion_id'] for r in native['assertion_revisions']}):
        lock=locks.get(session,scope,target_kind='assertion',target_id=aid);dependencies.append(lock)
        if lock['locked']:reason='MANUAL_LOCK'
   decisions.append(dict(change_index=index,target=target,state='held' if reason else 'supported',reason=reason,identity_fact_supported=support is not None,native_execution_available=native['execution_available'] if native else None,native_blockers=native['blockers'] if native else []));checks.append(dependencies)
   if support is not None:pairs[index]=pair
   if native is not None:
    prepared[index]=dict(source_entity_id=target['id'],target_entity_id=patch['merge_into_id'],support=support,native_plan_digest=native['plan_digest'],core_plan_digest=native['core_plan_digest'],native_execution_available=native['execution_available'])
  overlaps={i for i,pair in pairs.items() for j,other in pairs.items() if i!=j and pair&other}
  for index in overlaps:decisions[index].update(state='held',reason='OVERLAPPING_IDENTITY_ACTIONS');prepared.pop(index,None)
  return dict(schema='seraph.adjustment-merge-binding/1',scope_id=scope,assessment_job_id=key,assessment_digest=assessment_digest,policy=policy,promotion_policy=promotion._policy(scope),items=decisions,checks=checks,prepared=prepared,task_census=census)

 def preview(self,session,scope_id,*,assessment_job_id):
  key=text(assessment_job_id,'assessment_job_id')
  with self.store.transaction(read_only=True):
   binding=self._prepare(session,scope_id,key)
   return dict(schema='seraph.adjustment-merge-preparation/1',scope_id=scope_id,assessment_job_id=key,input_digest=digest(binding),state='held' if any(i['state']=='held' for i in binding['items']) else 'supported',items=binding['items'],read_only=True,knowledge_changed=False,model_called=False,automatic_write_authorized=False,explicit_native_confirmation_still_required=True)
