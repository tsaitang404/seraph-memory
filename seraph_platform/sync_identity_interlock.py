"""Conservative local proof of pending sync effects, no remote calls.

A negative observation is not proof that a timed-out remote request settled.
Only a validated durable confirmation retires an attempted push/adoption.
"""
import json
from .core import fail,digest
from .entity_redirects import EntityRedirects
from .assertion_identity import _aliases


def inspect_sync_interlock(store,scope,entities):
 if not store.db.in_transaction:fail('ENTITY_REDIRECT_CONTEXT','Use an authorized transaction for the sync interlock.')
 resolver=EntityRedirects(store);component=set()
 for entity in entities:
  component.update(_aliases(store,scope,resolver._resolve_in_snapshot(scope,entity)['canonical_id']))
 if len(component)>1024:fail('MERGE_PREVIEW_LIMIT','Identity component exceeds the complete sync interlock budget.')
 encoded=json.dumps(sorted(component));push=[];adoptions=[]
 if store.db.execute('''SELECT 1 FROM trilium_push_attempts a JOIN trilium_write_intents i ON i.id=a.intent_id
  JOIN trilium_sync_maps m ON m.id=i.mapping_id WHERE m.entity_id IN (SELECT value FROM json_each(?))
  AND (a.scope_id<>? OR i.scope_id<>? OR m.scope_id<>?) LIMIT 1''',(encoded,scope,scope,scope)).fetchone():fail('MAPPING_INTEGRITY','Cross-scope sync attempt prevents a complete interlock.')
 if store.db.execute('''SELECT 1 FROM trilium_adoption_attempts a JOIN trilium_adoptions d ON d.id=a.adoption_id
  WHERE d.entity_id IN (SELECT value FROM json_each(?)) AND (a.scope_id<>? OR d.scope_id<>?) LIMIT 1''',(encoded,scope,scope)).fetchone():fail('MAPPING_INTEGRITY','Cross-scope adoption attempt prevents a complete interlock.')
 rows=store.db.execute('''SELECT a.id,a.intent_id,i.mapping_id,i.mapping_revision FROM trilium_push_attempts a
 JOIN trilium_write_intents i ON i.id=a.intent_id AND i.scope_id=a.scope_id
 JOIN trilium_sync_maps m ON m.id=i.mapping_id AND m.scope_id=i.scope_id
 WHERE a.scope_id=? AND m.entity_id IN (SELECT value FROM json_each(?)) ORDER BY a.id LIMIT 1001''',(scope,encoded)).fetchall()
 if len(rows)>1000:fail('MERGE_PREVIEW_LIMIT','Push attempt inventory exceeds its complete-check budget.')
 confirmed={}
 for row in rows:
  intent=row['intent_id']
  if intent not in confirmed:
   fingerprint=digest({'kind':'trilium.confirm_push','scope_id':scope,'payload':{'intent_id':intent}})
   receipts=store.db.execute('''SELECT o.result_json FROM operations o JOIN scopes s ON s.workspace_id=o.workspace_id
    WHERE s.id=? AND o.input_digest=? LIMIT 101''',(scope,fingerprint)).fetchall()
   if len(receipts)>100:fail('MERGE_PREVIEW_LIMIT','Confirmation receipt inventory exceeds its complete-check budget.')
   valid=False
   for receipt in receipts:
    try:value=json.loads(receipt[0])
    except (ValueError,TypeError):fail('MAPPING_INTEGRITY','Sync confirmation receipt is invalid.')
    if not isinstance(value,dict):fail('MAPPING_INTEGRITY','Sync confirmation receipt is invalid.')
    revision=value.get('revision')
    if (value.get('intent_id')==intent and value.get('state')=='confirmed' and value.get('baseline_advanced') is True
        and value.get('mapping_id')==row['mapping_id'] and type(revision) is int and revision>row['mapping_revision']
        and store.db.execute('SELECT 1 FROM trilium_sync_baselines WHERE scope_id=? AND mapping_id=? AND revision=?',(scope,row['mapping_id'],revision)).fetchone()):valid=True
   confirmed[intent]=valid
  if not confirmed[intent]:push.append(row['id'])
 rows=store.db.execute('''SELECT a.id,a.adoption_id,d.entity_id,d.instance_id,d.note_id,d.document_json,
 c.adoption_id AS confirmation_id,c.scope_id AS confirmation_scope,c.remote_blob_id,
 m.scope_id AS mapping_scope,m.entity_id AS mapped_entity,m.instance_id AS mapped_instance,m.note_id AS mapped_note,
 b.remote_revision AS baseline_remote,b.document_json AS baseline_document
 FROM trilium_adoption_attempts a
 JOIN trilium_adoptions d ON d.id=a.adoption_id AND d.scope_id=a.scope_id
 LEFT JOIN trilium_adoption_confirmations c ON c.adoption_id=d.id
 LEFT JOIN trilium_sync_maps m ON m.id=c.mapping_id
 LEFT JOIN trilium_sync_baselines b ON b.mapping_id=m.id AND b.scope_id=m.scope_id AND b.revision=1
 WHERE a.scope_id=? AND d.entity_id IN (SELECT value FROM json_each(?))
 ORDER BY a.id LIMIT 1001''',(scope,encoded)).fetchall()
 if len(rows)>1000:fail('MERGE_PREVIEW_LIMIT','Adoption attempt inventory exceeds its complete-check budget.')
 for row in rows:
  if row['confirmation_id'] is None:adoptions.append(row['id']);continue
  if (row['confirmation_scope']!=scope or row['mapping_scope']!=scope or row['mapped_entity']!=row['entity_id']
      or row['mapped_instance']!=row['instance_id'] or row['mapped_note']!=row['note_id']
      or row['baseline_remote']!=row['remote_blob_id'] or row['baseline_document']!=row['document_json']):
   fail('MAPPING_INTEGRITY','Adoption confirmation does not match its original note identity and baseline.')
 reviews=identity_review_interlock(store,scope,component)
 return {'schema':'seraph.identity-sync-interlock/1','complete':True,'component_entities':len(component),
         'unresolved_push_attempt_ids':push,'unresolved_adoption_attempt_ids':adoptions,
         'unresolved_identity_review_attempt_ids':reviews,
         'blocked':bool(push or adoptions or reviews),'remote_observation_performed':False,
         'negative_observation_proves_settlement':False}


def identity_review_interlock(store,scope,entities=None):
 """Only exact confirmed baseline history retires a one-shot identity attempt."""
 if not store.db.in_transaction:fail('ENTITY_REDIRECT_CONTEXT','Use an authorized transaction for the sync interlock.')
 args=[scope];where=''
 if entities is not None:
  encoded=json.dumps(sorted(entities))
  where=' AND (r.original_entity_id IN (SELECT value FROM json_each(?)) OR r.canonical_entity_id IN (SELECT value FROM json_each(?)))'
  args.extend([encoded,encoded])
 rows=store.db.execute('''SELECT a.id,a.scope_id AS attempt_scope,r.id AS review_id,r.content_digest,r.scope_id,r.mapping_id,r.mapping_revision,
 r.instance_id,r.note_id,r.canonical_entity_id,r.document_json,r.manual_hash,
 c.review_id AS confirmation_id,c.scope_id AS confirmation_scope,c.mapping_id AS confirmed_mapping,
 c.mapping_revision AS confirmed_revision,c.remote_blob_id,c.principal_id,c.operation_id,
 m.scope_id AS mapping_scope,m.instance_id AS mapped_instance,m.note_id AS mapped_note,
 b.document_json AS baseline_document,b.manual_hash AS baseline_manual,b.remote_revision AS baseline_remote
 FROM trilium_identity_review_attempts a JOIN trilium_identity_reviews r ON r.id=a.review_id
 LEFT JOIN trilium_identity_review_confirmations c ON c.review_id=r.id
 LEFT JOIN trilium_sync_maps m ON m.id=r.mapping_id
 LEFT JOIN trilium_sync_baselines b ON b.mapping_id=c.mapping_id AND b.revision=c.mapping_revision AND b.scope_id=c.scope_id
 WHERE (r.scope_id=? OR a.scope_id=?)'''+where+' ORDER BY a.id LIMIT 1001',
 (args[0],args[0],*args[1:])).fetchall()
 if len(rows)>1000:fail('MERGE_PREVIEW_LIMIT','Identity review attempts exceed the complete-check budget.')
 pending=[]
 for row in rows:
  if row['attempt_scope']!=scope or row['scope_id']!=scope:fail('MAPPING_INTEGRITY','Identity review attempt scope changed.')
  if row['confirmation_id'] is None:pending.append(row['id']);continue
  if (row['confirmation_scope']!=scope or row['mapping_scope']!=scope or row['confirmed_mapping']!=row['mapping_id']
      or row['confirmed_revision']!=row['mapping_revision']+1 or row['mapped_instance']!=row['instance_id']
      or row['mapped_note']!=row['note_id'] or row['baseline_document']!=row['document_json']
      or row['baseline_manual']!=row['manual_hash'] or row['baseline_remote']!=row['remote_blob_id']):
   fail('MAPPING_INTEGRITY','Identity review confirmation differs from its exact note baseline.')
  if not confirmed_review_receipt(store,scope,review_id=row['review_id'],content_digest=row['content_digest'],
      mapping_id=row['mapping_id'],mapping_revision=row['confirmed_revision'],principal_id=row['principal_id'],operation_id=row['operation_id']):
   pending.append(row['id'])
 return pending


def confirmed_review_receipt(store,scope,*,review_id,content_digest,mapping_id,mapping_revision,principal_id,operation_id):
 """Confirmation rows alone cannot retire uncertainty or grant admission."""
 receipt=store.db.execute('''SELECT o.input_digest,o.result_json FROM operations o JOIN scopes s ON s.workspace_id=o.workspace_id
  WHERE s.id=? AND o.principal_id=? AND o.operation_id=?''',(scope,principal_id,operation_id)).fetchone()
 expected=digest({'kind':'trilium.identity_review_confirm','scope_id':scope,
  'payload':{'review_id':review_id,'expected_content_digest':content_digest}})
 if receipt is None or receipt['input_digest']!=expected:return False
 try:value=json.loads(receipt['result_json'])
 except (ValueError,TypeError):fail('MAPPING_INTEGRITY','Review receipt is invalid.')
 if (not isinstance(value,dict) or value.get('state')!='confirmed' or value.get('review_id')!=review_id
     or value.get('mapping_id')!=mapping_id or value.get('mapping_revision')!=mapping_revision):
  fail('MAPPING_INTEGRITY','Review receipt differs from its exact confirmation.')
 return True
