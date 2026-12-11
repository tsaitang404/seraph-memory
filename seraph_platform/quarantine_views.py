"""Local review pickers and bounded native receipt verification; no release."""
import json
import re
from .core import fail
from .legacy_access import LegacyAccess
from .entity_redirects import EntityRedirects


def cursor(value):
 if not isinstance(value,str) or len(value)>500 or value!=value.strip():fail('INPUT_INVALID','Use the returned review cursor.')
 return value


def page_size(value):
 if type(value) is not int or not 1<=value<=100:fail('INPUT_INVALID','Use a page size from 1 to 100.')
 return value


def resolution_status(store,batch,hold,source,head):
 row=store.db.execute('SELECT * FROM migration_review_resolutions WHERE batch_id=? AND scope_id=? AND review_id=?',
  (batch['id'],batch['scope_id'],hold['review_id'])).fetchone()
 if row is None:return None
 args=(batch['workspace_id'],row['principal_id'],row['operation_id'])
 size=store.db.execute('SELECT length(CAST(result_json AS BLOB)) FROM operations WHERE workspace_id=? AND principal_id=? AND operation_id=?',args).fetchone()
 if size is None:fail('MAPPING_INTEGRITY','The recorded resolution lacks its original operation receipt.')
 if size[0]>65536:fail('QUARANTINE_VIEW_LIMIT','The complete resolution receipt exceeds its review budget.')
 receipt=store.db.execute('SELECT input_digest,result_json FROM operations WHERE workspace_id=? AND principal_id=? AND operation_id=?',args).fetchone()
 try:value=json.loads(receipt['result_json'])
 except (ValueError,TypeError,RecursionError):fail('MAPPING_INTEGRITY','The original resolution receipt is invalid.')
 if (not isinstance(value,dict) or value.get('review_id')!=hold['review_id'] or value.get('disposition')!=row['disposition']
     or any(value.get(key) is not expected for key,expected in (('knowledge_accepted',False),('automatic_processing_started',False),('old_sync_intents_reusable',False),('fresh_read_required',True)))
     or type(value.get('paused_claim_revisions')) is not int or value['paused_claim_revisions']<0
     or not isinstance(value.get('decision'),dict) or not re.fullmatch('[0-9a-f]{64}',receipt['input_digest'])):
  fail('MAPPING_INTEGRITY','The resolution differs from its native execution receipt.')
 decision=value['decision']
 if row['disposition']=='independent_entity':
  event_id=decision.get('event_id')
  if decision.get('review_id')!=hold['review_id'] or decision.get('registered') is not True:fail('MAPPING_INTEGRITY','The independent registration receipt is incomplete.')
 else:
  events=decision.get('events')
  if not isinstance(events,dict) or set(events)!={hold['review_id']} or decision.get('applied') is not True:fail('MAPPING_INTEGRITY','The resolution event receipt is incomplete.')
  event_id=events[hold['review_id']]
 if not isinstance(event_id,str):fail('MAPPING_INTEGRITY','A native resolution event is required.')
 event=store.db.execute('SELECT document_digest,principal_id,action FROM migration_decision_events WHERE id=? AND batch_id=? AND scope_id=? AND review_id=?',
  (event_id,batch['id'],batch['scope_id'],hold['review_id'])).fetchone()
 if event is None or event['document_digest']!=row['document_digest'] or event['principal_id']!=row['principal_id'] or event['action']!=('bind_entity' if row['disposition']=='independent_entity' else row['disposition']) or row['record_digest']!=hold['record_digest'] or row['source_id']!=hold['source_id']:
  fail('MAPPING_INTEGRITY','The original resolution and immutable decision event differ.')
 current_source=source[0] if source else None
 return dict(operation_id=row['operation_id'],principal_id=row['principal_id'],operation_input_digest=receipt['input_digest'],
  document_digest=row['document_digest'],source_revision=row['source_revision'],event_id=event_id,
  current_source_matches=row['source_revision']==current_source,current_head_matches=bool(head and head['id']==event_id),
  historical_receipt_only=True,receipt=value)


class QuarantineViews:
 def __init__(self,store):self.store=store
 def inventory(self,session,scope_id,*,after='',limit=25):
  cursor(after);page_size(limit)
  with self.store.transaction(read_only=True):
   self.store._admin(session);self.store._authorize(session,scope_id,'read')
   batch=self.store.db.execute("SELECT instance_id FROM import_batches WHERE scope_id=? AND state='committed'",(scope_id,)).fetchone()
   if batch is None:
    if after:fail('INPUT_INVALID','No imported review cursor exists in this scope.')
    return dict(schema='seraph.quarantine-inventory/1',scope_id=scope_id,instance_id=None,items=[],total=0,unresolved_total=0,resolved_total=0,next_after=None,local_inventory_only=True,remote_observation_performed=False)
   if after and not self.store.db.execute('SELECT 1 FROM migration_review_holds WHERE scope_id=? AND review_id=?',(scope_id,after)).fetchone():fail('INPUT_INVALID','Use a review cursor from this scope.')
   from .migration_quarantine import MigrationQuarantine
   page=MigrationQuarantine(self.store).list(session,scope_id,instance_id=batch['instance_id'],after=after or None,limit=limit)
   return dict(page,schema='seraph.quarantine-inventory/1',scope_id=scope_id,instance_id=batch['instance_id'],local_inventory_only=True,remote_observation_performed=False)
 def targets(self,session,scope_id,*,instance_id,after='',limit=25):
  cursor(after);page_size(limit)
  with self.store.transaction(read_only=True):
   self.store._admin(session);self.store._authorize(session,scope_id,'read');access=LegacyAccess(self.store);batch=access._batch(session,scope_id,instance_id)
   if after and not self.store.db.execute("SELECT 1 FROM legacy_refs WHERE batch_id=? AND scope_id=? AND kind='entity' AND legacy_id=?",(batch['id'],scope_id,after)).fetchone():fail('INPUT_INVALID','Use an entity cursor from this import.')
   rows=self.store.db.execute("SELECT legacy_id,count(*) AS refs FROM legacy_refs WHERE batch_id=? AND scope_id=? AND kind='entity' AND legacy_id>? GROUP BY legacy_id ORDER BY legacy_id LIMIT ?",(batch['id'],scope_id,after,limit+1)).fetchall();items=[]
   for row in rows[:limit]:
    if row['refs']>128:fail('QUARANTINE_VIEW_LIMIT','An existing entity mapping exceeds the complete review budget.')
    targets=access.resolve(session,scope_id,instance_id=batch['instance_id'],kind='entity',legacy_id=row['legacy_id'])['targets']
    target=targets[0] if len(targets)==1 and targets[0]['kind']=='entity' else None
    reasons=[];record=None;canonical=None
    if target is None:reasons.append('MAPPING_AMBIGUOUS')
    else:
     record=self.store.get_entity(session,scope_id,target['id']);canonical=EntityRedirects(self.store)._resolve_in_snapshot(scope_id,target['id'])['canonical_id']
     if canonical!=target['id']:reasons.append('CANONICAL_IDENTITY_REVIEW_REQUIRED')
    items.append(dict(legacy_entity_id=row['legacy_id'],entity_id=record['entity_id'] if record else None,entity_revision=record['current_revision'] if record else None,
     name=record['name'] if record else None,type_key=record['type_key'] if record else None,canonical_id=canonical,eligible=not reasons,reasons=reasons))
   return dict(schema='seraph.quarantine-targets/1',scope_id=scope_id,instance_id=batch['instance_id'],items=items,has_more=len(rows)>limit,
    next_after=rows[limit-1]['legacy_id'] if len(rows)>limit else None,identity_inferred=False,authorization_granted=False)
