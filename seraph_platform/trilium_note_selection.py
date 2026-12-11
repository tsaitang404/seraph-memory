"""Bounded hypothetical disposition of existing competing notes, never a write.

Selection persistence and delivery require a separately reviewed transaction.
This plan cannot release identity or synchronization fences.
"""
import hashlib
import json
from .core import fail,digest

MAX_BYTES=8*1024*1024


def selection_preview(store,scope,root,instance,peers,preferred):
 if not store.db.in_transaction or not store.db.execute('PRAGMA query_only').fetchone()[0]:
  fail('ENTITY_REDIRECT_CONTEXT','Inspect note choices in an authorized read-only snapshot.')
 return _selection_inventory(store,scope,root,instance,peers,preferred)


def _selection_inventory(store,scope,root,instance,peers,preferred):
 """Internal verifier also used inside the owning native confirmation TX."""
 if not store.db.in_transaction:fail('ENTITY_REDIRECT_CONTEXT','Use a consistent mapping snapshot.')
 if len(peers)<2:fail('TRILIUM_NOTE_SELECTION_NOT_REQUIRED','This instance has no competing mapped notes.')
 if len(peers)>128:fail('TRILIUM_IDENTITY_REVIEW_LIMIT','Competing notes exceed the complete mapping budget.')
 if preferred is not None and preferred not in {row['id'] for row in peers}:
  fail('NOT_FOUND','Preferred note is not in this exact scoped instance and component.')
 used=0;candidates=[]
 for row in peers:
  if row['instance_id']!=instance:fail('MAPPING_INTEGRITY','Note selection requires one exact instance.')
  args=(scope,row['id'],row['revision'])
  size=store.db.execute('''SELECT length(CAST(document_json AS BLOB))+length(CAST(remote_revision AS BLOB))+length(CAST(manual_hash AS BLOB))
   FROM trilium_sync_baselines WHERE scope_id=? AND mapping_id=? AND revision=?''',args).fetchone()
  if size is None or size[0] is None:fail('MAPPING_INTEGRITY','Existing note baseline is missing.')
  used+=size[0]
  if used>MAX_BYTES:fail('TRILIUM_IDENTITY_REVIEW_LIMIT','Competing note baselines exceed their complete content budget.')
  baseline=store.db.execute('SELECT document_json,remote_revision,manual_hash FROM trilium_sync_baselines WHERE scope_id=? AND mapping_id=? AND revision=?',args).fetchone()
  try:document=json.loads(baseline['document_json'])
  except (ValueError,TypeError,RecursionError):fail('MAPPING_INTEGRITY','Competing note baseline is invalid.')
  if not isinstance(document,dict) or document.get('entity_id')!=row['entity_id']:
   fail('MAPPING_INTEGRITY','Competing note baseline and mapping identity disagree.')
  from .trilium_mapping import TriliumMapping
  TriliumMapping(store)._plan(document,document,document,'')
  fingerprints={key:hashlib.sha256(baseline[key].encode()).hexdigest() for key in ('document_json','remote_revision','manual_hash')}
  candidates.append(dict(mapping_id=row['id'],mapping_revision=row['revision'],entity_id=row['entity_id'],note_id=row['note_id'],
   baseline_fingerprints=fingerprints,proposed_role='undecided' if preferred is None else 'primary' if row['id']==preferred else 'preserve_paused'))
 return dict(schema='seraph.trilium-note-selection-preview/1',instance_id=instance,canonical_entity_id=root,
  preferred_mapping_id=preferred,candidates=candidates,inventory_digest=digest(candidates),
  required_steps=['persist_explicit_primary_and_preserved_secondary_roles','retain_every_mapping_note_and_baseline',
   'revalidate_all_component_and_connection_versions','reconcile_existing_remote_attempts',
   'review_selected_note_identity_and_observe_exact_existing_blob','preserve_manual_html_and_attachments',
   'invalidate_old_plans_and_rederive_worker_admission'],
  choice_saved=False,execution_available=False,automatic_selection=False,secondary_notes_deleted=False,
  manual_content_merge_available=False,authorization_granted=False,remote_observation_performed=False)
