"""Existing-note obligations for split preview, without changing sync admission."""
from .core import fail, digest
from .entity_merge_notes import note_preservation
from .sync_identity_interlock import inspect_sync_interlock
from .trilium_identity import identity_status


def inspect_split_notes(store, session, scope, entities, *, preserve_notes=False):
    if not store.db.in_transaction or not store.db.execute('PRAGMA query_only').fetchone()[0]:
        fail('SPLIT_PREVIEW_CONTEXT', 'Inspect split notes in an authorized read-only snapshot.')
    store._admin(session)
    store._authorize(session, scope, 'read')
    if type(preserve_notes) is not bool:fail('INPUT_INVALID','Explicitly choose whether to preserve and pause all existing notes.')
    members = {member for entity in entities for member in entity['component_members']}
    # Reuse exact baseline/binding validation; its merge-specific proposed role
    # is deliberately not carried into a split decision.
    preserved = note_preservation(store, session, scope, members)
    interlock = inspect_sync_interlock(store, scope, sorted(members))
    notes = []
    for note in preserved['notes']:
        state = identity_status(store, scope, note['entity_id'], session=session,
                                instance=note['instance_id'], mapping_id=note['mapping_id'])
        item = {key: value for key, value in note.items() if key != 'proposed_role'}
        from .trilium_sync_pause import _state
        pause=_state(store,scope,note['mapping_id'])
        item.update(pause_revision=pause['revision'],current_pause_active=pause['paused'],current_pause_state_digest=digest(pause),
                    current_sync_write_blocked=state['blocked'],
                    current_identity_status_digest=digest(state),
                    disposition='preserve_paused' if preserve_notes else 'undecided', planned_write_fence_required=True)
        notes.append(item)
    blockers = set()
    if notes and not preserve_notes:
        blockers.add('SPLIT_NOTE_DISPOSITION_REQUIRED')
    if interlock['blocked']:
        blockers.add('SYNCHRONIZATION_IN_FLIGHT')
    result = dict(schema='seraph.entity-split-note-obligations/1', notes=notes,
                  notes_checked=len(notes), sync_interlock=interlock, preservation_confirmed=preserve_notes,
                  blockers=sorted(blockers), write_fences_installed=False,
                  bindings_changed=False, baselines_changed=False, notes_deleted=False,
                  primary_chosen=False, synchronization_resumed=False,
                  remote_observation_performed=False, authorization_granted=False)
    result['fingerprint'] = digest(result)
    return result


def inspect_alias_note_disposition(store,session,scope,identity,*,preserve_notes=False):
    """Exact original bindings plus proposed identity, never a write grant."""
    members=[row['entity_id'] for row in identity['members']]
    projection_known=identity['projected_groups'] is not None
    if not projection_known and identity['decisions_complete']:
        fail('MAPPING_INTEGRITY','A completed disposition requires a complete projection.')
    projected={}
    for group in identity['projected_groups'] or []:
        if group['canonical_entity_id'] not in group['member_ids']:
            fail('MAPPING_INTEGRITY','A projected note group must contain its canonical identity.')
        for member in group['member_ids']:
            if member in projected:fail('MAPPING_INTEGRITY','Duplicate projected note identity.')
            projected[member]=group['canonical_entity_id']
    if len(set(members))!=len(members) or (projection_known and set(projected)!=set(members)):
        fail('MAPPING_INTEGRITY','Complete projected identities are required for note disposition.')
    base=inspect_split_notes(store,session,scope,[dict(component_members=members)],preserve_notes=preserve_notes)
    from .entity_redirects import EntityRedirects
    resolver=EntityRedirects(store)
    notes=[]
    for original in base['notes']:
        member=original['entity_id']
        if member not in members:fail('MAPPING_INTEGRITY','A mapped note is outside the complete alias partition.')
        current=resolver._resolve_in_snapshot(scope,member)['canonical_id']
        notes.append(dict(original,current_canonical_entity_id=current,
            projected_canonical_entity_id=projected.get(member),
            identity_will_change=current!=projected[member] if projection_known else None,
            required_disposition='retain_original_binding_and_pause'))
    result=dict(base,schema='seraph.alias-partition-note-obligations/1',notes=notes,
        original_inventory_fingerprint=base['fingerprint'],execution_supported=False,
        note_rebinding_required=False,identity_projection_only=True,projection_complete=projection_known)
    result.pop('fingerprint')
    result['fingerprint']=digest(result)
    return result


def pause_preserved_notes(store,session,scope,members,obligations,*,operation_id):
    """Shared private parent-transaction step; never independently commits."""
    if (not store.db.in_transaction or store._transaction_token is None
            or store.db.execute('PRAGMA query_only').fetchone()[0]):
        fail('SPLIT_EXECUTION_CONTEXT','Pause preserved notes only within a managed write command.')
    store._admin(session)
    for permission in ('read','write','accept'):store._authorize(session,scope,permission)
    if type(obligations) is not dict or obligations.get('preservation_confirmed') is not True:
        fail('REVIEW_CONFIRMATION_REQUIRED','Explicitly confirm complete existing-note preservation.')
    notes=obligations.get('notes')
    if (type(notes) is not list or len(notes)>128 or type(obligations.get('notes_checked')) is not int
            or obligations['notes_checked']!=len(notes) or any(type(n) is not dict or type(n.get('mapping_id')) is not str for n in notes)
            or len({n['mapping_id'] for n in notes})!=len(notes)):
        fail('MAPPING_INTEGRITY','Use the complete distinct preserved-note inventory.')
    before=note_preservation(store,session,scope,members)
    expected=[{k:v for k,v in row.items() if k!='proposed_role'} for row in before['notes']]
    if len(expected)!=len(notes) or any(any(note.get(k)!=v for k,v in row.items()) for row,note in zip(expected,notes)):
        fail('REVISION_CONFLICT','Original note bindings or baselines changed after review.')
    interlock=inspect_sync_interlock(store,scope,sorted(members))
    if interlock['blocked']:fail('SYNC_IDENTITY_IN_FLIGHT','Reconcile attempted remote effects before pausing split notes.')
    from .trilium_sync_pause import TriliumSyncPause,_state
    for note in notes:
        state=_state(store,scope,note['mapping_id'])
        if state['revision']!=note['pause_revision'] or digest(state)!=note['current_pause_state_digest']:
            fail('REVISION_CONFLICT','Note suspension changed after review.')
        if not state['paused']:
            TriliumSyncPause(store).set(session,scope,mapping_id=note['mapping_id'],expected_mapping_revision=note['mapping_revision'],
                expected_pause_revision=state['revision'],paused=True,reason='Preserve this existing note during a reviewed entity split.',
                operation_id='split-note-pause:'+digest([session.principal_id,operation_id,note['mapping_id']]),confirm_change=True)
    if note_preservation(store,session,scope,members)!=before:
        fail('MAPPING_INTEGRITY','Pausing split notes changed original bindings or baselines.')
    captured=capture_preserved_notes(store,session,scope,members)
    verify_preserved_notes(store,scope,captured)
    return captured


def capture_preserved_notes(store,session,scope,members):
    """Current exact note and suspension guards; no networking or baseline changes."""
    from .trilium_sync_pause import _state
    notes=note_preservation(store,session,scope,members)['notes'];result=[]
    for note in notes:
        state=_state(store,scope,note['mapping_id'])
        if not state['paused'] or state['command'] is None:fail('SPLIT_NOTE_FENCING_REQUIRED','Every preserved note must remain explicitly paused.')
        result.append(dict(note=note,pause_revision=state['revision'],pause_command=state['command'],pause_state_digest=digest(state)))
    return result


def verify_preserved_notes(store,scope,notes):
    from .trilium_sync_pause import verify_command
    if type(notes) is not list or len(notes)>128:fail('MAPPING_INTEGRITY','Invalid complete preserved-note inventory.')
    seen=set()
    for row in notes:
        try:
            note,command=row['note'],row['pause_command'];mapping=note['mapping_id']
            valid=(mapping not in seen and command['mapping_id']==mapping and command['paused'] is True and row['pause_revision']==command['revision'])
        except (KeyError,TypeError):valid=False
        if not valid:fail('MAPPING_INTEGRITY','Preserved note differs from its native pause proof.')
        seen.add(mapping);verify_command(store,scope,command)
    return len(notes)
