"""Native, transaction-bound continuation of one explicit note choice.

No new choice is inferred. Only the selected mapping may advance, and every
step must match both its private native receipt and its parent command receipt.
All other notes, identity decisions, configuration and evidence stay pinned.
"""
import hashlib
import json
from .core import fail,digest,PlatformError

MAX_STEPS=1000
MAX_BYTES=8*1024*1024
KIND='trilium.note_role_step'
SCHEMA='seraph.trilium-note-role-step/1'
INVALIDATION='seraph.trilium-note-role-invalidation/1'
PARENTS=frozenset(('trilium.identity_review_confirm','trilium.acknowledge','trilium.apply_pull'))


def _key(scope,mapping,revision,principal,operation):
 return 'trilium-note-role-step:'+digest([scope,mapping,revision,principal,operation])


def _baseline_fingerprint(row):
 return digest({key:(hashlib.sha256(row[key].encode()).hexdigest() if key in ('document_json','remote_revision','manual_hash') else row[key])
  for key in ('mapping_id','revision','scope_id','document_json','remote_revision','manual_hash','principal_id','operation_id')})


def _operation(store,scope,principal,operation,budget):
 args=(scope,principal,operation)
 size=store.db.execute('''SELECT length(CAST(o.result_json AS BLOB)) FROM operations o JOIN scopes s ON s.workspace_id=o.workspace_id
  WHERE s.id=? AND o.principal_id=? AND o.operation_id=?''',args).fetchone()
 if size is None:fail('MAPPING_INTEGRITY','Note role continuation lacks a native command receipt.')
 budget[0]+=size[0]
 if budget[0]>MAX_BYTES:fail('TRILIUM_IDENTITY_REVIEW_LIMIT','Note role receipts exceed the complete verification budget.')
 row=store.db.execute('''SELECT o.input_digest,o.result_json FROM operations o JOIN scopes s ON s.workspace_id=o.workspace_id
  WHERE s.id=? AND o.principal_id=? AND o.operation_id=?''',args).fetchone()
 try:value=json.loads(row['result_json'])
 except (ValueError,TypeError,RecursionError):fail('MAPPING_INTEGRITY','Note role command receipt is invalid.')
 if not isinstance(value,dict):fail('MAPPING_INTEGRITY','Note role command context is invalid.')
 return row['input_digest'],value


def _stable(basis,*,ignore_component=False):
 excluded={'inventory_digest','note_bindings_digest'}|({'component_digest'} if ignore_component else set())
 return {key:value for key,value in basis.items() if key not in excluded}


def routing_state(store,session,scope,root,instance):
 """Private snapshot proof, excluding transport interlocks checked by callers."""
 if not store.db.in_transaction:fail('ENTITY_REDIRECT_CONTEXT','Inspect note roles in an authorized snapshot.')
 store._authorize(session,scope,'read')
 from .trilium_note_selection_storage import NoteSelections
 from .trilium_note_selection_roles import _capture_details
 latest=NoteSelections(store)._history(scope,root,instance)
 if latest is None:fail('NOTE_SELECTION_MISSING','Choose an existing primary note explicitly.')
 if latest['receipt']['action']!='select':fail('NOTE_SELECTION_CANCELLED','The latest note choice was cancelled.')
 basis=latest['plan'].get('_choice_basis')
 if not isinstance(basis,dict):fail('SELECTION_BASIS_REVIEW_REQUIRED','Review the historical note choice again.')
 preferred=latest['receipt']['preferred_mapping_id']
 candidates=latest['plan']['note_selection']['candidates']
 original=next((row for row in candidates if row['mapping_id']==preferred),None)
 if original is None:fail('MAPPING_INTEGRITY','The original primary note is unavailable.')
 current=store.db.execute('SELECT revision FROM trilium_sync_maps WHERE id=? AND scope_id=?',(preferred,scope)).fetchone()
 if current is None or current[0]<original['mapping_revision']:fail('NOTE_SELECTION_INPUTS_CHANGED','The selected mapping changed.')
 if current[0]-original['mapping_revision']>MAX_STEPS:fail('TRILIUM_IDENTITY_REVIEW_LIMIT','Renew the explicit note choice before its complete continuation budget is exceeded.')
 initial_args=(scope,preferred,original['mapping_revision'])
 initial_size=store.db.execute('''SELECT length(CAST(document_json AS BLOB))+length(CAST(remote_revision AS BLOB))+length(CAST(manual_hash AS BLOB))
  FROM trilium_sync_baselines WHERE scope_id=? AND mapping_id=? AND revision=?''',initial_args).fetchone()
 if initial_size is None:fail('MAPPING_INTEGRITY','The original choice baseline is missing.')
 if initial_size[0]>MAX_BYTES:fail('TRILIUM_IDENTITY_REVIEW_LIMIT','The original choice baseline exceeds its verification budget.')
 initial=store.db.execute('SELECT document_json,remote_revision,manual_hash FROM trilium_sync_baselines WHERE scope_id=? AND mapping_id=? AND revision=?',initial_args).fetchone()
 if {key:hashlib.sha256(initial[key].encode()).hexdigest() for key in ('document_json','remote_revision','manual_hash')}!=original['baseline_fingerprints']:
  fail('MAPPING_INTEGRITY','The original baseline differs from its immutable choice inventory.')
 args=(scope,preferred,original['mapping_revision'],current[0])
 sizes=store.db.execute('''SELECT length(CAST(document_json AS BLOB))+length(CAST(remote_revision AS BLOB))+length(CAST(manual_hash AS BLOB))
  FROM trilium_sync_baselines WHERE scope_id=? AND mapping_id=? AND revision>? AND revision<=? ORDER BY revision LIMIT ?''',(*args,MAX_STEPS+1)).fetchall()
 budget=[initial_size[0]+sum(row[0] for row in sizes)]
 if len(sizes)!=current[0]-original['mapping_revision']:fail('MAPPING_INTEGRITY','Note role baseline history is incomplete.')
 if budget[0]>MAX_BYTES:fail('TRILIUM_IDENTITY_REVIEW_LIMIT','Note role baselines exceed the complete verification budget.')
 rows=store.db.execute('''SELECT * FROM trilium_sync_baselines WHERE scope_id=? AND mapping_id=? AND revision>? AND revision<=?
  ORDER BY revision LIMIT ?''',(*args,MAX_STEPS+1)).fetchall()
 effective=basis
 for revision,row in enumerate(rows,original['mapping_revision']+1):
  if row['revision']!=revision:fail('MAPPING_INTEGRITY','Note role baseline sequence is incomplete.')
  fingerprint,step=_operation(store,scope,row['principal_id'],_key(scope,preferred,revision,row['principal_id'],row['operation_id']),budget)
  if step.get('schema') not in (SCHEMA,INVALIDATION):fail('MAPPING_INTEGRITY','Unknown note role continuation schema.')
  expected=dict(schema=step['schema'],scope_id=scope,canonical_entity_id=root,instance_id=instance,preferred_mapping_id=preferred,
   choice_revision=latest['receipt']['revision'],choice_history_fingerprint=latest['history_fingerprint'],
   from_revision=revision-1,to_revision=revision,before_basis_digest=digest(effective),baseline_fingerprint=_baseline_fingerprint(row))
  if any(step.get(key)!=value for key,value in expected.items()) or set(step)!=set(expected)|{'after_basis','parent_kind','parent_payload','parent_operation_id'}:
   fail('MAPPING_INTEGRITY','Note role continuation differs from the exact choice and baseline.')
  if fingerprint!=digest(dict(kind=KIND,scope_id=scope,payload=step)):
   fail('MAPPING_INTEGRITY','Note role continuation lacks its exact native input receipt.')
  if step['parent_kind'] not in PARENTS or step['parent_operation_id']!=row['operation_id'] or not isinstance(step['parent_payload'],dict):
   fail('MAPPING_INTEGRITY','Note role continuation has an unsupported parent command.')
  parent_input,parent=_operation(store,scope,row['principal_id'],row['operation_id'],budget)
  if parent_input!=digest(dict(kind=step['parent_kind'],scope_id=scope,payload=step['parent_payload'])):
   fail('MAPPING_INTEGRITY','Note role continuation parent command changed.')
  if parent.get('mapping_id')!=preferred or parent.get('mapping_revision' if step['parent_kind']=='trilium.identity_review_confirm' else 'revision')!=revision:
   fail('MAPPING_INTEGRITY','Note role continuation parent did not advance this exact mapping.')
  if step['parent_kind']=='trilium.identity_review_confirm' and parent.get('state')!='confirmed':fail('MAPPING_INTEGRITY','Identity role continuation was not confirmed.')
  if step['parent_kind']=='trilium.apply_pull' and parent.get('applied') is not True:fail('MAPPING_INTEGRITY','The note correction was not applied by its parent command.')
  after=step['after_basis']
  if step['schema']==INVALIDATION:
   if (step['parent_kind']!='trilium.apply_pull' or not isinstance(after,dict)
       or after.get('component_digest')==basis['component_digest']
       or _stable(after,ignore_component=True)!=_stable(basis,ignore_component=True)):
    fail('MAPPING_INTEGRITY','Invalid native role invalidation receipt.')
   fail('NOTE_SELECTION_IDENTITY_REVIEW_REQUIRED','The native entity correction was kept; review its new identity and renew the explicit note choice.')
  if not isinstance(after,dict) or _stable(after)!=_stable(basis):fail('MAPPING_INTEGRITY','A note role step changed independent identity, connection or evidence.')
  effective=after
 details=_capture_details(store,session,scope,root,instance,preferred,basis['decision_source_id'],basis['decision_source_revision'])
 if details[0]!=effective:fail('NOTE_SELECTION_INPUTS_CHANGED','The current note roles no longer match their complete native basis.')
 return dict(latest=latest,basis=effective,details=details,preferred_mapping_id=preferred,steps=len(rows))


def role_for_mapping(store,session,scope,root,instance,mapping_id):
 """Metadata for plans; not an authorization or a remote observation."""
 try:
  state=routing_state(store,session,scope,root,instance)
  return dict(schema='seraph.trilium-note-role/1',selection_current=True,selection_revision=state['latest']['receipt']['revision'],
   preferred_mapping_id=state['preferred_mapping_id'],mapping_role='component' if mapping_id is None else 'outside_instance' if mapping_id not in {row['mapping_id'] for row in state['details'][1]} else 'primary' if mapping_id==state['preferred_mapping_id'] else 'preserve_paused',
   basis_digest=digest(state['basis']),native_steps=state['steps'],reason_codes=[],authorization_granted=False)
 except PlatformError as error:
  return dict(schema='seraph.trilium-note-role/1',selection_current=False,selection_revision=None,preferred_mapping_id=None,
   mapping_role='unresolved',basis_digest=None,native_steps=0,reason_codes=[error.code],authorization_granted=False)


def begin_step(store,session,scope,mapping_id):
 """Capture after the caller's normal guard, before any baseline mutation."""
 row=store.db.execute('SELECT entity_id,instance_id,revision FROM trilium_sync_maps WHERE id=? AND scope_id=?',(mapping_id,scope)).fetchone()
 if row is None:fail('NOT_FOUND','Mapping unavailable.')
 from .entity_redirects import EntityRedirects
 root=EntityRedirects(store)._resolve_in_snapshot(scope,row['entity_id'])['canonical_id']
 if not store.db.execute('SELECT 1 FROM trilium_note_selection_revisions WHERE scope_id=? AND canonical_entity_id=? AND instance_id=?',(scope,root,row['instance_id'])).fetchone():return None
 state=routing_state(store,session,scope,root,row['instance_id'])
 if state['preferred_mapping_id']!=mapping_id:fail('NOTE_PRESERVED_PAUSED','Retain this secondary note without synchronizing it.')
 return dict(state=state,root=root,instance=row['instance_id'],mapping_id=mapping_id,revision=row['revision'])


def finish_step(store,session,scope,context,*,kind,payload,operation_id):
 """Atomic sidecar receipt. The outer native command must commit its receipt too."""
 if context is None:return None
 if kind not in PARENTS:fail('MAPPING_INTEGRITY','Unsupported note role continuation command.')
 from .trilium_note_selection_roles import _capture_details
 state=context['state'];basis=state['basis'];preferred=context['mapping_id']
 details=_capture_details(store,session,scope,context['root'],context['instance'],preferred,basis['decision_source_id'],basis['decision_source_revision'],require_verified_identity=kind!='trilium.apply_pull')
 before_candidates={row['mapping_id']:row for row in state['details'][1]};after_candidates={row['mapping_id']:row for row in details[1]}
 before_bindings={row['mapping_id']:row for row in state['details'][2]};after_bindings={row['mapping_id']:row for row in details[2]}
 if (_stable(details[0],ignore_component=kind=='trilium.apply_pull')!=_stable(basis,ignore_component=kind=='trilium.apply_pull') or set(before_candidates)!=set(after_candidates)
     or {key:value for key,value in before_candidates.items() if key!=preferred}!={key:value for key,value in after_candidates.items() if key!=preferred}
     or {key:value for key,value in before_bindings.items() if key!=preferred}!={key:value for key,value in after_bindings.items() if key!=preferred}):
  fail('NOTE_SELECTION_INPUTS_CHANGED','A native primary step cannot change other notes or independent decision inputs.')
 before=before_candidates[preferred];after=after_candidates[preferred]
 if (after['mapping_revision']!=before['mapping_revision']+1 or after['note_id']!=before['note_id']
     or after['entity_id']!=(context['root'] if kind=='trilium.identity_review_confirm' else before['entity_id'])):
  fail('MAPPING_INTEGRITY','The primary role step did not advance exactly one existing mapping.')
 if kind!='trilium.identity_review_confirm' and before_bindings!=after_bindings:fail('MAPPING_INTEGRITY','Ordinary synchronization cannot rewrite note identity decisions.')
 # A legitimate human entity correction may be committed without asserting a
 # new verified identity on its behalf. Keep the edit, stop routing, and require
 # a fresh identity decision/choice instead of rolling back the user's edit.
 invalidated=kind=='trilium.apply_pull' and details[0]['component_digest']!=basis['component_digest']
 row=store.db.execute('SELECT * FROM trilium_sync_baselines WHERE scope_id=? AND mapping_id=? AND revision=?',(scope,preferred,after['mapping_revision'])).fetchone()
 if row is None or row['operation_id']!=operation_id or row['principal_id']!=session.principal_id:fail('MAPPING_INTEGRITY','The role step must own its native baseline write.')
 step=dict(schema=INVALIDATION if invalidated else SCHEMA,scope_id=scope,canonical_entity_id=context['root'],instance_id=context['instance'],preferred_mapping_id=preferred,
  choice_revision=state['latest']['receipt']['revision'],choice_history_fingerprint=state['latest']['history_fingerprint'],
  from_revision=before['mapping_revision'],to_revision=after['mapping_revision'],before_basis_digest=digest(basis),
  after_basis=details[0],baseline_fingerprint=_baseline_fingerprint(row),parent_kind=kind,parent_payload=payload,parent_operation_id=operation_id)
 store._command(session,scope,'admin',_key(scope,preferred,after['mapping_revision'],session.principal_id,operation_id),KIND,step,lambda:step)
 return 'identity_review_required' if invalidated else 'continued'
