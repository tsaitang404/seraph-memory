"""Passive verified choice history, never routing or identity approval transfer."""
from .core import fail,digest,PlatformError
from .trilium_note_selection_storage import NoteSelections,verify_schema

MAX_ROWS=1000
MAX_BYTES=8*1024*1024


def note_selection_contract(store,scope):
 if not store.db.in_transaction:fail('ENTITY_REDIRECT_CONTEXT','Inspect choices in an authorized snapshot.')
 reasons=set();complete=True;count=0;heads=[]
 try:
  verify_schema(store)
  sizes=store.db.execute('''SELECT length(CAST(r.request_json AS BLOB))+length(CAST(r.plan_json AS BLOB))+
   length(CAST(r.canonical_entity_id AS BLOB))+length(CAST(r.instance_id AS BLOB))+
   length(CAST(r.principal_id AS BLOB))+length(CAST(r.operation_id AS BLOB))+
   coalesce(length(CAST(o.result_json AS BLOB)),0)
   FROM trilium_note_selection_revisions r JOIN scopes s ON s.id=r.scope_id
   LEFT JOIN operations o ON o.workspace_id=s.workspace_id AND o.principal_id=r.principal_id AND o.operation_id=r.operation_id
   WHERE r.scope_id=? LIMIT ?''',(scope,MAX_ROWS+1)).fetchall()
  if len(sizes)>MAX_ROWS or sum(row[0] for row in sizes)>MAX_BYTES:fail('NOTE_SELECTION_RETENTION_LIMIT','Choice retention exceeds its complete row/content budget.')
  groups=store.db.execute('SELECT DISTINCT canonical_entity_id,instance_id FROM trilium_note_selection_revisions WHERE scope_id=? ORDER BY canonical_entity_id,instance_id LIMIT ?',(scope,MAX_ROWS+1)).fetchall()
  api=NoteSelections(store)
  for group in groups:
   latest=api._history(scope,*group)
   if latest is None:fail('MAPPING_INTEGRITY','Choice history disappeared from its authorized snapshot.')
   heads.append(dict(canonical_entity_id=group[0],instance_id=group[1],history_fingerprint=latest['history_fingerprint']))
  count=len(sizes)
 except PlatformError as error:reasons.add(error.code);complete=False
 return dict(schema='seraph.note-selection-retention/1',supported=complete and not reasons,complete=complete,
  reason_codes=sorted(reasons),validated_revisions=count if complete else None,history_fingerprint=digest(heads) if complete else None,
  history_rewritten=False,routing_approval_transferred=False,current_routing_eligibility_checked=False,remote_observation_performed=False)
