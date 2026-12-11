"""Local sync identity fence; never move a note or rewrite a binding implicitly."""
import json
from .core import fail
from .entity_redirects import EntityRedirects
from .assertion_identity import _aliases


def identity_status(store,scope,entity,*,session=None,instance=None,mapping_id=None):
 if mapping_id is not None:
  mapped=store.db.execute('SELECT entity_id,instance_id FROM trilium_sync_maps WHERE id=? AND scope_id=?',(mapping_id,scope)).fetchone()
  if mapped is None:fail('NOT_FOUND','Mapping unavailable in this scope.')
  if mapped['entity_id']!=entity or mapped['instance_id']!=instance:
   fail('MAPPING_INTEGRITY','Check the exact existing mapping identity and instance.')
 resolution=EntityRedirects(store)._resolve_in_snapshot(scope,entity)
 aliases=_aliases(store,scope,resolution['canonical_id'])
 # Multiplicity is an identity decision even for an unmerged singleton. The
 # schema now permits multiple retained notes; it does not choose one to sync.
 peers=store.db.execute('''SELECT instance_id FROM trilium_sync_maps WHERE scope_id=?
  AND entity_id IN (SELECT value FROM json_each(?)) ORDER BY instance_id,id LIMIT 129''',(scope,json.dumps(sorted(aliases)))).fetchall()
 if len(peers)>128:fail('TRILIUM_IDENTITY_REVIEW_LIMIT','Mapping identity exceeds its complete inventory budget.')
 instances=[row['instance_id'] for row in peers]
 competing=len(set(instances))!=len(instances)
 # A previously rebound note cannot evade revalidation merely because a later
 # release makes its canonical root a singleton again.
 reviewed=store.db.execute('''SELECT 1 FROM trilium_sync_maps m
 JOIN trilium_identity_reviews r ON r.mapping_id=m.id AND r.scope_id=m.scope_id
 JOIN trilium_identity_review_confirmations c ON c.review_id=r.id AND c.scope_id=r.scope_id
 WHERE m.scope_id=? AND m.entity_id=? LIMIT 1''',(scope,resolution['canonical_id'])).fetchone()
 needed=len(aliases)>1 or reviewed is not None or competing
 blocked=resolution['redirected'] or needed;review=None
 if needed and not resolution['redirected'] and session is not None:
  from .trilium_sync_identity import admission
  review=admission(store,session,scope,resolution['canonical_id'],aliases,instance=instance,mapping_id=mapping_id)
  blocked=not review['resume_eligible']
 from .trilium_sync_pause import suspension
 pause=suspension(store,scope,aliases,instance=instance,mapping_id=mapping_id)
 if pause['paused']:blocked=True
 result={'resolution':resolution,'blocked':blocked,'component_size':len(aliases),'resume_eligible':not blocked}
 if pause['mappings']:result['sync_suspension']=pause
 if review is not None:result['admission']=review
 return result


def writable_identity(store,scope,entity,instance,*,session=None,mapping_id=None):
 status=identity_status(store,scope,entity,session=session,instance=instance,mapping_id=mapping_id)
 if status['blocked']:fail('TRILIUM_IDENTITY_REVIEW_REQUIRED','Review the current note role and identity before synchronization.')
 return status['resolution']
