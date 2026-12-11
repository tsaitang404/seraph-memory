"""Native exact fact support for name/type changes; not execution authority.

These reserved predicates express proposed display metadata, not identity keys.
Ordinary aliases, similar names and free text cannot substitute for these facts.
"""
from .core import fail,digest,text
from .adjustment_execution import AdjustmentExecution
from .adjustment_policy import AdjustmentPolicy,high_impact_values,execution_values,threshold_order
from .knowledge_locks import KnowledgeLocks
from .review import KnowledgeReview
from .promotion import Promotion
from .trust import EvidenceTrust

PREDICATES={'name':'seraph.entity.name','type_key':'seraph.entity.type'}
SWITCHES={'name':'rename','type_key':'retype'}


class EntityChangeSupport:
 def __init__(self,store):self.store=store
 def preview(self,session,scope_id,*,assessment_job_id,_metadata_only=False,_assertion_projection=False):
  assessment_job_id=text(assessment_job_id,'assessment_job_id')
  with self.store.transaction(read_only=True):
   self.store._authorize(session,scope_id,'read');self.store._authorize(session,scope_id,'work')
   context,plan,assessments,assessment_digest=AdjustmentExecution(self.store)._assessment(session,scope_id,assessment_job_id)
   policy=AdjustmentPolicy(self.store).binding(scope_id);flags=high_impact_values(policy['values']);locks=KnowledgeLocks(self.store);trust=EvidenceTrust(self.store);promotion=Promotion(self.store);review=KnowledgeReview(self.store)
   items=[];dependencies=[]
   for index,change in enumerate(plan['proposal']['changes']):
    target=change['target'];patch=change['patch'];observation=assessments[index];reason=None;supports=[];checks=[]
    if _assertion_projection and target['kind']=='assertion':patch={}
    if _metadata_only and target['kind']=='entity':patch={k:v for k,v in patch.items() if k not in ('description','add_tags','add_aliases')}
    if not patch:
     items.append(dict(change_index=index,target=target,state='no_change',reason=None,supports=[]));dependencies.append([]);continue
    if target['kind']!='entity' or set(patch)-set(PREDICATES):reason='ACTION_WORKFLOW_REQUIRED'
    elif not policy['values']['enabled'] or any(not flags[SWITCHES[k]] for k in patch):reason='ACTION_DISABLED'
    elif not threshold_order(self.store,scope_id,policy['values']):reason='THRESHOLD_ORDER'
    elif observation['verdict']!='supported' or observation['meaning']!='equivalent':reason='SEMANTIC_REVIEW_REQUIRED'
    else:
     entity=self.store.get_entity(session,scope_id,target['id']);identity=trust.identity_get(session,scope_id,target['id']);entity_lock=locks.get(session,scope_id,target_kind='entity',target_id=target['id']);checks.extend([entity,identity,entity_lock])
     if entity['current_revision']!=target['revision']:fail('REVISION_CONFLICT','Entity changed since the independently assessed proposal.')
     if entity_lock['locked']:reason='MANUAL_LOCK'
     elif identity['status']!='verified':reason='IDENTITY_REVIEW_REQUIRED'
     else:
      from .entity_metadata_inventory import inventory
      metadata_inventory=inventory(self.store,session,scope_id,target['id'],patch);checks.append(metadata_inventory)
      if not metadata_inventory['complete']:reason='METADATA_INVENTORY_UNAVAILABLE'
      elif metadata_inventory['state']=='conflict':reason='METADATA_CONFLICT'
      evidence={e['id']:e['reference'] for e in context['evidence']};quoted={(evidence[key]['source_id'],evidence[key]['source_revision']) for key in observation['evidence_ids']}
      for field,proposed in patch.items():
       if reason is not None:break
       candidates=[t for t in context['targets'] if t['kind']=='assertion' and t['fields'].get('kind')=='fact' and t['fields'].get('subject_id')==target['id'] and t['fields'].get('predicate')==PREDICATES[field] and t['fields'].get('object_value')=={'type':'string','value':proposed} and t['fields'].get('polarity','positive')=='positive' and not t['fields'].get('qualifiers') and not t['fields'].get('episode_id')]
       if not candidates:reason='EXACT_NATIVE_FACT_REQUIRED';break
       selected=None
       for candidate in candidates:
        aid=candidate['id'];lock=locks.get(session,scope_id,target_kind='assertion',target_id=aid);native=review.get(session,scope_id,aid);report=promotion.check(session,scope_id,aid);hold=self.store.db.execute('SELECT revision,status FROM acceptances WHERE scope_id=? AND assertion_id=?',(scope_id,aid)).fetchone();checks.extend([candidate,lock,native,report,dict(hold) if hold else None])
        if lock['locked'] or hold and hold['status'] in ('disputed','retracted'):continue
        if native['status']!='verified' or native['confidence'] is None or native['confidence']<execution_values(policy['values'])['adjust_at']:continue
        if set(report['reasons'])-{'CONFIDENCE_BELOW_THRESHOLD'}:continue
        eligible={(s['source_id'],s['source_revision']) for s in report['eligible_sources']}
        if not quoted.intersection(eligible):continue
        selected=dict(field=field,assertion_id=aid,assertion_revision=candidate['revision'],review_revision=native['review_revision']);break
       if selected is None:reason='VERIFIED_ORIGINAL_FACT_REQUIRED';break
       supports.append(selected)
    items.append(dict(change_index=index,target=target,state='supported' if reason is None else 'held',reason=reason,supports=supports if reason is None else []));dependencies.append(checks)
   binding=dict(assessment_digest=assessment_digest,policy=policy,promotion_policy=promotion._policy(scope_id),items=items,dependencies=dependencies)
   if _metadata_only:binding['projection']='entity-metadata-composition/1'
   if _assertion_projection:binding['assertion_projection']='mixed-knowledge-composition/1'
   stamp=digest(binding)
   return dict(schema='seraph.entity-change-support/2',scope_id=scope_id,assessment_job_id=assessment_job_id,input_digest=stamp,items=items,read_only=True,knowledge_changed=False,model_called=False,automatic_write_authorized=False)
