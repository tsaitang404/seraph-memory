"""One native snapshot for mixed entity metadata changes, not execution authority.

The existing public executors retain their original accepted patches. Only this
internal composition evaluates both halves of the exact same assessed proposal.
No projected proposal is stored, independently assessed again, or substituted for
its original task identity. Atomic commands must reprepare this binding before committing.
"""
from .core import fail,digest,text
from .adjustment_execution import AdjustmentExecution
from .adjustment_entity_support import EntityChangeSupport
from .adjustment_entity_execution import protected
from .entity_metadata_inventory import inventory
from .knowledge_views import KnowledgeViews
from .entity_aliases import EntityAliases
from .entity_merge_notes import note_preservation
from .sync_identity_interlock import inspect_sync_interlock

FIELDS=frozenset(('name','type_key','description','add_tags','add_aliases'))
METADATA=frozenset(('name','type_key'))


class AdjustmentCompositePreparation:
 def __init__(self,store):self.store=store

 def _prepare(self,session,scope,key,*,_assertion_projection=False):
  # Private projections are pure eligibility evaluations of the same immutable
  # parent; they must never be used as arguments to either legacy apply method.
  low,low_digest,plan,guards=AdjustmentExecution(self.store)._snapshot(session,scope,key,_metadata_projection=True,_assertion_projection=_assertion_projection)
  high=EntityChangeSupport(self.store).preview(session,scope,assessment_job_id=key,_metadata_only=True,_assertion_projection=_assertion_projection)
  changes=plan['proposal']['changes']
  if len(low)!=len(changes) or len(high['items'])!=len(changes):fail('IMPORT_INTEGRITY','Composite prerequisite coverage differs from the assessed proposal.')
  decisions=[];members=set();metadata={};entities={};tags={};aliases={}
  for index,change in enumerate(changes):
   target=change['target'];patch=change['patch'];lower=low[index];higher=high['items'][index]
   if lower['change_index']!=index or higher['change_index']!=index or lower['target']!=target or higher['target']!=target:fail('IMPORT_INTEGRITY','Composite prerequisite target binding differs.')
   reason=None
   if _assertion_projection and target['kind']=='assertion':patch={}
   if patch and (target['kind']!='entity' or set(patch)-FIELDS):reason='ACTION_WORKFLOW_REQUIRED'
   elif higher['state']=='held':reason=higher['reason']
   elif lower['action']=='held':reason=lower['reason']
   state='held' if reason else 'no_change' if higher['state']=='no_change' and lower['action']=='no_change' else 'ready'
   decisions.append(dict(change_index=index,target=target,state=state,reason=reason,metadata_state=higher['state'],low_impact_action=lower['action']))
   if target['kind']!='entity':continue
   key_id=target['id']
   entities[key_id]=self.store.get_entity(session,scope,key_id)
   tags[key_id]=KnowledgeViews(self.store).tags_get(session,scope,entity_id=key_id)
   aliases[key_id]=EntityAliases(self.store).get(session,scope,entity_id=key_id)
   if state!='ready':continue
   members.add(key_id)
   metadata_patch={k:v for k,v in patch.items() if k in METADATA}
   if metadata_patch:
    value=inventory(self.store,session,scope,key_id,metadata_patch);metadata[index]=value
    if not value['complete'] or value['state']!='ready':fail('REVISION_CONFLICT','Metadata inventory changed inside preparation.')
    members.update(value['members'])
  heads=[dict(r) for r in self.store.db.execute('SELECT id,current_revision,type_key FROM entities WHERE scope_id=? ORDER BY id LIMIT 10001',(scope,))]
  if len(heads)>10000:fail('ADJUSTMENT_INPUT_LIMIT','Composite entity-head protection exceeds its current budget.')
  members=sorted(members)
  binding=dict(schema='seraph.adjustment-composite-binding/1',scope_id=scope,assessment_job_id=key,decisions=decisions,
   low_digest=low_digest,high_digest=high['input_digest'],low_guards=guards,metadata_inventories=metadata,
   entities=entities,tags=tags,aliases=aliases,heads=heads,members=members,
   notes=note_preservation(self.store,session,scope,members),interlock=inspect_sync_interlock(self.store,scope,members),
   protected=protected(self.store,scope,session.principal_id,key))
  if _assertion_projection:binding['assertion_projection']='mixed-knowledge-composition/1'
  return binding,plan

 def preview(self,session,scope_id,*,assessment_job_id):
  key=text(assessment_job_id,'assessment_job_id')
  with self.store.transaction(read_only=True):
   for permission in ('read','work'):self.store._authorize(session,scope_id,permission)
   binding,_=self._prepare(session,scope_id,key)
   held=binding['interlock']['blocked'] or any(i['state']=='held' for i in binding['decisions'])
   return dict(schema='seraph.adjustment-composite-preparation/1',scope_id=scope_id,assessment_job_id=key,input_digest=digest(binding),state='held' if held else 'ready',items=binding['decisions'],read_only=True,knowledge_changed=False,model_called=False,automatic_write_authorized=False,commit_time_recheck_required=True)
