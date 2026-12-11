"""Current routing-choice proof, separate from note review or sync authority."""
import json
from .core import fail,digest,PlatformError
from .trust import EvidenceTrust
from .entity_redirects import EntityRedirects
from .assertion_identity import _aliases
from .trilium_connections import TriliumConnections
from .trilium_sync_identity import component_identity
from .trilium_note_selection import _selection_inventory
from .legacy_access import LegacyAccess
from .migration_quarantine import source_held


def capture_basis(store,session,scope,root,instance,preferred,source_id,source_revision):
 """Caller owns an authorized snapshot. No note body, network or cache writes."""
 if not store.db.in_transaction or not store.db.execute('PRAGMA query_only').fetchone()[0]:fail('ENTITY_REDIRECT_CONTEXT','Capture choice basis from an independent read-only snapshot.')
 return _capture_details(store,session,scope,root,instance,preferred,source_id,source_revision)[0]


def _capture_details(store,session,scope,root,instance,preferred,source_id,source_revision,*,require_verified_identity=True):
 """Private transaction-local inputs; never exposed as a write capability."""
 if not store.db.in_transaction:fail('ENTITY_REDIRECT_CONTEXT','Use an authorized selection snapshot.')
 store._authorize(session,scope,'read');resolver=EntityRedirects(store)
 if resolver._resolve_in_snapshot(scope,root)['canonical_id']!=root:fail('IDENTITY_REVIEW_REQUIRED','The choice no longer names a canonical entity.')
 members=sorted(_aliases(store,scope,root));entities,types=component_identity(store,session,scope,members)
 if len(types)!=1 or (require_verified_identity and any(row['identity']['status']!='verified' for row in entities)):fail('IDENTITY_REVIEW_REQUIRED','Component identity needs a new explicit review.')
 peers=store.db.execute('''SELECT id,instance_id,entity_id,note_id,revision FROM trilium_sync_maps
  WHERE scope_id=? AND instance_id=? AND entity_id IN (SELECT value FROM json_each(?)) ORDER BY instance_id,id LIMIT 129''',(scope,instance,json.dumps(members))).fetchall()
 if len(peers)>128:fail('TRILIUM_IDENTITY_REVIEW_LIMIT','Choice verification exceeds the complete mapping budget.')
 inventory=_selection_inventory(store,scope,root,instance,peers,preferred)
 bindings=[];access=LegacyAccess(store)
 for row in peers:
  binding=access.note_targets(session,scope,instance_id=instance,note_id=row['note_id'])
  if binding['entity_ids']!=[row['entity_id']]:fail('IDENTITY_REVIEW_REQUIRED','An existing note binding changed.')
  bindings.append(dict(mapping_id=row['id'],event_id=binding['event_id'],entity_ids=binding['entity_ids'],disposition=binding['disposition']))
 config=TriliumConnections(store)._get(scope,instance)
 trust=EvidenceTrust(store);proof=trust.source_get(session,scope,source_id)
 if proof['status']!='verified' or proof.get('source_revision')!=source_revision or proof['lineage']['invalid_ancestor'] or proof['lineage']['model_derived'] or source_held(store,scope,source_id):
  fail('IDENTITY_REVIEW_REQUIRED','The choice requires current independent verified decision evidence.')
 dependencies=set();trust.lineage(scope,source_id,source_revision,_head_dependencies=dependencies)
 if len(dependencies)>1000:fail('TRILIUM_IDENTITY_REVIEW_LIMIT','Choice evidence exceeds its complete dependency budget.')
 heads=[]
 for key in sorted(dependencies):
  row=store.db.execute('''SELECT s.current_revision,coalesce(h.revision,0) AS attestation_revision FROM sources s
   LEFT JOIN source_attestation_heads h ON h.source_id=s.id AND h.scope_id=s.scope_id WHERE s.scope_id=? AND s.id=?''',(scope,key)).fetchone()
  if row is None:fail('MAPPING_INTEGRITY','Choice evidence dependency is missing.')
  heads.append([key,row['current_revision'],row['attestation_revision']])
 basis=dict(schema='seraph.trilium-note-selection-basis/1',component_digest=digest(entities),inventory_digest=inventory['inventory_digest'],
  note_bindings_digest=digest(bindings),connection_revision=config['revision'],connection_digest=digest(config['values']),
  decision_source_id=source_id,decision_source_revision=source_revision,decision_attestation_revision=proof['attestation_revision'],
  decision_lineage_digest=digest(proof['lineage']),decision_dependency_digest=digest(heads))
 return basis,inventory['candidates'],bindings


def current_selection(store,session,scope,root,instance):
 """Historical validity is necessary, never permission or delivery readiness."""
 if not store.db.in_transaction or not store.db.execute('PRAGMA query_only').fetchone()[0]:fail('ENTITY_REDIRECT_CONTEXT','Inspect roles in a read-only snapshot.')
 store._authorize(session,scope,'read')
 from .trilium_note_selection_storage import NoteSelections
 latest=NoteSelections(store)._history(scope,root,instance);reasons=[];basis=None;current=False
 if latest is None:reasons.append('NOTE_SELECTION_MISSING')
 elif latest['receipt']['action']=='cancel':reasons.append('NOTE_SELECTION_CANCELLED')
 else:
  basis=latest['plan'].get('_choice_basis')
  if basis is None:reasons.append('SELECTION_BASIS_REVIEW_REQUIRED')
  else:
   try:
    from .trilium_note_role_steps import routing_state
    routing_state(store,session,scope,root,instance)
    from .sync_identity_interlock import inspect_sync_interlock
    members=[row['entity_id'] for row in latest['plan']['members']]
    if inspect_sync_interlock(store,scope,members)['blocked']:reasons.append('SYNCHRONIZATION_IN_FLIGHT')
    else:current=True
   except PlatformError as error:
    reasons.extend([error.code] if error.code=='NOTE_SELECTION_INPUTS_CHANGED' else ['NOTE_SELECTION_REVIEW_REQUIRED',error.code])
   except (KeyError,TypeError,ValueError):reasons.append('SELECTION_BASIS_REVIEW_REQUIRED')
 preferred=latest['receipt']['preferred_mapping_id'] if latest and latest['receipt']['action']=='select' else None
 return dict(schema='seraph.trilium-note-selection-current/1',scope_id=scope,canonical_entity_id=root,instance_id=instance,
  revision=latest['receipt']['revision'] if latest else 0,selection_current=current,preferred_mapping_id=preferred,
  reason_codes=sorted(set(reasons)),role_application_available=current,synchronization_resumed=False,
  current_sync_eligibility_checked=False,authorization_granted=False,remote_observation_performed=False)
