"""Complete preservation plan for existing mapped notes; never chooses or rebinds."""
import hashlib
import json
from .core import fail,digest
from .legacy_access import LegacyAccess
from .trilium_mapping import TriliumMapping

MAX_NOTES=128
MAX_BYTES=8*1024*1024


def note_preservation(store,session,scope,members):
 if not store.db.in_transaction:fail('ENTITY_REDIRECT_CONTEXT','Inspect notes in an authorized snapshot.')
 store._authorize(session,scope,'read')
 rows=store.db.execute('''SELECT id,instance_id,entity_id,note_id,revision FROM trilium_sync_maps
  WHERE scope_id=? AND entity_id IN (SELECT value FROM json_each(?)) ORDER BY instance_id,id LIMIT ?''',(scope,json.dumps(sorted(members)),MAX_NOTES+1)).fetchall()
 if len(rows)>MAX_NOTES:fail('MERGE_PREVIEW_LIMIT','Review the complete note inventory without truncation.')
 used=0;notes=[];counts={};access=LegacyAccess(store)
 for row in rows:
  args=(scope,row['id'],row['revision'])
  size=store.db.execute('''SELECT length(CAST(document_json AS BLOB))+length(CAST(remote_revision AS BLOB))+length(CAST(manual_hash AS BLOB))
   FROM trilium_sync_baselines WHERE scope_id=? AND mapping_id=? AND revision=?''',args).fetchone()
  if size is None:fail('MAPPING_INTEGRITY','An existing mapped note has no current baseline.')
  used+=size[0]
  if used>MAX_BYTES:fail('MERGE_PREVIEW_LIMIT','The complete preserved note baselines exceed their review budget.')
  baseline=store.db.execute('SELECT document_json,remote_revision,manual_hash FROM trilium_sync_baselines WHERE scope_id=? AND mapping_id=? AND revision=?',args).fetchone()
  try:document=json.loads(baseline['document_json'])
  except (ValueError,TypeError,RecursionError):fail('MAPPING_INTEGRITY','A preserved note baseline is invalid.')
  if not isinstance(document,dict) or document.get('entity_id')!=row['entity_id']:fail('MAPPING_INTEGRITY','The current note baseline and mapping identity differ.')
  TriliumMapping(store)._plan(document,document,document,'')
  binding=access.note_targets(session,scope,instance_id=row['instance_id'],note_id=row['note_id'])
  if binding['entity_ids']!=[row['entity_id']]:fail('IDENTITY_REVIEW_REQUIRED','Resolve changed or quarantined note bindings before preserving this merge.')
  counts[row['instance_id']]=counts.get(row['instance_id'],0)+1
  notes.append(dict(mapping_id=row['id'],instance_id=row['instance_id'],entity_id=row['entity_id'],note_id=row['note_id'],mapping_revision=row['revision'],
   baseline_fingerprints={key:hashlib.sha256(baseline[key].encode()).hexdigest() for key in ('document_json','remote_revision','manual_hash')},
   binding_event_id=binding['event_id'],binding_disposition=binding['disposition'],proposed_role='preserve_paused'))
 return dict(schema='seraph.entity-merge-note-preservation/1',notes=notes,notes_checked=len(notes),
  competing_instances=sorted(key for key,count in counts.items() if count>1),requires_confirmation=any(count>1 for count in counts.values()),
  fingerprint=digest(notes),notes_rewritten=False,notes_deleted=False,primary_chosen=False,
  synchronization_resumed=False,remote_observation_performed=False,authorization_granted=False)
