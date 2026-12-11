"""Live approval eligibility along active native evidence inheritance only."""
from pathlib import Path
from .core import fail,revision,digest
from .interpretation_decision import _inspect_in_snapshot
from .evidence_inheritance import _Reader

SQL="""SELECT CASE WHEN json_valid(result_json) THEN json_extract(result_json,'$.request.to_revision') END version
 FROM operations INDEXED BY endpoint_review_bindings
 WHERE operation_id GLOB 'endpoint-review-binding:*'
 AND workspace_id=(SELECT workspace_id FROM scopes WHERE id=?)
 AND CASE WHEN json_valid(result_json) THEN json_extract(result_json,'$.scope_id') END=?
 AND CASE WHEN json_valid(result_json) THEN json_extract(result_json,'$.request.assertion_id') END=?
 ORDER BY version LIMIT 2001"""


def verify_schema(store):
    sql=Path(__file__).with_name('migration_v76.sql').read_text()
    expected='CREATE INDEX '+sql.split('CREATE INDEX ',1)[1].strip().rstrip(';')
    row=store.db.execute("SELECT sql FROM sqlite_master WHERE name='endpoint_review_bindings' AND type='index'").fetchone()
    if not row or row[0]!=expected:fail('SCHEMA_VERSION','Endpoint review binding lookup index is missing or incompatible.')


def has_bindings(store,scope):
    # Internal metadata precheck; callers retain their own scope authorization.
    return store.db.execute("""SELECT 1 FROM operations INDEXED BY endpoint_review_bindings
        WHERE operation_id GLOB 'endpoint-review-binding:*' AND workspace_id=(SELECT workspace_id FROM scopes WHERE id=?) LIMIT 1""",(scope,)).fetchone() is not None


def check(store,session,scope,assertion,version):
    if not store.db.in_transaction or store._transaction_token is None:
        fail('INTERPRETATION_CONTEXT','Check endpoint dependencies in an authorized managed snapshot.')
    store._authorize(session,scope,'read')
    return _check_in_snapshot(store,scope,assertion,version)


def _check_in_snapshot(store,scope,assertion,version):
    if not store.db.in_transaction or store._transaction_token is None:
        fail('INTERPRETATION_CONTEXT','Check endpoint dependencies in an authorized managed snapshot.')
    version=revision(version)
    # Prefix lookup also detects malformed native binding receipts. Filtering
    # only valid JSON could mistake a damaged approval for "no approval".
    if not has_bindings(store,scope):return dict(applicable=True,bindings_checked=0,required_revisions=[],inactive_revisions=[],review_sources=[],review_entities=[],input_digest=digest([]),metadata_only=True)
    bindings=store.db.execute(SQL,(scope,scope,assertion)).fetchall()
    if len(bindings)>2000:fail('INTERPRETATION_REVIEW_LIMIT','Complete approval history exceeds its revision budget.')
    versions=[r['version'] for r in bindings]
    if any(type(v) is not int or v<2 for v in versions) or len(set(versions))!=len(versions):
        fail('MAPPING_INTEGRITY','Endpoint approval history has invalid or repeated revision bindings.')
    pending=[version];seen=set();required=[];inactive=[];reader=_Reader(store,scope);sources=set();entities=set();inputs=[]
    while pending:
        current=pending.pop()
        if current in seen:continue
        seen.add(current)
        if len(seen)>2000:fail('INTERPRETATION_REVIEW_LIMIT','Active approval ancestry exceeds its revision budget.')
        audit=_inspect_in_snapshot(store,scope,assertion,current)
        if current in versions and not audit['recorded']:fail('MAPPING_INTEGRITY','Indexed endpoint approval lacks a native binding.')
        if audit['recorded']:
            if not audit['native_binding_verified']:fail('MAPPING_INTEGRITY','Endpoint approval lacks a verified native binding.')
            inputs.append([current,audit['input_digest']])
            required.append(current)
            sources.add((audit['source_id'],audit['source_revision']));entities.update(audit['review_entity_ids'])
            if not audit['current_applicability_proven']:inactive.append(current)
        children=store.db.execute('''SELECT c.id,h.from_revision FROM evidence_contributions c JOIN evidence_identity_derivations h
            ON h.contribution_id=c.id AND h.scope_id=c.scope_id
            WHERE c.scope_id=? AND c.assertion_id=? AND c.assertion_revision=? ORDER BY c.id LIMIT 1001''',(scope,assertion,current)).fetchall()
        if len(children)>1000:fail('INTERPRETATION_REVIEW_LIMIT','Active inherited contribution inventory exceeds its budget.')
        reader.charge(len(children))
        for child in children:
            state=reader.state(child['id'])
            if state['active_roots']:
                if child['from_revision']!=current-1:fail('MAPPING_INTEGRITY','Approval ancestry must use adjacent native revisions.')
                pending.append(child['from_revision'])
    return dict(applicable=not inactive,bindings_checked=len(required),required_revisions=sorted(required),inactive_revisions=sorted(inactive),
        review_sources=[dict(source_id=sid,source_revision=ver) for sid,ver in sorted(sources)],review_entities=sorted(entities),input_digest=digest(sorted(inputs)),metadata_only=True)
