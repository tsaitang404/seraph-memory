"""Explicit independent review for reinterpreting current fixed endpoints.

This authorizes only an adjacent candidate, never an identity merge, deletion,
key takeover, independent support, confidence transfer or acceptance.
"""
import json
from .core import fail,digest,encode,revision,text
from .assertion_interpretation import AssertionInterpretation
from .entity_redirects import EntityRedirects
from .entity_split_support import _unique_pairs
from .privacy import credential_like


def _authority(store,session,scope):
    if not store.db.in_transaction or store._transaction_token is None:
        fail('INTERPRETATION_CONTEXT','Review endpoint meaning in an authorized managed snapshot.')
    store._admin(session)
    for permission in ('read','write','accept'):store._authorize(session,scope,permission)


def _fields(fields):
    if type(fields) is not list or not fields or any(v not in ('subject_id','object_entity_id') for v in fields) or len(set(fields))!=len(fields):
        fail('INPUT_INVALID','Choose each fixed current endpoint at most once.')
    return sorted(fields)


def template(store,session,scope,assertion,version,body,fields):
    _authority(store,session,scope)
    return _template_in_snapshot(store,session,scope,assertion,version,body,fields)


def template_for_preview(store,session,scope,assertion,version,body,fields):
    """Admin/read metadata only; preparing a document is not approving it."""
    store._admin(session);store._authorize(session,scope,'read')
    return _template_in_snapshot(store,session,scope,assertion,version,body,fields)


def _template_in_snapshot(store,session,scope,assertion,version,body,fields):
    if not store.db.in_transaction or store._transaction_token is None:
        fail('INTERPRETATION_CONTEXT','Read the exact endpoint template in a managed snapshot.')
    version=revision(version)
    fields=_fields(fields)
    current=store.get_assertion(session,scope,assertion)
    if current['current_revision']!=version:fail('REVISION_CONFLICT','Review the exact current assertion version.')
    if current.get('content_suppressed'):fail('SOURCE_USE_BLOCKED','Stopped knowledge cannot supply current endpoint review.')
    proposed,_=store._body(scope,body);strip=lambda b:{k:v for k,v in b.items() if k not in ('subject_id','object_entity_id')}
    if strip(proposed)!=strip(current['body']):fail('EVIDENCE_INHERITANCE_NOT_IDENTITY_ONLY','Endpoint review may change only entity endpoints.')
    if credential_like(encode(proposed)):fail('CREDENTIAL_CONTENT','Protected knowledge requires separate review.')
    meaning=AssertionInterpretation(store)._interpret_in_snapshot(scope,assertion,version)
    resolver=EntityRedirects(store);choices={}
    for field in sorted(fields):
        old=meaning['endpoints'].get(field)
        if not old or not old['pinned'] or field not in proposed:
            fail('INTERPRETATION_REVIEW_REQUIRED','Review only existing fixed current endpoints.')
        resolved=resolver._resolve_in_snapshot(scope,proposed[field]);target=store.get_entity(session,scope,resolved['canonical_id'])
        retained=store.get_entity(session,scope,old['interpreted_entity_id'])
        choices[field]=dict(stored_entity_id=old['stored_entity_id'],retained_entity_id=old['interpreted_entity_id'],
            proposed_stored_entity_id=proposed[field],target_entity_id=resolved['canonical_id'],
            target_entity_revision=target['current_revision'],retained_entity_revision=retained['current_revision'],
            target_resolution_digest=digest(resolved))
    return dict(schema='seraph.current-endpoint-review/1',scope_id=scope,assertion_id=assertion,assertion_revision=version,
        decision='reinterpret_fixed_endpoints',before_body_fingerprint=meaning['body_fingerprint'],before_meaning_digest=digest(meaning),
        proposed_body_fingerprint=digest(proposed),endpoints=choices,knowledge_accepted=False,identity_merge_authorized=False)


def state(store,session,scope,reference):
    _authority(store,session,scope)
    return _state_in_snapshot(store,session,scope,reference)


def _state_in_snapshot(store,session,scope,reference):
    if not store.db.in_transaction or store._transaction_token is None:
        fail('INTERPRETATION_CONTEXT','Read endpoint review evidence in a managed snapshot.')
    if type(reference) is not dict or set(reference)!={'source_id','source_revision','fields'}:
        fail('INPUT_INVALID','Use an exact endpoint review source and selected fields.')
    fields=_fields(reference['fields'])
    sid=text(reference['source_id'],'source_id');version=revision(reference['source_revision'])
    if sid!=reference['source_id']:fail('INPUT_INVALID','Use an exact review source identifier.')
    size=store.db.execute('SELECT length(CAST(content AS BLOB)) FROM source_revisions WHERE scope_id=? AND source_id=? AND revision=?',(scope,sid,version)).fetchone()
    if size is None:fail('NOT_FOUND','Endpoint review source is unavailable.')
    if size[0]>65536:fail('INTERPRETATION_REVIEW_LIMIT','Endpoint review exceeds its complete byte budget.')
    from .trust import EvidenceTrust
    from .migration_quarantine import source_held
    proof=EvidenceTrust(store).source_get(session,scope,sid)
    if (proof['status']!='verified' or proof.get('source_revision')!=version or proof['lineage']['model_derived']
            or proof['lineage']['invalid_ancestor'] or source_held(store,scope,sid)):
        fail('INTERPRETATION_REVIEW_REQUIRED','Use current independently verified endpoint decision evidence.')
    snapshot=store.get_source(session,scope,sid,version)
    try:document=json.loads(snapshot['content'],object_pairs_hook=_unique_pairs)
    except (ValueError,TypeError,RecursionError):fail('INTERPRETATION_REVIEW_REQUIRED','Use the exact structured endpoint review.')
    attestation=store.db.execute('SELECT * FROM source_attestations WHERE scope_id=? AND source_id=? AND revision=?',
        (scope,sid,proof['attestation_revision'])).fetchone()
    if attestation is None:fail('MAPPING_INTEGRITY','Verified endpoint source has no native attestation.')
    return document,dict(source_id=sid,source_revision=version,document_digest=digest(document),
        source_state_digest=digest(proof),review_bytes=size[0],fields=fields,
        attestation_revision=proof['attestation_revision'],attestation_digest=digest(dict(attestation)))


def verify(store,session,scope,assertion,version,body,reference):
    document,proof=state(store,session,scope,reference)
    expected=template(store,session,scope,assertion,version,body,reference['fields'])
    if encode(document)!=encode(expected):fail('INTERPRETATION_REVIEW_REQUIRED','Review must bind the exact current meaning, body and endpoint targets.')
    return proof


def verify_for_preview(store,session,scope,assertion,version,body,reference):
    store._admin(session);store._authorize(session,scope,'read')
    if not store.db.in_transaction or store._transaction_token is None:
        fail('INTERPRETATION_CONTEXT','Inspect review evidence in a managed snapshot.')
    document,proof=_state_in_snapshot(store,session,scope,reference)
    expected=template_for_preview(store,session,scope,assertion,version,body,reference['fields'])
    if encode(document)!=encode(expected):fail('INTERPRETATION_REVIEW_REQUIRED','Review must bind the exact current meaning, body and endpoint targets.')
    return proof


def unchanged(store,session,scope,proof):
    reference={key:proof[key] for key in ('source_id','source_revision','fields')}
    if state(store,session,scope,reference)[1]!=proof:fail('REVISION_CONFLICT','Endpoint review evidence changed during candidate creation.')


def _operation(principal,parent,assertion):
    return 'endpoint-review-binding:'+digest([principal,parent,assertion])


def bind(store,session,scope,assertion,version,parent_operation,parent_input_digest,proof):
    """Seal the review in the existing immutable native operation ledger."""
    _authority(store,session,scope)
    api=AssertionInterpretation(store);current=store.get_assertion(session,scope,assertion)
    if current['revision']!=version+1 or current['operation_id']!=parent_operation:
        fail('REVISION_CONFLICT','Bind review only to its newly appended adjacent candidate.')
    document,checked=state(store,session,scope,{key:proof[key] for key in ('source_id','source_revision','fields')})
    if checked!=proof:fail('REVISION_CONFLICT','Endpoint review evidence changed during candidate creation.')
    meaning=api._interpret_in_snapshot(scope,assertion,version+1)
    if (digest(api._body(scope,assertion,version))!=document['before_body_fingerprint']
            or any(meaning['endpoints'][field]['interpreted_entity_id']!=document['endpoints'][field]['target_entity_id'] for field in proof['fields'])):
        fail('MAPPING_INTEGRITY','Reviewed endpoints differ from the new native candidate.')
    request=dict(scope_id=scope,assertion_id=assertion,from_revision=version,to_revision=version+1,
        parent_operation_id=parent_operation,parent_input_digest=parent_input_digest,review=checked,document=document,
        before_body_fingerprint=document['before_body_fingerprint'],after_body_fingerprint=meaning['body_fingerprint'],
        after_meaning_digest=digest(meaning))
    operation=_operation(session.principal_id,parent_operation,assertion);principal=store._principal(session)
    if store.db.execute('SELECT 1 FROM operations WHERE workspace_id=? AND principal_id=? AND operation_id=?',
            (principal['workspace_id'],session.principal_id,operation)).fetchone():
        fail('INTERPRETATION_REVIEW_REUSED','An existing review binding cannot be adopted by a new revision.')
    result=dict(schema='seraph.current-endpoint-binding/1',scope_id=scope,request=request,
        metadata_only=True,knowledge_accepted=False,identity_merge_authorized=False)
    return store._command(session,scope,'accept',operation,'assertion.endpoint_review_bind',request,lambda:result)


def inspect(store,session,scope,assertion,version):
    """Read immutable approval history separately from its current applicability."""
    version=revision(version)
    with store.transaction(read_only=True):
        store._authorize(session,scope,'read')
        return _inspect_in_snapshot(store,scope,assertion,version)


def _inspect_in_snapshot(store,scope,assertion,version):
    if not store.db.in_transaction or store._transaction_token is None:
        fail('INTERPRETATION_CONTEXT','Audit endpoint review in an authorized managed snapshot.')
    version=revision(version)
    from .split_preparation_checkpoint import receipt_ledger_intact
    if not receipt_ledger_intact(store):fail('MAPPING_INTEGRITY','Review audit requires the immutable native receipt ledger.')
    record=store.db.execute('''SELECT r.operation_id FROM assertion_revisions r JOIN assertions a ON a.id=r.assertion_id
        WHERE a.scope_id=? AND a.id=? AND r.revision=?''',(scope,assertion,version)).fetchone()
    if not record:fail('NOT_FOUND','Assertion revision is unavailable.')
    contributors=store.db.execute('''SELECT c.workspace_id,c.principal_id,c.operation_id FROM evidence_contributions c
        WHERE c.scope_id=? AND c.assertion_id=? AND c.assertion_revision=? AND c.operation_id=? AND c.origin_kind='assertion.revise' LIMIT 2''',
        (scope,assertion,version,record['operation_id'])).fetchall()
    if not contributors:return dict(recorded=False,assertion_id=assertion,assertion_revision=version)
    if len(contributors)!=1:fail('MAPPING_INTEGRITY','Native revision attribution is ambiguous.')
    owner=contributors[0];operation=_operation(owner['principal_id'],owner['operation_id'],assertion)
    row=store.db.execute('SELECT input_digest,result_json FROM operations WHERE workspace_id=? AND principal_id=? AND operation_id=?',
        (owner['workspace_id'],owner['principal_id'],operation)).fetchone()
    if row is None:return dict(recorded=False,assertion_id=assertion,assertion_revision=version)
    if len(row['result_json'].encode())>200000:fail('INTERPRETATION_REVIEW_LIMIT','Review binding exceeds its complete audit budget.')
    try:
        value=json.loads(row['result_json'],object_pairs_hook=_unique_pairs);request=value['request'];proof=request['review'];document=request['document']
        valid=(value['schema']=='seraph.current-endpoint-binding/1' and value['scope_id']==scope and request['scope_id']==scope
            and request['assertion_id']==assertion and request['to_revision']==version and type(request['from_revision']) is int
            and request['from_revision']==version-1 and request['parent_operation_id']==record['operation_id']
            and row['input_digest']==digest(dict(kind='assertion.endpoint_review_bind',scope_id=scope,payload=request))
            and digest(document)==proof['document_digest'] and document['assertion_id']==assertion and document['assertion_revision']==version-1
            and document['schema']=='seraph.current-endpoint-review/1' and document['scope_id']==scope
            and document['decision']=='reinterpret_fixed_endpoints' and document['knowledge_accepted'] is False and document['identity_merge_authorized'] is False
            and set(document['endpoints'])==set(_fields(proof['fields'])) and document['before_body_fingerprint']==request['before_body_fingerprint'])
        parent=store.db.execute('SELECT input_digest,result_json FROM operations WHERE workspace_id=? AND principal_id=? AND operation_id=?',
            (owner['workspace_id'],owner['principal_id'],record['operation_id'])).fetchone()
        attestation=store.db.execute('SELECT * FROM source_attestations WHERE scope_id=? AND source_id=? AND revision=?',
            (scope,proof['source_id'],proof['attestation_revision'])).fetchone()
        valid=valid and bool(parent and len(parent['result_json'].encode())<=16384 and parent['input_digest']==request['parent_input_digest']
            and json.loads(parent['result_json'])==dict(assertion_id=assertion,revision=version)
            and attestation and digest(dict(attestation))==proof['attestation_digest']
            and attestation['status']=='verified' and attestation['source_revision']==proof['source_revision'])
        api=AssertionInterpretation(store)
        valid=valid and request['before_body_fingerprint']==digest(api._body(scope,assertion,version-1))
        valid=valid and request['after_body_fingerprint']==digest(api._body(scope,assertion,version))
    except (KeyError,TypeError,ValueError,RecursionError):valid=False
    if not valid:fail('MAPPING_INTEGRITY','Endpoint review binding differs from native receipts, bodies or source attestation.')
    from .trust import EvidenceTrust
    from .migration_quarantine import source_held
    trust=EvidenceTrust(store);current=trust._source_get_in_snapshot(scope,proof['source_id'])
    heads=set();lineage=trust.lineage(scope,proof['source_id'],current['current_source_revision'],_head_dependencies=heads)
    source_dependencies=[]
    for sid in sorted(heads):
        source=store.db.execute('SELECT current_revision FROM sources WHERE scope_id=? AND id=?',(scope,sid)).fetchone()
        head=trust._head('source',scope,sid)
        source_dependencies.append([sid,source[0] if source else None,dict(head) if head else None])
    source_matches=(digest(current)==proof['source_state_digest'] and current['status']=='verified'
        and not current['lineage']['invalid_ancestor'] and not current['lineage']['model_derived'] and not source_held(store,scope,proof['source_id']))
    context_matches=True;resolver=EntityRedirects(store);contexts=[]
    for endpoint in document['endpoints'].values():
        resolved=resolver._resolve_in_snapshot(scope,endpoint['proposed_stored_entity_id'])
        target=store.db.execute('SELECT current_revision FROM entities WHERE scope_id=? AND id=?',(scope,endpoint['target_entity_id'])).fetchone()
        retained=store.db.execute('SELECT current_revision FROM entities WHERE scope_id=? AND id=?',(scope,endpoint['retained_entity_id'])).fetchone()
        if not target or not retained:fail('NOT_FOUND','Reviewed endpoint is unavailable.')
        contexts.append([resolved,target['current_revision'],retained['current_revision']])
        context_matches=context_matches and digest(resolved)==endpoint['target_resolution_digest'] and target['current_revision']==endpoint['target_entity_revision'] and retained['current_revision']==endpoint['retained_entity_revision']
    meaning=digest(api._interpret_in_snapshot(scope,assertion,version));meaning_matches=meaning==request['after_meaning_digest']
    input_digest=digest(dict(binding=row['input_digest'],source=current,source_dependencies=source_dependencies,
        lineage={k:sorted(v) if isinstance(v,set) else v for k,v in lineage.items()},source_held=source_held(store,scope,proof['source_id']),
        endpoints=contexts,meaning=meaning))
    return dict(schema='seraph.current-endpoint-review-audit/1',recorded=True,assertion_id=assertion,assertion_revision=version,
        source_id=proof['source_id'],source_revision=proof['source_revision'],fields=proof['fields'],native_binding_verified=True,input_digest=input_digest,
        review_entity_ids=sorted({endpoint[key] for endpoint in document['endpoints'].values() for key in ('target_entity_id','retained_entity_id')}),
        source_currently_matches=source_matches,target_context_currently_matches=context_matches,
        meaning_currently_matches=meaning_matches,current_applicability_proven=source_matches and context_matches and meaning_matches,
        metadata_only=True,knowledge_accepted=False,identity_merge_authorized=False)
