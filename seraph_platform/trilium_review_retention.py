"""Immutable settled review history, never authorization for a later identity."""
import json
from .core import fail,digest
from .sync_identity_interlock import identity_review_interlock


def review_reference_contract(store,scope):
 if not store.db.in_transaction:fail('ENTITY_REDIRECT_CONTEXT','Inspect review history in an authorized snapshot.')
 count=store.db.execute('SELECT COUNT(*) FROM (SELECT 1 FROM trilium_identity_reviews WHERE scope_id=? LIMIT 1001)',(scope,)).fetchone()[0]
 if count>1000:fail('MERGE_PREVIEW_LIMIT','Review retention exceeds its complete history budget.')
 size=store.db.execute('''SELECT COALESCE(SUM(length(CAST(expected_content AS BLOB))+length(CAST(target_content AS BLOB))),0)
  FROM (SELECT expected_content,target_content FROM trilium_identity_reviews WHERE scope_id=? LIMIT 1001)''',(scope,)).fetchone()[0]
 if size>8*1024*1024:fail('MERGE_PREVIEW_LIMIT','Review retention exceeds its complete content budget.')
 rows=store.db.execute('SELECT * FROM trilium_identity_reviews WHERE scope_id=? ORDER BY id LIMIT 1001',(scope,)).fetchall()
 if len(rows)>1000:fail('MERGE_PREVIEW_LIMIT','Review retention exceeds its complete history budget.')
 reasons=set()
 def receipt(principal,operation,kind,payload,expected):
  row=store.db.execute('''SELECT o.input_digest,o.result_json FROM operations o JOIN scopes s ON s.workspace_id=o.workspace_id
   WHERE s.id=? AND o.principal_id=? AND o.operation_id=?''',(scope,principal,operation)).fetchone()
  if row is None or row['input_digest']!=digest(dict(kind=kind,scope_id=scope,payload=payload)):return False
  try:value=json.loads(row['result_json'])
  except (ValueError,TypeError):fail('MAPPING_INTEGRITY','Review retention receipt is invalid.')
  return isinstance(value,dict) and all(value.get(k)==v for k,v in expected.items())
 for row in rows:
  if digest([row['expected_content'],row['target_content']])!=row['content_digest']:fail('MAPPING_INTEGRITY','Retained review content differs from its fingerprint.')
  payload=dict(mapping_id=row['mapping_id'],expected_revision=row['mapping_revision'],plan_digest=row['plan_digest'],
   configuration_revision=row['configuration_revision'],decision_source_id=row['decision_source_id'],decision_source_revision=row['decision_source_revision'],reason=row['reason'])
  if not receipt(row['principal_id'],row['operation_id'],'trilium.identity_review_stage',payload,
    dict(review_id=row['id'],mapping_id=row['mapping_id'],state='staged',content_digest=row['content_digest'],remote_write_sent=False,sync_resumed=False)):
   reasons.add('REVIEW_NATIVE_STAGE_REQUIRED')
  cancelled=store.db.execute('SELECT * FROM trilium_identity_review_cancellations WHERE review_id=? AND scope_id=?',(row['id'],scope)).fetchone()
  confirmed=store.db.execute('SELECT 1 FROM trilium_identity_review_confirmations WHERE review_id=? AND scope_id=?',(row['id'],scope)).fetchone()
  if cancelled:
   if not receipt(cancelled['principal_id'],cancelled['operation_id'],'trilium.identity_review_cancel',
     dict(review_id=row['id'],expected_content_digest=row['content_digest'],reason=cancelled['reason']),
     dict(review_id=row['id'],state='cancelled',remote_write_sent=False,sync_resumed=False)):
    reasons.add('REVIEW_NATIVE_CANCELLATION_REQUIRED')
  elif not confirmed:reasons.add('REVIEW_NOT_SETTLED')
  elif not store.db.execute('SELECT 1 FROM trilium_identity_review_attempts WHERE review_id=? AND scope_id=?',(row['id'],scope)).fetchone():
   reasons.add('REVIEW_NATIVE_CONFIRMATION_REQUIRED')
 if identity_review_interlock(store,scope):reasons.add('REVIEW_REMOTE_EFFECT_UNRESOLVED')
 return dict(schema='seraph.review-reference-contract/1',supported=not reasons,complete=True,rows=len(rows),
  reason_codes=sorted(reasons),history_rewritten=False,identity_approval_transferred=False)
