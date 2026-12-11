"""Atomic native entity correction shared by MCP and durable task dispatch.

Prepares the original assessed patch once in the write transaction. Tag and
alias sources are expected writes with exact independent revisions, not blanket
exceptions to the protection of original evidence and identity metadata.
"""
import re
from .core import fail,digest,encode,text
from .adjustment_composite_preparation import AdjustmentCompositePreparation
from .adjustment_entity_execution import protected
from .adjustment_execution import tag_summary,alias_summary
from .entity_metadata_inventory import inventory
from .knowledge_views import KnowledgeViews,TAG_SYSTEM
from .entity_aliases import EntityAliases,SYSTEM as ALIAS_SYSTEM
from .entity_merge_notes import note_preservation
from .sync_identity_interlock import inspect_sync_interlock
from .retrieval_time import TemporalEligibility


class AdjustmentCompositeExecution(AdjustmentCompositePreparation):
 def apply(self,session,scope_id,*,assessment_job_id,expected_digest,operation_id):
  key=text(assessment_job_id,'assessment_job_id')
  if not isinstance(expected_digest,str) or not re.fullmatch('[a-f0-9]{64}',expected_digest):fail('INPUT_INVALID','Use the unchanged composite preparation digest.')
  with self.store.transaction():
   for permission in ('read','write','work'):self.store._authorize(session,scope_id,permission,_fresh=True)
   def action():
    binding,plan=self._prepare(session,scope_id,key)
    if digest(binding)!=expected_digest:fail('REVISION_CONFLICT','Composite prerequisites changed; prepare again.')
    return self._commit_prepared(session,scope_id,key,binding,plan,expected_digest,operation_id)
   return self.store._command(session,scope_id,'write',operation_id,'adjustment.composite-execute',dict(assessment_job_id=key,expected_digest=expected_digest),action)

 def _commit_prepared(self,session,scope_id,key,binding,plan,expected_digest,operation_id,*,_return_frame=False):
  if not self.store.db.in_transaction or self.store._transaction_token is None or self.store.db.execute('PRAGMA query_only').fetchone()[0]:fail('ADJUSTMENT_CONTEXT','Prepared composite execution requires the owning write transaction.')
  def result(state,items):
   return dict(schema='seraph.adjustment-composite-result/1',scope_id=scope_id,assessment_job_id=key,input_digest=expected_digest,state=state,items=items,
    knowledge_changed=any(i['changed'] for i in items),labels_changed=any(i.get('tag_change',{}).get('changed',False) for i in items),aliases_changed=any(i.get('alias_change',{}).get('changed',False) for i in items),model_called=False)
  if binding['interlock']['blocked'] or any(i['state']=='held' for i in binding['decisions']):return result('held',[])
  sources=[dict(r) for r in self.store.db.execute('SELECT * FROM sources WHERE scope_id=? ORDER BY rowid',(scope_id,))]
  source_revisions=self.store.db.execute('SELECT count(*) FROM source_revisions WHERE scope_id=?',(scope_id,)).fetchone()[0]
  source_writes=0;items=[];expected_entities=dict(binding['entities']);expected_tags=dict(binding['tags']);expected_aliases=dict(binding['aliases'])
  def metadata_source(system,identity,revision):
   row=self.store.db.execute('SELECT * FROM sources WHERE scope_id=? AND system=? AND external_id=?',(scope_id,system,identity)).fetchone()
   if row is None or row['current_revision']!=revision:fail('REVISION_CONFLICT','Metadata source differs from the exact native append.')
   current=dict(row);old=next((r for r in sources if r['system']==system and r['external_id']==identity),None)
   if old is not None:
    if current!={**old,'current_revision':revision}:fail('REVISION_CONFLICT','Existing metadata source identity changed.')
    old['current_revision']=revision
   else:sources.append(current)
  for decision in binding['decisions']:
   if decision['state']=='no_change':continue
   index=decision['change_index'];change=plan['proposal']['changes'][index];target=change['target'];patch=change['patch'];identity=target['id'];before=binding['entities'][identity];revision=target['revision'];op=digest(dict(operation_id=operation_id,target=target))
   name=patch.get('name',before['name']);description=patch.get('description',before['description']);type_key=patch.get('type_key',before['type_key'])
   if name!=before['name'] or description!=before['description']:
    value=self.store.revise_entity(session,scope_id,identity,name=name,description=description,expected_revision=revision,reason='Native reviewed composite metadata correction',operation_id='adjustment-composite-entity:'+op);revision=value['revision']
   if type_key!=before['type_key']:
    value=self.store.retype_entity(session,scope_id,identity,type_key=type_key,expected_revision=revision,reason='Native reviewed composite type correction',operation_id='adjustment-composite-type:'+op);revision=value['revision']
   final=self.store.get_entity(session,scope_id,identity)
   if any(final[k]!=v for k,v in dict(name=name,description=description,type_key=type_key,current_revision=revision,revision=revision,entity_id=identity,scope_id=scope_id).items()):fail('REVISION_CONFLICT','Composite entity revision differs from the intended native fields.')
   expected_entities[identity]=final
   item=dict(target=target,revision=revision,changed=revision!=target['revision'])
   for field,plans,api,method,system,summary,expected in (
    ('add_tags',binding['low_guards']['tag_plans'],KnowledgeViews(self.store),'tags_append',TAG_SYSTEM,tag_summary,expected_tags),
    ('add_aliases',binding['low_guards']['alias_plans'],EntityAliases(self.store),'append',ALIAS_SYSTEM,alias_summary,expected_aliases)):
    if index not in plans:continue
    planned=plans[index];kind='tag_change' if field=='add_tags' else 'alias_change';item[kind]=summary(planned)
    if planned['changed']:
     arguments=dict(entity_id=identity,expected_revision=planned['previous_revision'],reason='Native reviewed composite metadata completion',operation_id='adjustment-composite-'+field+':'+op)
     arguments['tags' if field=='add_tags' else 'aliases']=patch[field]
     actual=getattr(api,method)(session,scope_id,**arguments)
     if encode(actual)!=encode(planned):fail('REVISION_CONFLICT','Metadata append differs from the bound native plan.')
     metadata_source(system,identity,planned['revision']);source_writes+=1
    expected[identity]={k:planned[k] for k in ('entity_id','revision','tags' if field=='add_tags' else 'aliases')}
   items.append(item)
  for permission in ('read','write','work'):self.store._authorize(session,scope_id,permission,_fresh=True)
  for identity,expected in expected_entities.items():
   if self.store.get_entity(session,scope_id,identity)!=expected:fail('REVISION_CONFLICT','Entity changed during composite correction.')
  for identity,expected in expected_tags.items():
   if KnowledgeViews(self.store).tags_get(session,scope_id,entity_id=identity)!=expected:fail('REVISION_CONFLICT','Tags changed during composite correction.')
  for identity,expected in expected_aliases.items():
   if EntityAliases(self.store).get(session,scope_id,entity_id=identity)!=expected:fail('REVISION_CONFLICT','Aliases changed during composite correction.')
  expected_heads=[{**r,**({k:expected_entities[r['id']][k] for k in ('type_key','current_revision')} if r['id'] in expected_entities else {})} for r in binding['heads']]
  heads=[dict(r) for r in self.store.db.execute('SELECT id,current_revision,type_key FROM entities WHERE scope_id=? ORDER BY id LIMIT 10001',(scope_id,))]
  guard=protected(self.store,scope_id,session.principal_id,key);expected_guard={**binding['protected'],'sources':digest([digest(r) for r in sources])}
  if heads!=expected_heads or guard!=expected_guard:fail('REVISION_CONFLICT','Protected evidence or identity metadata changed during composite correction.')
  if self.store.db.execute('SELECT count(*) FROM source_revisions WHERE scope_id=?',(scope_id,)).fetchone()[0]!=source_revisions+source_writes:fail('REVISION_CONFLICT','Unexpected source revision was added during composite correction.')
  if note_preservation(self.store,session,scope_id,binding['members'])!=binding['notes'] or inspect_sync_interlock(self.store,scope_id,binding['members'])!=binding['interlock']:fail('REVISION_CONFLICT','Note synchronization changed during composite correction.')
  for index,original in binding['metadata_inventories'].items():
   change=plan['proposal']['changes'][index];metadata={k:v for k,v in change['patch'].items() if k in ('name','type_key')}
   if inventory(self.store,session,scope_id,change['target']['id'],metadata)!=original:fail('REVISION_CONFLICT','Metadata fact inventory changed during composite correction.')
  window=TemporalEligibility(self.store.clock())
  if any(not window.observe(t['fields']) for t in binding['low_guards']['context']['targets'] if t['kind']=='assertion'):fail('REVISION_CONFLICT','Evidence expired during composite correction.')
  value=result('completed',items)
  if _return_frame:return value,dict(protected=expected_guard,entities=expected_entities,tags=expected_tags,aliases=expected_aliases)
  return value
