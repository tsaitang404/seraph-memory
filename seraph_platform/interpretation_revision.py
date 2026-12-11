"""Same-command copying of unchanged, already-retained endpoint meaning.

An explicit endpoint change still follows ordinary canonical identity rules.
No caller chooses retained IDs, no old row is edited, and no support is granted.
"""
from dataclasses import dataclass
from .core import fail,digest,encode,revision
from .assertion_identity import canonical_body
from .assertion_interpretation import AssertionInterpretation
from .entity_redirects import EntityRedirects


@dataclass(frozen=True)
class RevisionCopy:
    store: object
    token: object
    principal_id: str
    document: dict
    seal: str
    preview_only: bool = False

    @property
    def body(self):return self.document['body']
    @property
    def identity_body(self):return self.document['identity_body']
    @property
    def key(self):return self.document['identity_key']


def prepare(store,session,scope,assertion,from_revision,body,*,_restore_revision=None,_endpoint_review=None,_preview=False):
    if not store.db.in_transaction or store._transaction_token is None:
        fail('INTERPRETATION_CONTEXT','Prepare revision meaning in a managed authorized snapshot.')
    if _preview and (not store.db.execute('PRAGMA query_only').fetchone()[0] or _restore_revision is not None):
        fail('INTERPRETATION_CONTEXT','Preview interpretation must stay in an independent read-only snapshot.')
    from_revision=revision(from_revision)
    decision=None
    if _endpoint_review is not None:
        if _restore_revision is not None:fail('INPUT_INVALID','Choose historical restoration or current reinterpretation, not both.')
        from .interpretation_decision import verify,verify_for_preview
        decision=(verify_for_preview if _preview else verify)(store,session,scope,assertion,from_revision,body,_endpoint_review)
    copy_from=from_revision if _restore_revision is None else revision(_restore_revision)
    if _restore_revision is not None:
        store._admin(session)
        for permission in ('read','write','accept'):store._authorize(session,scope,permission)
        if copy_from>from_revision:fail('REVISION_CONFLICT','Restore only an existing earlier revision of the same assertion.')
        api=AssertionInterpretation(store);historical=api._body(scope,assertion,copy_from);current=api._body(scope,assertion,from_revision)
        incoming,_=store._body(scope,body);strip=lambda b:{k:v for k,v in b.items() if k not in ('subject_id','object_entity_id')}
        if strip(incoming)!=strip(historical) or strip(current)!=strip(historical):
            fail('EVIDENCE_INHERITANCE_NOT_IDENTITY_ONLY','Historical meaning restoration may change only identity endpoints.')
        from .source_blocks import assertion_blocked
        if assertion_blocked(store,scope,assertion,copy_from):fail('SOURCE_USE_BLOCKED','Stopped historical knowledge cannot supply restored meaning.')
    rows=store.db.execute('SELECT * FROM assertion_interpretations WHERE scope_id=? AND assertion_id=? AND assertion_revision=? ORDER BY field',
        (scope,assertion,copy_from)).fetchall()
    copies=[];source_fingerprint=None
    if not rows:
        stored,key=canonical_body(store,scope,body);identity=stored
    else:
        store._authorize(session,scope,'read')
        head=store.db.execute('SELECT current_revision FROM assertions WHERE scope_id=? AND id=?',(scope,assertion)).fetchone()
        if not head or head[0]!=from_revision:fail('REVISION_CONFLICT','Prepare from the exact current assertion revision.')
        from .source_blocks import assertion_blocked
        if assertion_blocked(store,scope,assertion,copy_from):fail('SOURCE_USE_BLOCKED','Stopped knowledge cannot supply retained meaning to a new revision.')
        api=AssertionInterpretation(store);old=api._body(scope,assertion,copy_from)
        meaning=api._interpret_in_snapshot(scope,assertion,copy_from)
        if {row['field'] for row in rows}!={field for field,endpoint in meaning['endpoints'].items() if endpoint['pinned']}:
            fail('MAPPING_INTEGRITY','Original retained endpoint inventory is invalid.')
        source_fingerprint=meaning['body_fingerprint'];original,_=store._body(scope,body)
        stored=dict(original);identity=dict(original);resolver=EntityRedirects(store)
        by_field={row['field']:row for row in rows}
        for field in ('subject_id','object_entity_id'):
            if field not in stored:continue
            endpoint=meaning['endpoints'].get(field)
            if _restore_revision is not None and endpoint and endpoint['pinned'] and original[field]!=old.get(field):
                fail('HISTORICAL_INTERPRETATION_REVIEW_REQUIRED','Keep the historical stored endpoint when restoring its fixed meaning.')
            if endpoint and endpoint['pinned'] and original[field]==old.get(field) and (decision is None or field not in decision['fields']):
                identity[field]=endpoint['interpreted_entity_id']
                copies.append(dict(field=field,stored_entity_id=stored[field],retained_entity_id=identity[field],
                    source_pin_digest=digest(dict(by_field[field]))))
            else:
                stored[field]=resolver._resolve_in_snapshot(scope,stored[field])['canonical_id'];identity[field]=stored[field]
        if original.get('object_entity_id') is not None and original.get('subject_id')!=original.get('object_entity_id') and identity.get('subject_id')==identity.get('object_entity_id'):
            fail('IDENTITY_REVIEW_REQUIRED','Revision normalization introduces a self relation; review the endpoints.')
        stored,_=store._body(scope,stored);identity,key=store._body(scope,identity)
    document=dict(schema='seraph.revision-interpretation-copy/2',scope_id=scope,assertion_id=assertion,from_revision=from_revision,copy_from_revision=copy_from,
        source_body_fingerprint=source_fingerprint,body=stored,identity_body=identity,identity_key=key,copies=copies,endpoint_review=decision)
    return RevisionCopy(store,store._transaction_token,session.principal_id,document,digest(document),preview_only=_preview)


def prepare_for_preview(store,session,scope,assertion,version,body,*,endpoint_review=None):
    store._admin(session);store._authorize(session,scope,'read')
    return prepare(store,session,scope,assertion,version,body,_endpoint_review=endpoint_review,_preview=True)


def carry(store,session,scope,plan,to_revision,operation_id):
    if (not isinstance(plan,RevisionCopy) or plan.store is not store or plan.token is not store._transaction_token
            or plan.preview_only or plan.principal_id!=session.principal_id or not store.db.in_transaction or store._transaction_token is None
            or store.db.execute('PRAGMA query_only').fetchone()[0]):
        fail('INTERPRETATION_CONTEXT','Carry meaning only in its original revision write transaction.')
    with store.transaction():
        for permission in ('read','write'):store._authorize(session,scope,permission)
        p=plan.document
        if p['copy_from_revision']!=p['from_revision']:
            store._admin(session);store._authorize(session,scope,'accept')
        if digest(p)!=plan.seal or p['scope_id']!=scope or revision(to_revision)!=p['from_revision']+1:
            fail('REVISION_CONFLICT','Prepared revision meaning changed.')
        row=store.db.execute('''SELECT r.body_json,r.operation_id,a.current_revision FROM assertion_revisions r JOIN assertions a
            ON a.id=r.assertion_id AND a.scope_id=r.scope_id WHERE r.scope_id=? AND r.assertion_id=? AND r.revision=?''',
            (scope,p['assertion_id'],to_revision)).fetchone()
        if not row or row['current_revision']!=to_revision or row['operation_id']!=operation_id or row['body_json']!=encode(plan.body):
            fail('REVISION_CONFLICT','Carry only into the newly appended exact current revision.')
        api=AssertionInterpretation(store)
        if digest(api._body(scope,p['assertion_id'],p['copy_from_revision']))!=p['source_body_fingerprint']:
            fail('REVISION_CONFLICT','Original immutable body changed before copying meaning.')
        copied=[]
        for entry in p['copies']:
            original=store.db.execute('SELECT * FROM assertion_interpretations WHERE scope_id=? AND assertion_id=? AND assertion_revision=? AND field=?',
                (scope,p['assertion_id'],p['copy_from_revision'],entry['field'])).fetchone()
            if (not original or digest(dict(original))!=entry['source_pin_digest']
                    or original['stored_entity_id']!=entry['stored_entity_id'] or original['retained_entity_id']!=entry['retained_entity_id']
                    or plan.body.get(entry['field'])!=entry['stored_entity_id']):
                fail('REVISION_CONFLICT','Retain only an unchanged original pinned endpoint.')
            basis=digest(dict(schema=p['schema'],source_pin_digest=entry['source_pin_digest'],from_revision=p['from_revision'],
                copy_from_revision=p['copy_from_revision'],
                target_body_fingerprint=digest(plan.body),field=entry['field'],operation_id=operation_id,principal_id=session.principal_id))
            store.db.execute('INSERT INTO assertion_interpretations VALUES (?,?,?,?,?,?,?,?,?,?)',
                (scope,p['assertion_id'],to_revision,entry['field'],entry['stored_entity_id'],entry['retained_entity_id'],
                 digest(plan.body),basis,session.principal_id,operation_id))
            copied.append(entry['field'])
        return copied
