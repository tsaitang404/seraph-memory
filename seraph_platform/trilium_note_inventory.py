"""Bounded local imported-note inventory for initial onboarding, never discovery."""
from .core import fail,PlatformError
from .decision_executor import DecisionExecutor
from .trilium_mapping import TriliumMapping


class TriliumNoteInventory:
 def __init__(self,store):self.store=store
 def list(self,session,scope_id,*,after='',limit=25):
  if type(limit) is not int or not 1<=limit<=100:fail('INPUT_INVALID','Use a page size from 1 to 100.')
  if not isinstance(after,str) or len(after)>500 or after!=after.strip():fail('INPUT_INVALID','Use the returned note cursor.')
  with self.store.transaction(read_only=True):
   self.store._admin(session);self.store._authorize(session,scope_id,'read')
   batch=self.store.db.execute("SELECT id,instance_id FROM import_batches WHERE scope_id=? AND state='committed'",(scope_id,)).fetchone()
   if batch is None:
    if after:fail('INPUT_INVALID','No imported note cursor exists in this scope.')
    return dict(instance_id=None,items=[],has_more=False,next_after=None,local_inventory_only=True,remote_observation_performed=False)
   if after and not self.store.db.execute('SELECT 1 FROM trilium_notes WHERE batch_id=? AND scope_id=? AND note_id=?',(batch['id'],scope_id,after)).fetchone():fail('INPUT_INVALID','Use a note cursor from this scoped import.')
   # Imported metadata can contain full private HTML. Extract only an optional,
   # small local title, never fetch variants/content just to populate a picker.
   rows=self.store.db.execute('''SELECT note_id,CASE WHEN length(CAST(metadata_json AS BLOB))<=65536
    THEN CASE WHEN json_valid(metadata_json) THEN json_extract(metadata_json,'$.variants[0].title') ELSE NULL END ELSE NULL END AS title
    FROM trilium_notes WHERE batch_id=? AND scope_id=? AND note_id>? ORDER BY note_id LIMIT ?''',(batch['id'],scope_id,after,limit+1)).fetchall()
   items=[];decisions=DecisionExecutor(self.store);mapping=TriliumMapping(self.store)
   for row in rows[:limit]:
    note=row['note_id']
    if self.store.db.execute("SELECT count(*) FROM trilium_bindings WHERE batch_id=? AND scope_id=? AND note_id=? AND target_kind='entity'",(batch['id'],scope_id,note)).fetchone()[0]>128:
     fail('TRILIUM_NOTE_INVENTORY_LIMIT','A note binding exceeds the complete identity budget.')
    binding=decisions.note_bindings(session,batch['id'],note)
    entity=binding['entity_ids'][0] if len(binding['entity_ids'])==1 else None
    name=self.store.get_entity(session,scope_id,entity)['name'] if entity else None
    title=row['title'] if isinstance(row['title'],str) and 0<len(row['title'])<=500 else note
    peers=self.store.db.execute('''SELECT id AS mapping_id,note_id FROM trilium_sync_maps WHERE scope_id=? AND instance_id=?
     AND (note_id=? OR entity_id=?) ORDER BY id LIMIT 129''',(scope_id,batch['instance_id'],note,entity)).fetchall()
    if len(peers)>128:fail('TRILIUM_NOTE_INVENTORY_LIMIT','Existing mappings exceed the complete reuse budget.')
    plans=self.store.db.execute('''SELECT a.id AS adoption_id,a.note_id,a.entity_id FROM trilium_adoptions a
     WHERE a.scope_id=? AND a.instance_id=? AND (a.note_id=? OR a.entity_id=?) AND NOT EXISTS
     (SELECT 1 FROM trilium_adoption_cancellations c WHERE c.adoption_id=a.id AND c.scope_id=a.scope_id)
     ORDER BY a.id LIMIT 2''',(scope_id,batch['instance_id'],note,entity)).fetchall()
    if len(plans)>1:fail('MAPPING_INTEGRITY','Multiple active onboarding plans require explicit reconciliation.')
    reasons=[];state='available'
    if peers:state='mapped'
    elif plans:state='existing_plan'
    elif binding['action'] in ('historical','retract','quarantined') or entity is None:state='needs_review';reasons.append('NOTE_BINDING_REVIEW_REQUIRED')
    else:
     try:mapping._writable(scope_id,dict(entity_id=entity,instance_id=batch['instance_id']),session=session)
     except PlatformError as error:state='needs_review';reasons.append(error.code)
    items.append(dict(note_id=note,title=title,instance_id=batch['instance_id'],entity_id=entity,entity_name=name,
     disposition=binding['action'],state=state,reason_codes=reasons,existing_mappings=[dict(peer) for peer in peers],
     existing_adoption=dict(plans[0]) if plans else None,identity_only=True,authorization_granted=False))
   return dict(instance_id=batch['instance_id'],items=items,has_more=len(rows)>limit,
    next_after=rows[limit-1]['note_id'] if len(rows)>limit else None,local_inventory_only=True,remote_observation_performed=False)
