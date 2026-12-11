"""Read-only literal endpoint retention audit, never an identity write waiver."""
import sqlite3
from contextlib import closing
from functools import lru_cache
from pathlib import Path
from .core import fail,digest,PlatformError
from .assertion_interpretation import AssertionInterpretation

TABLE='assertion_interpretations'


def _objects(db):
    from .scope_mutation_tracking import without_owned_hooks
    return without_owned_hooks(db.execute("SELECT name,sql FROM sqlite_master WHERE name=? OR tbl_name=?",(TABLE,TABLE)))


@lru_cache(maxsize=1)
def _native_schema():
    # Only schema objects, no data or FK relaxation on the application store.
    with closing(sqlite3.connect(':memory:')) as db:
        db.executescript(Path(__file__).with_name('migration_v72.sql').read_text())
        return _objects(db)


def interpretation_reference_contract(store,scope):
    if not store.db.in_transaction or store._transaction_token is None:
        fail('ENTITY_REDIRECT_CONTEXT','Inspect retained interpretations in an authorized snapshot.')
    expected=_native_schema();schema_ok=_objects(store.db)==expected;reasons=[]
    if not schema_ok:reasons.append('INTERPRETATION_SCHEMA_UNREVIEWED')
    if not schema_ok:
        return dict(schema='seraph.interpretation-reference-contract/1',complete=False,supported=False,schema_supported=False,
            reason_codes=reasons,rows_checked=0,records_intact=False,interpretations_rewritten=False,writer_ready=False,retention_supported=False)
    # Audit a complete metadata budget before materializing opaque native fields.
    columns=('scope_id','assertion_id','field','stored_entity_id','retained_entity_id','body_fingerprint','basis_digest','principal_id','operation_id')
    sizes='+'.join('length(CAST('+name+' AS BLOB))' for name in columns)
    count,metadata_bytes=store.db.execute('SELECT count(*),coalesce(sum(row_bytes),0) FROM (SELECT '+sizes+
        ' AS row_bytes FROM assertion_interpretations WHERE scope_id=? LIMIT 2001)',(scope,)).fetchone()
    if count>2000 or metadata_bytes>8*1024*1024:fail('MERGE_PREVIEW_LIMIT','Complete interpretation metadata exceeds its row/byte budget.')
    rows=store.db.execute('''SELECT i.*,length(CAST(r.body_json AS BLOB)) body_bytes,
        r.assertion_id parent_assertion,s.id stored_exists,t.id retained_exists,
        CASE WHEN p.workspace_id=c.workspace_id THEN 1 ELSE 0 END actor_scope_valid
        FROM assertion_interpretations i
        LEFT JOIN assertion_revisions r ON r.scope_id=i.scope_id AND r.assertion_id=i.assertion_id AND r.revision=i.assertion_revision
        LEFT JOIN entities s ON s.scope_id=i.scope_id AND s.id=i.stored_entity_id
        LEFT JOIN entities t ON t.scope_id=i.scope_id AND t.id=i.retained_entity_id
        LEFT JOIN principals p ON p.id=i.principal_id LEFT JOIN scopes c ON c.id=i.scope_id
        WHERE i.scope_id=? ORDER BY i.assertion_id,i.assertion_revision,i.field LIMIT 2001''',(scope,)).fetchall()
    if len(rows)>2000:fail('MERGE_PREVIEW_LIMIT','Complete retained-interpretation audit exceeds its row budget.')
    versions={}
    for row in rows:versions[(row['assertion_id'],row['assertion_revision'])]=row['body_bytes'] or 0
    if sum(versions.values())>800000:fail('MERGE_PREVIEW_LIMIT','Complete retained-interpretation bodies exceed their shared budget.')
    api=AssertionInterpretation(store);checked={};fingerprints=[];intact=True
    for row in rows:
        valid=bool(row['parent_assertion'] and row['stored_exists'] and row['retained_exists'] and row['actor_scope_valid'])
        pair=(row['assertion_id'],row['assertion_revision'])
        if valid:
            try:
                if pair not in checked:checked[pair]=api._interpret_in_snapshot(scope,*pair)
                endpoint=checked[pair]['endpoints'].get(row['field'])
                valid=bool(endpoint and endpoint['pinned'] and endpoint['stored_entity_id']==row['stored_entity_id']
                    and endpoint['interpreted_entity_id']==row['retained_entity_id'] and checked[pair]['body_fingerprint']==row['body_fingerprint'])
            except PlatformError as error:
                if error.code!='MAPPING_INTEGRITY':raise
                valid=False
        intact=intact and valid
        fingerprints.append(digest({key:row[key] for key in ('scope_id','assertion_id','assertion_revision','field',
            'stored_entity_id','retained_entity_id','body_fingerprint','basis_digest','principal_id','operation_id')}))
    if not intact:reasons.append('INTERPRETATION_REFERENCE_INTEGRITY')
    # A correct retained row does not prove that current-version copying, key
    # ownership, and all compensation writers implement literal semantics.
    if rows:reasons.append('INTERPRETATION_WRITE_HANDLER_REQUIRED')
    return dict(schema='seraph.interpretation-reference-contract/1',complete=True,supported=not reasons,schema_supported=True,
        records_intact=intact,rows_checked=len(rows),revisions_checked=len(versions),inventory_digest=digest(fingerprints),
        policy_fingerprint=digest(expected),reason_codes=reasons,interpretations_rewritten=False,
        retained_ids_resolved_again=False,writer_ready=not rows,
        current_revision_copy_requires_handler=bool(rows),raw_content_returned=False,
        retention_supported=intact,retention_policy='preserve-native-immutable-interpretations/1')
