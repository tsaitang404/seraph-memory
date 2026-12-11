"""Scoped identity-change metadata for native plugins; no reference rewrites."""
from .core import fail
from .entity_redirects import EntityRedirects
from .assertion_identity import _aliases


def identity_transition(store,scope,event_id):
 if not store.db.in_transaction:fail('ENTITY_REDIRECT_CONTEXT','Use the authorized plugin snapshot.')
 row=store.db.execute('''SELECT o.aggregate_id,r.revision,r.state,r.target_id,p.revision AS prior_revision,p.target_id AS previous_target_id
 FROM outbox o JOIN entity_redirect_revisions r ON r.scope_id=o.scope_id AND r.source_id=o.aggregate_id AND r.operation_id=o.operation_id
 LEFT JOIN entity_redirect_revisions p ON p.scope_id=r.scope_id AND p.source_id=r.source_id AND p.revision=r.revision-1
 WHERE o.scope_id=? AND o.event_id=? AND o.aggregate_type='entity' AND o.event_type='entity.identity_changed' ''',(scope,event_id)).fetchone()
 if row is None or (row['revision']>1 and row['prior_revision'] is None):
  fail('ENTITY_REDIRECT_INTEGRITY','Plugin identity event lacks its exact redirect history.')
 return {'schema':'seraph.plugin-identity-transition/1','source_id':row['aggregate_id'],'redirect_revision':row['revision'],
         'state':row['state'],'target_id':row['target_id'],'previous_target_id':row['previous_target_id'],
         'identity_verification_transferred':False}


def affected_entities(store,scope,event_id):
 transition=identity_transition(store,scope,event_id);resolver=EntityRedirects(store);entities=set()
 for key in {transition[field] for field in ('source_id','target_id','previous_target_id')}-{None}:
  entities.update(_aliases(store,scope,resolver._resolve_in_snapshot(scope,key)['canonical_id']))
 if len(entities)>1024:fail('PLUGIN_WORKLOAD_TOO_LARGE','Identity event exceeds complete plugin review limits.')
 return entities


def reviewed_entities(store,scope,event_id):
 """A completed review wakes every existing mapping in its current component."""
 if not store.db.in_transaction:fail('ENTITY_REDIRECT_CONTEXT','Use the authorized plugin snapshot.')
 row=store.db.execute('''SELECT m.entity_id,c.review_id,c.mapping_id,c.mapping_revision,c.principal_id,c.operation_id,r.content_digest FROM outbox o
 JOIN trilium_identity_review_confirmations c ON c.scope_id=o.scope_id AND c.mapping_id=o.aggregate_id
 AND c.mapping_revision=o.aggregate_revision AND c.operation_id=o.operation_id
 JOIN trilium_sync_maps m ON m.id=c.mapping_id AND m.scope_id=c.scope_id
 JOIN trilium_identity_reviews r ON r.id=c.review_id AND r.scope_id=c.scope_id
 WHERE o.scope_id=? AND o.event_id=? AND o.aggregate_type='trilium_mapping'
 AND o.event_type='trilium.identity_review_confirmed' ''',(scope,event_id)).fetchone()
 if row is None:fail('MAPPING_INTEGRITY','Plugin review event lacks its exact confirmation history.')
 from .sync_identity_interlock import confirmed_review_receipt
 if not confirmed_review_receipt(store,scope,review_id=row['review_id'],content_digest=row['content_digest'],
     mapping_id=row['mapping_id'],mapping_revision=row['mapping_revision'],principal_id=row['principal_id'],operation_id=row['operation_id']):
  fail('MAPPING_INTEGRITY','Plugin review event lacks its native confirmation receipt.')
 root=EntityRedirects(store)._resolve_in_snapshot(scope,row['entity_id'])['canonical_id']
 return _aliases(store,scope,root)
