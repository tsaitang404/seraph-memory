"""Controlled leaf rebuild for attributed original evidence withdrawal.

No foreign-key relaxation. The complete old schema and all existing rows must
match; unknown dependents and partial rebuilds fail before commit.
"""
import hashlib,json
from functools import lru_cache
from contextlib import closing
from pathlib import Path
from .core import fail

TABLE='evidence_contribution_withdrawals'
NATIVE_GUARD="""CREATE TRIGGER evidence_withdrawals_valid_context BEFORE INSERT ON evidence_contribution_withdrawals
WHEN NOT EXISTS(SELECT 1 FROM evidence_contributions c JOIN principals p ON p.id=NEW.principal_id
 WHERE c.id=NEW.contribution_id AND c.scope_id=NEW.scope_id AND c.workspace_id=NEW.workspace_id AND p.workspace_id=NEW.workspace_id
 AND (EXISTS(SELECT 1 FROM evidence_producer_bindings b WHERE b.contribution_id=c.id)
 OR (p.admin=1 AND c.origin_kind IN ('assertion.create','assertion.revise')
 AND NOT EXISTS(SELECT 1 FROM evidence_identity_derivations d WHERE d.contribution_id=c.id)
 AND length(c.id)=67 AND substr(c.id,1,3)='ec:'
 AND EXISTS(SELECT 1 FROM operations o JOIN principals a ON a.id=c.principal_id
 WHERE o.workspace_id=c.workspace_id AND o.principal_id=c.principal_id AND o.operation_id=c.operation_id
 AND a.workspace_id=c.workspace_id AND length(CAST(o.result_json AS BLOB))<=16384
 AND CASE WHEN json_valid(o.result_json) THEN
 json_type(o.result_json)='object' AND (SELECT count(*) FROM json_each(o.result_json))=2
 AND json_extract(o.result_json,'$.assertion_id')=c.assertion_id
 AND json_type(o.result_json,'$.revision')='integer'
 AND json_extract(o.result_json,'$.revision')=c.assertion_revision ELSE 0 END))))
BEGIN SELECT RAISE(ABORT,'invalid evidence withdrawal context'); END"""


def related(db):
    from .scope_mutation_tracking import without_owned_hooks
    return without_owned_hooks(db.execute("""SELECT name,sql FROM sqlite_master WHERE sql IS NOT NULL AND
        (name=? OR tbl_name=? OR instr(lower(sql),?)>0) ORDER BY name""",(TABLE,TABLE,TABLE)))


@lru_cache(maxsize=1)
def predecessor_schema():
    from .trilium_mapping_schema import _empty_predecessor
    with closing(_empty_predecessor()) as db:
        for number in (71,72,73,74):db.executescript(Path(__file__).with_name(f'migration_v{number}.sql').read_text())
        return related(db)


@lru_cache(maxsize=1)
def target_schema():
    result=dict(predecessor_schema());needle='REFERENCES evidence_producer_bindings(contribution_id)'
    if result[TABLE].count(needle)!=1:fail('SCHEMA_VERSION','Unexpected predecessor withdrawal key contract.')
    result[TABLE]=result[TABLE].replace(needle,'REFERENCES evidence_contributions(id)')
    result['evidence_withdrawals_valid_context']=NATIVE_GUARD
    return result


def inventory(db):
    hashed=hashlib.sha256();count=0
    for row in db.execute('SELECT * FROM '+TABLE+' ORDER BY contribution_id'):
        data=json.dumps(tuple(row),ensure_ascii=False,separators=(',',':')).encode()
        hashed.update(str(len(data)).encode()+b':'+data);count+=1
    return count,hashed.hexdigest()


def preflight(store):
    if related(store.db)!=predecessor_schema():fail('SCHEMA_VERSION','Withdrawal schema has unreviewed changes; nothing was rebuilt.')
    return inventory(store.db)


def verify(store,before=None):
    expected=target_schema()
    marker=store.db.execute("SELECT value FROM platform_meta WHERE key='schema_version'").fetchone()
    if marker and int(marker[0])>=86:
        expected=dict(expected)
        expected['active_assertion_evidence']='CREATE VIEW '+Path(__file__).with_name('migration_v86.sql').read_text().split('CREATE VIEW ',1)[1].split(';',1)[0].strip()
        expected['evidence_withdrawals_valid_context']=NATIVE_GUARD.replace(' AND NOT EXISTS(SELECT 1 FROM evidence_identity_derivations d WHERE d.contribution_id=c.id)',' AND NOT EXISTS(SELECT 1 FROM evidence_identity_derivations d WHERE d.contribution_id=c.id)\n AND NOT EXISTS(SELECT 1 FROM evidence_coalescence_derivations d WHERE d.contribution_id=c.id)')
    if related(store.db)!=expected:fail('SCHEMA_VERSION','Native original withdrawal schema is missing or incompatible.')
    if before is not None and inventory(store.db)!=before:fail('MIGRATION_INTEGRITY','Withdrawal rebuild changed existing evidence history.')
