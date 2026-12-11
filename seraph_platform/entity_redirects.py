"""Bounded canonical-ID resolution for the versioned redirect storage contract.

Core65 supplies storage; no public redirect writer is enabled here. Callers must not
silently fall back to the requested ID when the storage contract is absent.
"""
from .core import fail,text


class EntityRedirects:
 MAX_HOPS=32
 def __init__(self,store):self.store=store

 def resolve(self,session,scope_id,*,entity_id):
  requested=text(entity_id,'entity_id')
  with self.store.transaction(read_only=True):
   self.store._authorize(session,scope_id,'read')
   if not self.store.db.execute('PRAGMA query_only').fetchone()[0]:
    fail('ENTITY_REDIRECT_CONTEXT','Use an independent read-only resolution snapshot.')
   return self._resolve_in_snapshot(scope_id,requested)

 def _resolve_in_snapshot(self,scope_id,requested):
  # Internal only: caller already authorized this snapshot for its operation.
  # A write command may resolve before mutation; public resolve stays read-only.
  if not self.store.db.in_transaction:
   fail('ENTITY_REDIRECT_CONTEXT','Canonical resolution requires an authorized transaction.')
  present={r[0] for r in self.store.db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name IN ('entity_redirect_heads','entity_redirect_revisions')")}
  if present!={'entity_redirect_heads','entity_redirect_revisions'}:
   fail('ENTITY_REDIRECTS_UNAVAILABLE','Redirect storage is not enabled; do not infer an unchanged identity.')
  current=requested;seen=set();path=[]
  for depth in range(self.MAX_HOPS+1):
   if current in seen:fail('ENTITY_REDIRECT_INTEGRITY','Entity redirect cycle prevents canonical resolution.')
   seen.add(current)
   # Scope authorization precedes all existence checks. Never read names or
   # transfer trust/acceptance merely because an identity redirects.
   entity=self.store.db.execute('SELECT current_revision FROM entities WHERE id=? AND scope_id=?',(current,scope_id)).fetchone()
   if entity is None:
    fail('NOT_FOUND' if depth==0 else 'ENTITY_REDIRECT_INTEGRITY','A scoped entity is unavailable.')
   head=self.store.db.execute('''SELECT h.scope_id,h.revision,r.scope_id AS record_scope,r.target_id,r.state
     FROM entity_redirect_heads h LEFT JOIN entity_redirect_revisions r
     ON r.source_id=h.source_id AND r.revision=h.revision
     WHERE h.source_id=?''',(current,)).fetchone()
   if head is None:
    return self._result(requested,current,entity[0],path)
   if head['scope_id']!=scope_id or head['record_scope']!=scope_id or head['state'] not in ('active','released'):
    fail('ENTITY_REDIRECT_INTEGRITY','Entity redirect head is incomplete or outside the scope.')
   if head['state']=='released':
    if head['target_id'] is not None:fail('ENTITY_REDIRECT_INTEGRITY','Released redirect retains an invalid target.')
    path.append({'source_id':current,'target_id':None,'revision':head['revision'],'state':'released'})
    return self._result(requested,current,entity[0],path)
   if not isinstance(head['target_id'],str) or not head['target_id']:
    fail('ENTITY_REDIRECT_INTEGRITY','Active redirect has no target.')
   if depth==self.MAX_HOPS:fail('ENTITY_REDIRECT_LIMIT','Canonical resolution exceeds its complete-chain budget.')
   path.append({'source_id':current,'target_id':head['target_id'],'revision':head['revision'],'state':'active'})
   current=head['target_id']
 def _append_in_transaction(self,session,scope_id,*,source_id,target_id,state,expected_redirect_revision,expected_source_revision,expected_target_revision,reason,operation_id):
  """Core-only building block for a future atomic merge/compensation command.

  No standalone tool: caller owns reference changes and the operation receipt.
  """
  from .core import revision
  if not self.store.db.in_transaction or self.store._transaction_token is None or self.store.db.execute('PRAGMA query_only').fetchone()[0]:
   fail('ENTITY_REDIRECT_CONTEXT','Use the enclosing managed write transaction.')
  self.store._admin(session);self.store._authorize(session,scope_id,'write')
  source_id=text(source_id,'source_id');reason=text(reason,'reason',2000);operation_id=text(operation_id,'operation_id')
  expected_redirect_revision=revision(expected_redirect_revision,zero=True)
  source=self.store.get_entity(session,scope_id,source_id)
  if source['current_revision']!=revision(expected_source_revision):fail('REVISION_CONFLICT','Source entity changed.')
  head=self.store.db.execute('SELECT revision FROM entity_redirect_heads WHERE source_id=? AND scope_id=?',(source_id,scope_id)).fetchone()
  if (head[0] if head else 0)!=expected_redirect_revision:fail('REVISION_CONFLICT','Identity redirect changed.')
  existing=self._resolve_in_snapshot(scope_id,source_id)
  if state=='active':
   target_id=text(target_id,'target_id')
   target=self.store.get_entity(session,scope_id,target_id)
   if target['current_revision']!=revision(expected_target_revision):fail('REVISION_CONFLICT','Target entity changed.')
   if existing['redirected'] or target_id==source_id or self._resolve_in_snapshot(scope_id,target_id)['canonical_id']!=target_id:
    fail('IDENTITY_REVIEW_REQUIRED','Use distinct, unredirected canonical endpoints.')
   if source['type_key']!=target['type_key']:fail('IDENTITY_REVIEW_REQUIRED','Review incompatible entity types before an identity transition.')
  elif state=='released':
   if target_id is not None or expected_target_revision is not None or not existing['redirected']:fail('INPUT_INVALID','Release only an active redirect without a new target.')
  else:fail('INPUT_INVALID','Use active or released identity state.')
  from .sync_identity_interlock import inspect_sync_interlock
  interlock=inspect_sync_interlock(self.store,scope_id,[source_id]+([target_id] if target_id else []))
  if interlock['blocked']:fail('SYNC_IDENTITY_IN_FLIGHT','Reconcile attempted sync effects before changing identity.')
  next_revision=expected_redirect_revision+1
  self.store.db.execute('INSERT INTO entity_redirect_revisions VALUES (?,?,?,?,?,?,?,?)',(source_id,scope_id,next_revision,target_id,state,reason,operation_id,self.store.clock()))
  if head:self.store.db.execute('UPDATE entity_redirect_heads SET revision=? WHERE source_id=?',(next_revision,source_id))
  else:self.store.db.execute('INSERT INTO entity_redirect_heads VALUES (?,?,?)',(source_id,scope_id,next_revision))
  self.store._event(scope_id,'entity',source_id,source['current_revision'],'entity.identity_changed',operation_id)
  return {'source_id':source_id,'target_id':target_id,'redirect_revision':next_revision,'state':state,'merge_complete':False}

 def _restore_released_in_transaction(self,session,scope_id,*,source_id,target_id,expected_redirect_revision,
       released_operation_id,expected_source_revision,expected_target_revision,expected_target_path_digest,reason,operation_id):
  """Restore only the exact direct edge immediately preceding a native release.

  The enclosing compensation command owns the full component/knowledge guard.
  A target may still be an alias: its exact current path is independently bound.
  This is not a generic writer for new alias-to-alias edges.
  """
  from .core import revision,digest
  if not self.store.db.in_transaction or self.store._transaction_token is None or self.store.db.execute('PRAGMA query_only').fetchone()[0]:
   fail('ENTITY_REDIRECT_CONTEXT','Use the enclosing managed compensation transaction.')
  self.store._admin(session)
  for permission in ('read','write','accept'):self.store._authorize(session,scope_id,permission)
  from .alias_partition_checkpoint import history_intact
  if not history_intact(self.store):fail('ALIAS_REDIRECT_HISTORY_REQUIRED','Exact immutable native alias history is required.')
  source_id=text(source_id,'source_id');target_id=text(target_id,'target_id')
  expected=revision(expected_redirect_revision);released_operation_id=text(released_operation_id,'released_operation_id')
  operation_id=text(operation_id,'operation_id');reason=text(reason,'reason',2000)
  source=self.store.get_entity(session,scope_id,source_id);target=self.store.get_entity(session,scope_id,target_id)
  if source['current_revision']!=revision(expected_source_revision) or target['current_revision']!=revision(expected_target_revision):
   fail('REVISION_CONFLICT','An original alias endpoint changed.')
  head=self.store.db.execute('SELECT revision FROM entity_redirect_heads WHERE scope_id=? AND source_id=?',(scope_id,source_id)).fetchone()
  released=self.store.db.execute('SELECT * FROM entity_redirect_revisions WHERE scope_id=? AND source_id=? AND revision=?',
      (scope_id,source_id,expected)).fetchone()
  original=self.store.db.execute('SELECT * FROM entity_redirect_revisions WHERE scope_id=? AND source_id=? AND revision=?',
      (scope_id,source_id,expected-1)).fetchone()
  if (head is None or head[0]!=expected or released is None or released['state']!='released'
      or released['target_id'] is not None or released['operation_id']!=released_operation_id
      or original is None or original['state']!='active' or original['target_id']!=target_id):
   fail('REVISION_CONFLICT','Restore only the exact edge preceding the unchanged original release.')
  path=self._resolve_in_snapshot(scope_id,target_id)
  if digest(path['path'])!=text(expected_target_path_digest,'expected_target_path_digest',64):
   fail('REVISION_CONFLICT','The original target path changed before restoration.')
  if (source_id==target_id or path['canonical_id']==source_id
      or self._resolve_in_snapshot(scope_id,source_id)['canonical_id']!=source_id):
   fail('IDENTITY_REVIEW_REQUIRED','Restoration must not introduce a cycle or replace a later alias.')
  if source['type_key']!=target['type_key']:fail('IDENTITY_REVIEW_REQUIRED','Original endpoint types no longer agree.')
  from .sync_identity_interlock import inspect_sync_interlock
  if inspect_sync_interlock(self.store,scope_id,[source_id,target_id])['blocked']:
   fail('SYNC_IDENTITY_IN_FLIGHT','Reconcile attempted effects before restoring identity.')
  next_revision=expected+1
  self.store.db.execute('INSERT INTO entity_redirect_revisions VALUES (?,?,?,?,?,?,?,?)',
      (source_id,scope_id,next_revision,target_id,'active',reason,operation_id,self.store.clock()))
  self.store.db.execute('UPDATE entity_redirect_heads SET revision=? WHERE scope_id=? AND source_id=?',(next_revision,scope_id,source_id))
  self._resolve_in_snapshot(scope_id,source_id)  # Enforce the complete hop/cycle budget before acknowledgement.
  self.store._event(scope_id,'entity',source_id,source['current_revision'],'entity.identity_changed',operation_id)
  return dict(source_id=source_id,target_id=target_id,redirect_revision=next_revision,state='active',
      original_redirect_revision=expected-1,identity_verification_transferred=False)

 @staticmethod
 def _result(requested,canonical,revision,path):
  return {'schema':'seraph.entity-resolution/1','requested_id':requested,'canonical_id':canonical,
          'canonical_revision':revision,'redirected':requested!=canonical,'path':path,
          'identity_verification_transferred':False,'snapshot_only':True}
