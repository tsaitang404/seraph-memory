"""Native choice ledger. Recording never releases sync/identity fences."""
import json
import hashlib
import sqlite3
from contextlib import closing
from functools import lru_cache
from pathlib import Path
from .core import fail,digest,encode,text,revision
from .privacy import credential_like


@lru_cache(maxsize=1)
def schema():
 with closing(sqlite3.connect(':memory:')) as db:
  db.executescript(Path(__file__).with_name('migration_v70.sql').read_text())
  return dict(db.execute('SELECT name,sql FROM sqlite_master WHERE sql IS NOT NULL'))


def verify_schema(store):
 actual=dict(store.db.execute('SELECT name,sql FROM sqlite_master WHERE sql IS NOT NULL'))
 if any(actual.get(key)!=value for key,value in schema().items()):fail('SCHEMA_VERSION','Note selection history schema is missing or incompatible.')


def _result(scope,root,instance,version,action,preferred,basis=None):
 result=dict(schema='seraph.trilium-note-selection-receipt/2' if basis is not None else 'seraph.trilium-note-selection-receipt/1',scope_id=scope,canonical_entity_id=root,instance_id=instance,
  revision=version,action=action,preferred_mapping_id=preferred,choice_saved=True,synchronization_resumed=False,
  mappings_rewritten=False,notes_deleted=False,authorization_granted=False)
 if basis is not None:result['basis_digest']=digest(basis)
 return result


class NoteSelections:
 def __init__(self,store):self.store=store
 def select(self,session,scope_id,*,mapping_id,expected_revision,preferred_mapping_id,preview_digest,
   expected_selection_revision,decision_source_id,decision_source_revision,reason,operation_id,confirm_selection=False):
  # A different HTTP thread's transaction is not this caller's nested context.
  # This local-only command may wait for the owning connection before checking.
  with self.store._lock:
   return self._record_local(session,scope_id,mapping_id=mapping_id,expected_revision=expected_revision,preferred_mapping_id=preferred_mapping_id,
    preview_digest=preview_digest,expected_selection_revision=expected_selection_revision,decision_source_id=decision_source_id,
    decision_source_revision=decision_source_revision,reason=reason,operation_id=operation_id,confirm_selection=confirm_selection)
 def cancel(self,session,scope_id,*,canonical_entity_id,instance_id,expected_selection_revision,reason,operation_id,confirm_cancel=False):
  with self.store._lock:
   return self._cancel_local(session,scope_id,canonical_entity_id=canonical_entity_id,instance_id=instance_id,
    expected_selection_revision=expected_selection_revision,reason=reason,operation_id=operation_id,confirm_cancel=confirm_cancel)
 def _authority(self,session,scope):
  self.store._admin(session)
  for permission in ('read','write','accept'):self.store._authorize(session,scope,permission)
 def _history(self,scope,root,instance):
  verify_schema(self.store);db=self.store.db;args=(scope,root,instance)
  sizes=db.execute('SELECT length(CAST(request_json AS BLOB))+length(CAST(plan_json AS BLOB)) FROM trilium_note_selection_revisions WHERE scope_id=? AND canonical_entity_id=? AND instance_id=? LIMIT 1001',args).fetchall()
  if len(sizes)>1000 or sum(row[0] for row in sizes)>8*1024*1024:fail('TRILIUM_IDENTITY_REVIEW_LIMIT','Selection history exceeds the complete retention budget.')
  rows=db.execute('SELECT * FROM trilium_note_selection_revisions WHERE scope_id=? AND canonical_entity_id=? AND instance_id=? ORDER BY revision',args).fetchall()
  used=sum(row[0] for row in sizes);previous=None;latest=None;fingerprints=[]
  for index,row in enumerate(rows,1):
   if row['revision']!=index or (row['action']=='cancel' and (previous is None or previous['action']!='select')):fail('MAPPING_INTEGRITY','Selection history is incomplete.')
   try:request=json.loads(row['request_json']);plan=json.loads(row['plan_json'])
   except (ValueError,TypeError,RecursionError):fail('MAPPING_INTEGRITY','Selection history document is invalid.')
   if not isinstance(request,dict) or not isinstance(plan,dict) or not isinstance(plan.get('mapping'),dict) or (plan.get('_choice_basis') is not None and not isinstance(plan['_choice_basis'],dict)):fail('MAPPING_INTEGRITY','Selection history context is invalid.')
   expected=_result(scope,root,instance,index,row['action'],row['preferred_mapping_id'],plan.get('_choice_basis'))
   receipt=db.execute('''SELECT o.input_digest,length(CAST(o.result_json AS BLOB)) AS bytes FROM operations o JOIN scopes s ON s.workspace_id=o.workspace_id
    WHERE s.id=? AND o.principal_id=? AND o.operation_id=?''',(scope,row['principal_id'],row['operation_id'])).fetchone()
   if receipt is None:fail('MAPPING_INTEGRITY','Selection history lacks its native receipt.')
   used+=receipt['bytes']
   if used>8*1024*1024:fail('TRILIUM_IDENTITY_REVIEW_LIMIT','Selection receipts exceed their complete retention budget.')
   raw=db.execute('SELECT result_json FROM operations WHERE workspace_id=(SELECT workspace_id FROM scopes WHERE id=?) AND principal_id=? AND operation_id=?',(scope,row['principal_id'],row['operation_id'])).fetchone()[0]
   try:result=json.loads(raw)
   except (ValueError,TypeError,RecursionError):fail('MAPPING_INTEGRITY','Selection command receipt is invalid.')
   kind='trilium.note_selection_'+row['action']
   if receipt['input_digest']!=digest(dict(kind=kind,scope_id=scope,payload=request)) or result!=expected:fail('MAPPING_INTEGRITY','Selection differs from its native command receipt.')
   if request.get('expected_selection_revision')!=index-1 or plan.get('canonical_entity_id')!=root or plan.get('mapping',{}).get('id')!=row['mapping_id'] or plan.get('mapping',{}).get('instance_id')!=instance:fail('MAPPING_INTEGRITY','Selection context differs from its original plan.')
   if row['action']=='select':
    selected=plan.get('note_selection',{})
    if not isinstance(selected,dict):fail('MAPPING_INTEGRITY','Selection plan context is invalid.')
    if request.get('mapping_id')!=row['mapping_id'] or request.get('expected_revision')!=plan['mapping'].get('revision') or request.get('preferred_mapping_id')!=row['preferred_mapping_id'] or selected.get('preferred_mapping_id')!=row['preferred_mapping_id'] or request.get('preview_digest')!=plan.get('plan_digest') or request.get('preview_digest')!=digest({k:v for k,v in plan.items() if k not in ('plan_digest','_choice_basis')}):fail('MAPPING_INTEGRITY','Selection plan is unproven.')
    basis=plan.get('_choice_basis')
    if basis is not None and (basis.get('schema')!='seraph.trilium-note-selection-basis/1' or basis.get('decision_source_id')!=request.get('decision_source_id') or basis.get('decision_source_revision')!=request.get('decision_source_revision')):fail('MAPPING_INTEGRITY','Selection basis differs from its native request.')
   elif request.get('canonical_entity_id')!=root or request.get('instance_id')!=instance or plan!=latest['plan']:fail('MAPPING_INTEGRITY','Cancellation context differs.')
   retained=dict(row)
   for key in ('request_json','plan_json'):retained[key]=hashlib.sha256(retained[key].encode()).hexdigest()
   fingerprints.append(digest(retained))
   previous=dict(row);latest=dict(receipt=expected,plan=plan,request=request,principal_id=row['principal_id'],operation_id=row['operation_id'])
  if latest is not None:latest['history_fingerprint']=digest(fingerprints)
  return latest
 def get(self,session,scope_id,*,canonical_entity_id,instance_id):
  root=text(canonical_entity_id,'canonical_entity_id');instance=text(instance_id,'instance_id')
  with self.store.transaction(read_only=True):
   self.store._authorize(session,scope_id,'read');self.store._admin(session);self.store.get_entity(session,scope_id,root)
   latest=self._history(scope_id,root,instance)
   return dict(schema='seraph.trilium-note-selection-state/1',scope_id=scope_id,canonical_entity_id=root,instance_id=instance,
    revision=latest['receipt']['revision'] if latest else 0,selection=latest['receipt'] if latest else None,
    historical_record_only=True,current_sync_eligibility_checked=False,authorization_granted=False)
 def _record_local(self,session,scope_id,*,mapping_id,expected_revision,preferred_mapping_id,preview_digest,
   expected_selection_revision,decision_source_id,decision_source_revision,reason,operation_id,confirm_selection=False):
  if self.store.db.in_transaction:fail('ENTITY_REDIRECT_CONTEXT','Record choices in an independent top-level transaction.')
  if confirm_selection is not True:fail('REVIEW_CONFIRMATION_REQUIRED','Explicitly confirm retaining the other existing notes.')
  revision(expected_revision);revision(expected_selection_revision,zero=True);revision(decision_source_revision)
  request=dict(mapping_id=text(mapping_id,'mapping_id'),expected_revision=expected_revision,preferred_mapping_id=text(preferred_mapping_id,'preferred_mapping_id'),
   preview_digest=text(preview_digest,'preview_digest'),expected_selection_revision=expected_selection_revision,decision_source_id=text(decision_source_id,'decision_source_id'),
   decision_source_revision=decision_source_revision,reason=text(reason,'reason',2000),confirm_selection=True)
  if credential_like(request['reason']):fail('CREDENTIAL_CONTENT','Do not store credentials in selection reasons.')
  with self.store.transaction():
   self._authority(session,scope_id)
   def action():
    from .trilium_identity_review import TriliumIdentityReview
    reader=self.store.open_reader()
    try:plan=TriliumIdentityReview(reader).preview(session,scope_id,mapping_id=request['mapping_id'],expected_revision=expected_revision,preferred_mapping_id=request['preferred_mapping_id'])
    finally:reader.close()
    if plan['plan_digest']!=request['preview_digest']:fail('REVISION_CONFLICT','Read a fresh complete note selection preview.')
    if set(plan['blockers'])!={'MULTIPLE_NOTES_REQUIRE_SELECTION'}:fail('IDENTITY_REVIEW_REQUIRED','Resolve the remaining component, knowledge and delivery blockers first.')
    from .trust import EvidenceTrust
    from .migration_quarantine import source_held
    proof=EvidenceTrust(self.store).source_get(session,scope_id,request['decision_source_id'])
    if proof['status']!='verified' or proof.get('source_revision')!=decision_source_revision or proof['lineage']['invalid_ancestor'] or proof['lineage']['model_derived'] or source_held(self.store,scope_id,request['decision_source_id']):fail('IDENTITY_REVIEW_REQUIRED','Use current verified independent decision evidence.')
    root=plan['canonical_entity_id'];instance=plan['mapping']['instance_id'];latest=self._history(scope_id,root,instance)
    if (latest['receipt']['revision'] if latest else 0)!=expected_selection_revision:fail('REVISION_CONFLICT','The existing note choice changed.')
    from .trilium_note_selection_roles import capture_basis
    reader=self.store.open_reader()
    try:
     with reader.transaction(read_only=True):basis=capture_basis(reader,session,scope_id,root,instance,request['preferred_mapping_id'],request['decision_source_id'],decision_source_revision)
    finally:reader.close()
    if not isinstance(basis,dict) or basis.get('schema')!='seraph.trilium-note-selection-basis/1':fail('MAPPING_INTEGRITY','A new choice requires a complete pinned basis.')
    plan['_choice_basis']=basis
    return self._append(session,scope_id,root,instance,'select',request['preferred_mapping_id'],request,plan,operation_id)
   return self.store._command(session,scope_id,'admin',operation_id,'trilium.note_selection_select',request,action)
 def _cancel_local(self,session,scope_id,*,canonical_entity_id,instance_id,expected_selection_revision,reason,operation_id,confirm_cancel=False):
  if self.store.db.in_transaction:fail('ENTITY_REDIRECT_CONTEXT','Cancel choices in an independent top-level transaction.')
  if confirm_cancel is not True:fail('REVIEW_CONFIRMATION_REQUIRED','Explicitly confirm cancellation without restoring synchronization.')
  revision(expected_selection_revision)
  request=dict(canonical_entity_id=text(canonical_entity_id,'canonical_entity_id'),instance_id=text(instance_id,'instance_id'),expected_selection_revision=expected_selection_revision,
   reason=text(reason,'reason',2000),confirm_cancel=True)
  if credential_like(request['reason']):fail('CREDENTIAL_CONTENT','Do not store credentials in cancellation reasons.')
  with self.store.transaction():
   self._authority(session,scope_id)
   def action():
    root=request['canonical_entity_id'];instance=request['instance_id'];latest=self._history(scope_id,root,instance)
    if latest is None or latest['receipt']['revision']!=expected_selection_revision:fail('REVISION_CONFLICT','The existing note choice changed.')
    if latest['receipt']['action']!='select':fail('IDENTITY_REVIEW_REQUIRED','There is no active recorded choice to cancel.')
    from .sync_identity_interlock import inspect_sync_interlock
    # The shared interlock expands these original members to their complete
    # current components, including members that joined after this decision.
    members=[row['entity_id'] for row in latest['plan']['members']]
    if inspect_sync_interlock(self.store,scope_id,members)['blocked']:fail('SYNCHRONIZATION_IN_FLIGHT','Reconcile unresolved deliveries before changing note roles.')
    return self._append(session,scope_id,root,instance,'cancel',None,request,latest['plan'],operation_id)
   return self.store._command(session,scope_id,'admin',operation_id,'trilium.note_selection_cancel',request,action)
 def _append(self,session,scope,root,instance,action,preferred,request,plan,operation):
  version=request['expected_selection_revision']+1
  self.store.db.execute('INSERT INTO trilium_note_selection_revisions VALUES (?,?,?,?,?,?,?,?,?,?,?,?)',
   (scope,root,instance,version,action,plan['mapping']['id'],preferred,encode(request),encode(plan),session.principal_id,operation,self.store.clock()))
  self.store._event(scope,'trilium_note_selection',root+':'+instance,version,'trilium.note_selection_'+action,operation)
  return _result(scope,root,instance,version,action,preferred,plan.get('_choice_basis'))
