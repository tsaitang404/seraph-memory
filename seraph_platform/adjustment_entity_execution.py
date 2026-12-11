"""Atomic native name/type corrections; internal, not yet a default worker action."""
import re
from .core import fail,digest,text
from .adjustment_entity_support import EntityChangeSupport
from .adjustment_execution import AdjustmentExecution
from .entity_metadata_inventory import inventory
from .entity_merge_notes import note_preservation
from .sync_identity_interlock import inspect_sync_interlock

GUARD_TABLES=('sources','source_attestation_heads','identity_attestation_heads','review_heads','acceptances','entity_keys','entity_redirect_heads','assertion_interpretations','forgetting_source_blocks','assertions','model_configuration_heads','scope_grants')


def protected(store,scope,actor,assessment_job_id):
 result={}
 for table in GUARD_TABLES:
  rows=store.db.execute('SELECT * FROM '+table+' WHERE scope_id=? ORDER BY rowid LIMIT 10001',(scope,)).fetchall()
  if len(rows)>10000:fail('ADJUSTMENT_INPUT_LIMIT','Complete metadata protection exceeds its current row budget.')
  result[table]=digest([digest(dict(r)) for r in rows])
 actors=store.db.execute('SELECT id,workspace_id,admin FROM principals WHERE workspace_id=(SELECT workspace_id FROM scopes WHERE id=?) ORDER BY id LIMIT 10001',(scope,)).fetchall()
 if len(actors)>10000:fail('ADJUSTMENT_INPUT_LIMIT','Complete principal protection exceeds its current row budget.')
 result['actors']=digest([dict(r) for r in actors])
 jobs=store.db.execute("SELECT id,kind,state,fencing_token,input_digest,completion_digest,lease_owner,CASE WHEN length(CAST(payload_json AS BLOB))<=262144 THEN payload_json END payload_json,CASE WHEN length(CAST(result_json AS BLOB))<=262144 THEN result_json END result_json,CASE WHEN length(CAST(input_versions_json AS BLOB))<=32768 THEN input_versions_json END input_versions_json FROM jobs WHERE scope_id=? AND (id=? OR id=(SELECT CASE WHEN length(CAST(payload_json AS BLOB))<=262144 THEN CASE WHEN json_valid(payload_json) THEN json_extract(payload_json,'$.binding.job_id') END END FROM jobs WHERE scope_id=? AND id=?)) ORDER BY id",(scope,assessment_job_id,scope,assessment_job_id)).fetchall()
 if len(jobs)!=2:fail('ADJUSTMENT_CONTEXT','Protect the exact native planning and assessment tasks.')
 result['tasks']=digest([digest(dict(r)) for r in jobs])
 return result


class EntityChangeExecution:
 def __init__(self,store):self.store=store;self.support=EntityChangeSupport(store)
 def _prepare(self,session,scope,assessment_job_id):
  support=self.support.preview(session,scope,assessment_job_id=assessment_job_id)
  _,plan,_,_=AdjustmentExecution(self.store)._assessment(session,scope,assessment_job_id)
  ids=sorted({i['target']['id'] for i in support['items'] if i['target']['kind']=='entity' and i['state']=='supported'})
  members=set(ids)
  for item in support['items']:
   if item['state']=='supported':members.update(inventory(self.store,session,scope,item['target']['id'],plan['proposal']['changes'][item['change_index']]['patch'])['members'])
  ids=sorted(members)
  notes=note_preservation(self.store,session,scope,ids);interlock=inspect_sync_interlock(self.store,scope,ids)
  heads=self.store.db.execute('SELECT id,current_revision,type_key FROM entities WHERE scope_id=? ORDER BY id LIMIT 10001',(scope,)).fetchall()
  if len(heads)>10000:fail('ADJUSTMENT_INPUT_LIMIT','Complete entity head protection exceeds its current row budget.')
  binding=dict(support=support,notes=notes,interlock=interlock,protected=protected(self.store,scope,session.principal_id,assessment_job_id),members=ids,heads=[dict(r) for r in heads])
  return binding,plan
 def preview(self,session,scope_id,*,assessment_job_id):
  assessment_job_id=text(assessment_job_id,'assessment_job_id')
  with self.store.transaction(read_only=True):
   binding,_=self._prepare(session,scope_id,assessment_job_id)
   held=binding['interlock']['blocked'] or any(i['state']=='held' for i in binding['support']['items'])
   return dict(schema='seraph.entity-change-preview/2',scope_id=scope_id,assessment_job_id=assessment_job_id,input_digest=digest(binding),state='held' if held else 'ready',items=binding['support']['items'],read_only=True,knowledge_changed=False,automatic_write_authorized=False)
 def apply(self,session,scope_id,*,assessment_job_id,expected_digest,operation_id):
  key=text(assessment_job_id,'assessment_job_id')
  if not isinstance(expected_digest,str) or not re.fullmatch('[0-9a-f]{64}',expected_digest):fail('INPUT_INVALID','Use an exact entity-change preview digest.')
  with self.store.transaction():
   for permission in ('read','write','work'):self.store._authorize(session,scope_id,permission,_fresh=True)
   def action():
    binding,plan=self._prepare(session,scope_id,key)
    if digest(binding)!=expected_digest:fail('REVISION_CONFLICT','Entity-change prerequisites changed; prepare again.')
    if binding['interlock']['blocked'] or any(i['state']=='held' for i in binding['support']['items']):
     return dict(schema='seraph.entity-change-result/2',scope_id=scope_id,assessment_job_id=key,input_digest=expected_digest,state='held',items=[],knowledge_changed=False,model_called=False)
    results=[];expected_heads={r['id']:r for r in binding['heads']};baselines=[]
    for item in binding['support']['items']:
     if item['state']=='no_change':continue
     target=item['target'];patch=plan['proposal']['changes'][item['change_index']]['patch'];current=self.store.get_entity(session,scope_id,target['id']);baselines.append((target,patch,inventory(self.store,session,scope_id,target['id'],patch)));revision=target['revision'];changed=False
     op=digest(dict(operation_id=operation_id,target=target))
     if 'name' in patch and patch['name']!=current['name']:
      value=self.store.revise_entity(session,scope_id,target['id'],name=patch['name'],description=current['description'],expected_revision=revision,reason='Native reviewed metadata name correction',operation_id='entity-change-name:'+op);revision=value['revision'];changed=True
     if 'type_key' in patch and patch['type_key']!=current['type_key']:
      value=self.store.retype_entity(session,scope_id,target['id'],type_key=patch['type_key'],expected_revision=revision,reason='Native reviewed metadata type correction',operation_id='entity-change-type:'+op);revision=value['revision'];changed=True
     final=self.store.get_entity(session,scope_id,target['id'])
     if final['current_revision']!=revision or final['name']!=patch.get('name',current['name']) or final['type_key']!=patch.get('type_key',current['type_key']) or final['description']!=current['description']:fail('REVISION_CONFLICT','Entity content changed during native correction.')
     expected_heads[target['id']]=dict(id=target['id'],current_revision=revision,type_key=final['type_key']);results.append(dict(target=target,revision=revision,changed=changed))
    for permission in ('read','write','work'):self.store._authorize(session,scope_id,permission,_fresh=True)
    heads=[dict(r) for r in self.store.db.execute('SELECT id,current_revision,type_key FROM entities WHERE scope_id=? ORDER BY id LIMIT 10001',(scope_id,))]
    if heads!=[expected_heads[k] for k in sorted(expected_heads)] or protected(self.store,scope_id,session.principal_id,key)!=binding['protected']:fail('REVISION_CONFLICT','Protected knowledge or identity metadata changed during correction.')
    ids=binding['members']
    if note_preservation(self.store,session,scope_id,ids)!=binding['notes'] or inspect_sync_interlock(self.store,scope_id,ids)!=binding['interlock']:fail('REVISION_CONFLICT','Note or synchronization prerequisites changed during correction.')
    for target,patch,baseline in baselines:
     if inventory(self.store,session,scope_id,target['id'],patch)!=baseline:fail('REVISION_CONFLICT','Metadata fact inventory changed during correction.')
    return dict(schema='seraph.entity-change-result/2',scope_id=scope_id,assessment_job_id=key,input_digest=expected_digest,state='completed',items=results,knowledge_changed=any(i['changed'] for i in results),model_called=False)
   return self.store._command(session,scope_id,'write',operation_id,'adjustment.entity-change',dict(assessment_job_id=key,expected_digest=expected_digest),action)
