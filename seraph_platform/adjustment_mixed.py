"""Atomic entity metadata and unverified knowledge candidates from one assessment.

Both original eligibility evaluations are retained. Private projections only
select which stage owns a change; they neither alter nor reassess the proposal.
Durable mixed tasks use this executor; public direct-edit contracts stay separate.
"""
import re
from .core import fail,digest,text
from .adjustment_composite_execution import AdjustmentCompositeExecution
from .adjustment_knowledge_execution import AdjustmentKnowledgeExecution
from .adjustment_knowledge_preparation import bounded_rows
from .adjustment_entity_execution import protected
from .entity_metadata_inventory import inventory,PREDICATES
from .entity_merge_notes import note_preservation
from .sync_identity_interlock import inspect_sync_interlock
from .knowledge_views import KnowledgeViews
from .entity_aliases import EntityAliases
from .assertion_interpretation import AssertionInterpretation


class AdjustmentMixed:
 def __init__(self,store):
  self.store=store;self.entities=AdjustmentCompositeExecution(store);self.knowledge=AdjustmentKnowledgeExecution(store)

 def _prepare(self,session,scope,key):
  entity,plan=self.entities._prepare(session,scope,key,_assertion_projection=True)
  knowledge=self.knowledge._prepare(session,scope,key,_entity_projection=True)
  changes=plan['proposal']['changes'];decisions=[]
  if len(entity['decisions'])!=len(changes) or len(knowledge['items'])!=len(changes):fail('IMPORT_INTEGRITY','Mixed stages must cover the exact assessed proposal.')
  for index,change in enumerate(changes):
   a=entity['decisions'][index];b=knowledge['items'][index];target=change['target']
   if a['change_index']!=index or b['change_index']!=index or a['target']!=target or b['target']!=target:fail('IMPORT_INTEGRITY','Mixed stage target binding differs.')
   selected=a if target['kind']=='entity' else b
   state=selected['state']
   decisions.append(dict(change_index=index,target=target,state='ready' if state in ('ready','ready_candidate') else state,reason=selected['reason']))
  # A verified fact supporting a name/type correction cannot simultaneously be
  # replaced by an unverified candidate. Verify that candidate in a later batch.
  interpretation=AssertionInterpretation(self.store)
  for index in entity['metadata_inventories']:
   change=changes[index];identity=change['target']['id'];fields=set(change['patch'])&set(PREDICATES)
   predicates={PREDICATES[field] for field in fields}
   for candidate in knowledge['candidates'].values():
    target=candidate['target'];old=self.store.get_assertion(session,scope,target['id'])
    old_meaning=interpretation._interpret_in_snapshot(scope,target['id'],target['revision'])
    old_subject=old_meaning['endpoints'].get('subject_id',{}).get('interpreted_entity_id')
    proposed=candidate['identity_body']
    if (old_subject==identity and old['body'].get('predicate') in predicates) or (proposed.get('subject_id')==identity and proposed.get('predicate') in predicates):
     decisions[index].update(state='held',reason='METADATA_SUPPORT_REVISED')
  members=sorted(set(entity['members'])|set(knowledge['members']))
  binding=dict(schema='seraph.adjustment-mixed-binding/1',scope_id=scope,assessment_job_id=key,entities=entity,knowledge=knowledge,decisions=decisions,members=members,notes=note_preservation(self.store,session,scope,members),interlock=inspect_sync_interlock(self.store,scope,members))
  return binding,plan

 def preview(self,session,scope_id,*,assessment_job_id):
  key=text(assessment_job_id,'assessment_job_id')
  with self.store.transaction(read_only=True):
   binding,_=self._prepare(session,scope_id,key)
   held=binding['interlock']['blocked'] or any(i['state']=='held' for i in binding['decisions'])
   return dict(schema='seraph.adjustment-mixed-preparation/1',scope_id=scope_id,assessment_job_id=key,input_digest=digest(binding),state='held' if held else 'ready',items=binding['decisions'],read_only=True,knowledge_changed=False,model_called=False,automatic_write_authorized=False)

 def apply(self,session,scope_id,*,assessment_job_id,expected_digest,operation_id):
  key=text(assessment_job_id,'assessment_job_id')
  if not isinstance(expected_digest,str) or not re.fullmatch('[a-f0-9]{64}',expected_digest):fail('INPUT_INVALID','Use the unchanged mixed preparation digest.')
  with self.store.transaction():
   for permission in ('read','write','work'):self.store._authorize(session,scope_id,permission,_fresh=True)
   def action():
    binding,plan=self._prepare(session,scope_id,key)
    if digest(binding)!=expected_digest:fail('REVISION_CONFLICT','Mixed prerequisites changed; prepare again.')
    def result(state,entity_items,candidate_items):
     entity_changed=any(i['changed'] for i in entity_items)
     labels=any(i.get('tag_change',{}).get('changed',False) for i in entity_items)
     aliases=any(i.get('alias_change',{}).get('changed',False) for i in entity_items)
     return dict(schema='seraph.adjustment-mixed-result/1',scope_id=scope_id,assessment_job_id=key,input_digest=expected_digest,state=state,entity_items=entity_items,candidate_items=candidate_items,entity_metadata_changed=entity_changed or labels or aliases,entity_revisions_changed=entity_changed,labels_changed=labels,aliases_changed=aliases,candidate_revisions_created=bool(candidate_items),knowledge_changed=entity_changed or labels or aliases or bool(candidate_items),independent_review_required=True,confidence_transferred=False,acceptance_changed=False,model_called=False)
    if binding['interlock']['blocked'] or any(i['state']=='held' for i in binding['decisions']):return result('held',[],[])
    entity=binding['entities'];knowledge=binding['knowledge']
    # The entity stage proves its precise allowed writes against the original
    # snapshot before supplying its expected source/entity heads to stage two.
    entity_result,frame=self.entities._commit_prepared(session,scope_id,key,entity,plan,digest(entity),operation_id,_return_frame=True)
    if entity_result['state']!='completed':fail('REVISION_CONFLICT','Mixed entity stage did not complete its exact plan.')
    heads=[{**row,**({k:frame['entities'][row['id']][k] for k in ('type_key','current_revision')} if row['id'] in frame['entities'] else {})} for row in knowledge['entity_heads']]
    expected_protected={**knowledge['protected'],'sources':frame['protected']['sources']}
    if protected(self.store,scope_id,session.principal_id,key)!=expected_protected or bounded_rows(self.store,scope_id,'entities')!=heads or bounded_rows(self.store,scope_id,'assertion_keys')!=knowledge['assertion_keys'] or bounded_rows(self.store,scope_id,'assertion_interpretations')!=knowledge['interpretations']:fail('REVISION_CONFLICT','Mixed stage transition contains unplanned effects.')
    next_binding={**knowledge,'protected':expected_protected,'entity_heads':heads}
    candidate_result=self.knowledge._commit_prepared(session,scope_id,key,next_binding,digest(knowledge),operation_id)
    if candidate_result['state'] not in ('candidates_created','no_change'):fail('REVISION_CONFLICT','Mixed candidate stage did not complete its exact plan.')
    # Recheck the entity stage after candidate creation: it must not consume,
    # replace or silently invalidate a supporting metadata fact or entity edit.
    for identity,expected in frame['entities'].items():
     if self.store.get_entity(session,scope_id,identity)!=expected:fail('REVISION_CONFLICT','Entity content changed during mixed candidate creation.')
    for identity,expected in frame['tags'].items():
     if KnowledgeViews(self.store).tags_get(session,scope_id,entity_id=identity)!=expected:fail('REVISION_CONFLICT','Entity tags changed during mixed candidate creation.')
    for identity,expected in frame['aliases'].items():
     if EntityAliases(self.store).get(session,scope_id,entity_id=identity)!=expected:fail('REVISION_CONFLICT','Entity aliases changed during mixed candidate creation.')
    for index,expected in entity['metadata_inventories'].items():
     change=plan['proposal']['changes'][index];patch={k:v for k,v in change['patch'].items() if k in PREDICATES}
     if inventory(self.store,session,scope_id,change['target']['id'],patch)!=expected:fail('REVISION_CONFLICT','Metadata fact support changed during mixed candidate creation.')
    if note_preservation(self.store,session,scope_id,binding['members'])!=binding['notes'] or inspect_sync_interlock(self.store,scope_id,binding['members'])!=binding['interlock']:fail('REVISION_CONFLICT','Mixed note synchronization prerequisites changed.')
    return result('completed',entity_result['items'],candidate_result['items'])
   return self.store._command(session,scope_id,'write',operation_id,'adjustment.mixed-execute',dict(assessment_job_id=key,expected_digest=expected_digest),action)


def validate_result(value,arguments):
 """Close the durable result using both existing native part contracts."""
 from .tool_outputs import validate
 from .tool_output_adjustment_composite import WRITE as ENTITY_WRITE
 from .tool_output_adjustment_knowledge import WRITE as KNOWLEDGE_WRITE
 keys={'schema','scope_id','assessment_job_id','input_digest','state','entity_items','candidate_items','entity_metadata_changed','entity_revisions_changed','labels_changed','aliases_changed','candidate_revisions_created','knowledge_changed','independent_review_required','confidence_transferred','acceptance_changed','model_called'}
 if not isinstance(value,dict) or set(value)!=keys or value['schema']!='seraph.adjustment-mixed-result/1' or value['state'] not in ('completed','held'):fail('OUTPUT_CONTRACT_INVALID','Mixed result format differs from its native contract.')
 flags=keys-{'schema','scope_id','assessment_job_id','input_digest','state','entity_items','candidate_items'}
 if any(type(value[k]) is not bool for k in flags) or not value['independent_review_required'] or any(value[k] for k in ('confidence_transferred','acceptance_changed','model_called')):fail('OUTPUT_CONTRACT_INVALID','Mixed result safety flags differ.')
 common={k:value[k] for k in ('scope_id','assessment_job_id','input_digest')}
 entity=dict(common,schema='seraph.adjustment-composite-result/1',state=value['state'],items=value['entity_items'],knowledge_changed=value['entity_revisions_changed'],labels_changed=value['labels_changed'],aliases_changed=value['aliases_changed'],model_called=False)
 validate(ENTITY_WRITE,entity,arguments=arguments)
 candidate=dict(common,schema='seraph.adjustment-knowledge-result/1',state='held' if value['state']=='held' else 'candidates_created' if value['candidate_items'] else 'no_change',items=value['candidate_items'],knowledge_changed=value['candidate_revisions_created'],candidate_creation_only=True,independent_review_required=True,confidence_transferred=False,acceptance_changed=False,model_called=False)
 validate(KNOWLEDGE_WRITE,candidate,arguments=arguments)
 metadata=any(value[k] for k in ('entity_revisions_changed','labels_changed','aliases_changed'))
 if len(value['entity_items'])+len(value['candidate_items'])>20 or value['entity_metadata_changed']!=metadata or value['knowledge_changed']!=(metadata or value['candidate_revisions_created']):fail('OUTPUT_CONTRACT_INVALID','Mixed effect summaries differ from their exact native parts.')
