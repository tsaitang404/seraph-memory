"""Derived identity admission for existing notes, never a stored unlock flag.

Every active mapping must have a current, explicit native review. A separately
recorded primary choice can preserve secondary notes without synchronizing them.
The result authorizes neither networking nor knowledge acceptance. Ordinary
planning, credentials, grants and host switches remain independently required.
"""
import json
from .core import fail,text,digest
from .entity_redirects import EntityRedirects
from .assertion_identity import _aliases
from .trust import EvidenceTrust
from .legacy_access import LegacyAccess
from .trilium_connections import TriliumConnections
from .sync_identity_interlock import inspect_sync_interlock,confirmed_review_receipt


def component_identity(store,session,scope,members):
    resolver=EntityRedirects(store);trust=EvidenceTrust(store);entities=[];types=set()
    for key in sorted(members):
        entity=store.get_entity(session,scope,key);types.add(entity['type_key'])
        entities.append({'entity_id':key,'revision':entity['current_revision'],
            'identity':trust._identity_state(session,scope,key),
            'path_fingerprint':digest(resolver._resolve_in_snapshot(scope,key)['path'])})
    return entities,types


def accepted_identity(store,scope,members,*,limit=1000):
    encoded=json.dumps(sorted(members));resolver=EntityRedirects(store)
    if store.db.execute('SELECT 1 FROM assertion_revisions WHERE scope_id=? AND NOT json_valid(body_json) LIMIT 1',(scope,)).fetchone():
        fail('MAPPING_INTEGRITY','Knowledge identity metadata is invalid.')
    rows=store.db.execute('''SELECT a.id,c.accepted_revision,c.revision AS acceptance_revision,
        json_extract(r.body_json,'$.subject_id') AS subject_id,json_extract(r.body_json,'$.object_entity_id') AS object_entity_id
        FROM assertions a JOIN acceptances c ON c.assertion_id=a.id AND c.scope_id=a.scope_id
        JOIN assertion_revisions r ON r.assertion_id=a.id AND r.scope_id=a.scope_id AND r.revision=c.accepted_revision
        WHERE a.scope_id=? AND c.status='accepted' AND
        (json_extract(r.body_json,'$.subject_id') IN (SELECT value FROM json_each(?)) OR json_extract(r.body_json,'$.object_entity_id') IN (SELECT value FROM json_each(?)))
        ORDER BY a.id LIMIT ?''',(scope,encoded,encoded,limit+1)).fetchall()
    if len(rows)>limit:fail('TRILIUM_IDENTITY_REVIEW_LIMIT','Accepted knowledge review exceeds its complete inventory budget.')
    projections=[]
    for row in rows:
        endpoints={}
        for field in ('subject_id','object_entity_id'):
            key=row[field]
            if key is None:continue
            if not isinstance(key,str):fail('MAPPING_INTEGRITY','Accepted endpoint identity is invalid.')
            canonical=resolver._resolve_in_snapshot(scope,key)['canonical_id']
            if canonical!=key:endpoints[field]={'original_id':key,'canonical_id':canonical}
        if endpoints:projections.append({'assertion_id':row['id'],'assertion_revision':row['accepted_revision'],
            'acceptance_revision':row['acceptance_revision'],'endpoints':endpoints})
    return len(rows),projections


def admission(store,session,scope,root,members,*,instance=None,mapping_id=None,max_mappings=128,max_reviews=1000):
    """Caller owns an authorized snapshot; no network, schema repair or writes."""
    if not store.db.in_transaction:fail('ENTITY_REDIRECT_CONTEXT','Inspect admission in an authorized snapshot.')
    store._authorize(session,scope,'read')
    identities,types=component_identity(store,session,scope,members);fingerprint=digest(identities)
    reasons=set()
    if any(row['identity']['status']!='verified' for row in identities):reasons.add('COMPONENT_IDENTITY_REVIEW_REQUIRED')
    if len(types)>1:reasons.add('COMPONENT_TYPE_REVIEW_REQUIRED')
    maps=store.db.execute('''SELECT id,instance_id,entity_id,note_id,revision FROM trilium_sync_maps
        WHERE scope_id=? AND entity_id IN (SELECT value FROM json_each(?)) ORDER BY instance_id,id LIMIT ?''',
        (scope,json.dumps(sorted(members)),max_mappings+1)).fetchall()
    if len(maps)>max_mappings:fail('TRILIUM_IDENTITY_REVIEW_LIMIT','Mapping admission exceeds its complete inventory budget.')
    if not maps or (instance is not None and not any(row['instance_id']==instance for row in maps)):
        reasons.add('NOTE_REVIEW_MISSING')
    groups={};roles=[];active_maps=[]
    for row in maps:groups.setdefault(row['instance_id'],[]).append(row)
    for key,group in groups.items():
        if len(group)>1:
            from .trilium_note_role_steps import role_for_mapping
            role=role_for_mapping(store,session,scope,root,key,mapping_id)
            roles.append(dict(instance_id=key,**role))
            if role['selection_current']:
                active_maps.extend(row for row in group if row['id']==role['preferred_mapping_id'])
                if mapping_id is not None and any(row['id']==mapping_id for row in group) and mapping_id!=role['preferred_mapping_id']:
                    reasons.add('NOTE_PRESERVED_PAUSED')
                continue
            reasons.add('MULTIPLE_NOTES_REQUIRE_SELECTION')
        active_maps.extend(group)
    for row in active_maps:
        if row['entity_id']!=root:reasons.add('MAPPING_NOT_CANONICAL')
    checked,projections=accepted_identity(store,scope,members)
    if projections:reasons.add('ACCEPTED_ENDPOINT_REVIEW_REQUIRED')
    interlock=inspect_sync_interlock(store,scope,members)
    if interlock['unresolved_adoption_attempt_ids'] or interlock['unresolved_identity_review_attempt_ids']:
        reasons.add('SYNCHRONIZATION_IN_FLIGHT')
    # Read only explicit metadata. Private rich text is neither loaded nor exposed.
    reviews=store.db.execute('''SELECT r.id,r.mapping_id,r.mapping_revision,r.instance_id,r.note_id,
        r.canonical_entity_id,r.component_digest,r.configuration_revision,r.decision_source_id,r.decision_source_revision,
        r.binding_event_id,r.plan_digest,r.content_digest,c.mapping_revision AS confirmed_revision,
        c.principal_id,c.operation_id,
        CASE WHEN c.mapping_id=r.mapping_id AND c.mapping_revision=r.mapping_revision+1 AND
        b.document_json=r.document_json AND b.remote_revision=c.remote_blob_id AND b.manual_hash=r.manual_hash THEN 1 ELSE 0 END AS baseline_matches
        FROM trilium_identity_reviews r JOIN trilium_identity_review_confirmations c ON c.review_id=r.id AND c.scope_id=r.scope_id
        LEFT JOIN trilium_sync_baselines b ON b.mapping_id=c.mapping_id AND b.revision=c.mapping_revision AND b.scope_id=c.scope_id
        WHERE r.scope_id=? AND r.mapping_id IN (SELECT value FROM json_each(?))
        ORDER BY c.mapping_revision DESC,r.id LIMIT ?''',(scope,json.dumps([row['id'] for row in active_maps]),max_reviews+1)).fetchall()
    if len(reviews)>max_reviews:fail('TRILIUM_IDENTITY_REVIEW_LIMIT','Confirmed review admission exceeds its complete inventory budget.')
    latest={}
    for row in reviews:
        if row['mapping_id'] in latest:
            if row['confirmed_revision']==latest[row['mapping_id']]['confirmed_revision']:
                fail('MAPPING_INTEGRITY','Competing confirmations claim the same mapping baseline.')
            continue
        latest[row['mapping_id']]=row
    trust=EvidenceTrust(store);connections=TriliumConnections(store);access=LegacyAccess(store);approved=[]
    for mapped in active_maps:
        review=latest.get(mapped['id'])
        if review is None:reasons.add('NOTE_REVIEW_MISSING');continue
        if not review['baseline_matches']:fail('MAPPING_INTEGRITY','Review baseline proof is incomplete.')
        if (review['canonical_entity_id']!=root or review['component_digest']!=fingerprint
                or review['instance_id']!=mapped['instance_id'] or review['note_id']!=mapped['note_id']
                or mapped['revision']<review['confirmed_revision']):
            reasons.add('COMPONENT_REVIEW_STALE');continue
        # A raw confirmation row is not a native review command receipt.
        if not confirmed_review_receipt(store,scope,review_id=review['id'],content_digest=review['content_digest'],
                mapping_id=mapped['id'],mapping_revision=review['confirmed_revision'],principal_id=review['principal_id'],operation_id=review['operation_id']):
            reasons.add('NATIVE_CONFIRMATION_REQUIRED');continue
        binding=access.note_targets(session,scope,instance_id=mapped['instance_id'],note_id=mapped['note_id'])
        event=store.db.execute('SELECT * FROM migration_decision_events WHERE id=? AND scope_id=?',(binding['event_id'],scope)).fetchone()
        if binding['entity_ids']!=[root] or event is None:
            reasons.add('NOTE_BINDING_CHANGED');continue
        try:decision=json.loads(event['decision_json'])
        except (ValueError,TypeError):fail('MAPPING_INTEGRITY','Note decision metadata is invalid.')
        if (event['action']!='bind_entity' or event['target_entity_id']!=root or event['previous_event_id']!=review['binding_event_id']
                or event['document_digest']!=review['plan_digest'] or not isinstance(decision,dict)
                or decision.get('identity_review_id')!=review['id'] or decision.get('decision_source_id')!=review['decision_source_id']
                or decision.get('decision_source_revision')!=review['decision_source_revision']):
            reasons.add('NOTE_BINDING_CHANGED');continue
        config=connections.get(session,scope,instance_id=mapped['instance_id'])
        if (config['revision']!=review['configuration_revision'] or not config['values']
                or not config['values']['enabled'] or config['values']['mode']!='read_write'):
            reasons.add('CONNECTION_CHANGED');continue
        proof=trust.source_get(session,scope,review['decision_source_id'])
        if (proof['status']!='verified' or proof.get('source_revision')!=review['decision_source_revision']
                or proof['lineage']['invalid_ancestor'] or proof['lineage']['model_derived']):
            reasons.add('DECISION_EVIDENCE_UNAVAILABLE');continue
        baseline=store.db.execute('SELECT document_json FROM trilium_sync_baselines WHERE mapping_id=? AND scope_id=? AND revision=?',
            (mapped['id'],scope,mapped['revision'])).fetchone()
        try:document=json.loads(baseline[0]) if baseline else None
        except (ValueError,TypeError):fail('MAPPING_INTEGRITY','Current mapping baseline is invalid.')
        if not isinstance(document,dict) or document.get('entity_id')!=root:
            fail('MAPPING_INTEGRITY','Current mapping baseline identity differs.')
        approved.append({'mapping_id':mapped['id'],'review_id':review['id'],'confirmed_revision':review['confirmed_revision']})
    admitted={row['mapping_id'] for row in approved};current_pushes=0;versions={row['id']:row['revision'] for row in maps}
    for attempt_id in interlock['unresolved_push_attempt_ids']:
        attempt=store.db.execute('''SELECT i.mapping_id,i.mapping_revision,i.configuration_revision
            FROM trilium_push_attempts a JOIN trilium_write_intents i ON i.id=a.intent_id AND i.scope_id=a.scope_id
            WHERE a.id=? AND a.scope_id=?''',(attempt_id,scope)).fetchone()
        review=latest.get(attempt['mapping_id']) if attempt else None
        # A normal delivery staged *after* this identity confirmation is not a
        # new identity decision. Its own native version/CAS/recovery guards must
        # remain usable, including while that very delivery is awaiting ACK.
        if (attempt and attempt['mapping_id'] in admitted and review is not None
                and attempt['mapping_revision']>=review['confirmed_revision']
                and attempt['mapping_revision']<=versions[attempt['mapping_id']]
                and attempt['configuration_revision']==review['configuration_revision']):current_pushes+=1
        else:reasons.add('SYNCHRONIZATION_IN_FLIGHT')
    result={'schema':'seraph.trilium-sync-admission/1','resume_eligible':not reasons,'reasons':sorted(reasons),
        'component_digest':fingerprint,'component_entities':len(members),'mappings_checked':len(maps),
        'accepted_references_checked':checked,'approved_mappings':approved,'remote_observation_performed':False,
        'authorization_granted':False,'requires_fresh_sync_plan':True,'host_gates_unchanged':True,
        'identity_only':True,'transport_quiet':not interlock['blocked'],'pending_current_identity_pushes':current_pushes}
    if roles:result['note_roles']=roles
    return result


class TriliumSyncIdentity:
    def __init__(self,store):self.store=store
    def list(self,session,scope_id,*,instance_id=None,after='',limit=25):
        if type(limit) is not int or not 1<=limit<=100:fail('INPUT_INVALID','Use a page limit from 1 to 100.')
        if not isinstance(after,str) or len(after)>200 or after!=after.strip():fail('INPUT_INVALID','Use the returned mapping cursor.')
        if instance_id is not None:instance_id=text(instance_id,'instance_id')
        with self.store.transaction(read_only=True):
            self.store._authorize(session,scope_id,'read')
            where=' AND m.instance_id=?' if instance_id is not None else ''
            args=[scope_id,after]+([instance_id] if instance_id is not None else [])+[limit+1]
            rows=self.store.db.execute('''SELECT m.id AS mapping_id,m.instance_id,m.entity_id,m.note_id,m.revision AS mapping_revision,v.name
                FROM trilium_sync_maps m JOIN entities e ON e.id=m.entity_id AND e.scope_id=m.scope_id
                JOIN entity_revisions v ON v.entity_id=e.id AND v.scope_id=e.scope_id AND v.revision=e.current_revision
                WHERE m.scope_id=? AND m.id>?'''+where+' ORDER BY m.id LIMIT ?',args).fetchall()
            return {'items':[dict(row) for row in rows[:limit]],'has_more':len(rows)>limit,
                'next_after':rows[limit-1]['mapping_id'] if len(rows)>limit else None}
    def get(self,session,scope_id,*,mapping_id):
        from .trilium_identity import identity_status
        mapping_id=text(mapping_id,'mapping_id')
        with self.store.transaction(read_only=True):
            self.store._authorize(session,scope_id,'read')
            row=self.store.db.execute('SELECT entity_id,instance_id,note_id,revision FROM trilium_sync_maps WHERE id=? AND scope_id=?',(mapping_id,scope_id)).fetchone()
            if row is None:fail('NOT_FOUND','Mapping unavailable.')
            status=identity_status(self.store,scope_id,row['entity_id'],session=session,instance=row['instance_id'],mapping_id=mapping_id)
            result={'mapping_id':mapping_id,'mapping_revision':row['revision'],'entity_id':row['entity_id'],
                'instance_id':row['instance_id'],'note_id':row['note_id'],**status,'remote_observation_performed':False,'authorization_granted':False,
                'reasons':status['admission']['reasons'] if 'admission' in status else ['MAPPING_NOT_CANONICAL'] if status['blocked'] else [],
                'requires_fresh_sync_plan':True,'host_gates_unchanged':True,'identity_verification_transferred':False,'identity_only':True}
            if status.get('sync_suspension',{}).get('paused'):
                if 'admission' not in status and not status['resolution']['redirected']:result['reasons']=[]
                result['reasons']=list(result['reasons'])+['NOTE_SYNCHRONIZATION_PAUSED']
                result['identity_only']=False
            root=status['resolution']['canonical_id']
            if self.store.db.execute('SELECT 1 FROM trilium_note_selection_revisions WHERE scope_id=? AND canonical_entity_id=? AND instance_id=? LIMIT 1',(scope_id,root,row['instance_id'])).fetchone():
                from .trilium_note_selection_roles import current_selection
                result['note_selection']=current_selection(self.store,session,scope_id,root,row['instance_id'])
                from .trilium_note_role_steps import role_for_mapping
                result['note_role']=role_for_mapping(self.store,session,scope_id,root,row['instance_id'],mapping_id)
            return result
