"""Administrative attribution check for native original, non-producer roots.

This proves a recorded native command and exact target, not source truth,
independence, ownership or permission to skip the propagation confirmation.
"""
import json,re
from .core import fail,digest
from .entity_split_support import _unique_pairs


def native_original(store,scope,contribution):
    if not store.db.in_transaction or store._transaction_token is None:
        fail('EVIDENCE_INHERITANCE_CONTEXT','Check root authority in a managed authorized snapshot.')
    row=store.db.execute('''SELECT c.*,s.workspace_id scope_workspace,p.workspace_id actor_workspace,
        o.input_digest,o.result_json FROM evidence_contributions c
        JOIN scopes s ON s.id=c.scope_id LEFT JOIN principals p ON p.id=c.principal_id
        LEFT JOIN operations o ON o.workspace_id=c.workspace_id AND o.principal_id=c.principal_id AND o.operation_id=c.operation_id
        WHERE c.scope_id=? AND c.id=?''',(scope,contribution)).fetchone()
    reason=None
    if row is None:reason='ORIGINAL_CONTRIBUTION_UNAVAILABLE'
    elif row['origin_kind'] not in ('assertion.create','assertion.revise'):reason='ORIGINAL_ATTRIBUTION_UNKNOWN'
    elif (row['workspace_id']!=row['scope_workspace'] or row['actor_workspace']!=row['workspace_id']
            or not row['principal_id'] or not row['operation_id'] or row['edge_added'] not in (0,1)):
        reason='ORIGINAL_COMMAND_CONTEXT_INVALID'
    elif row['id']!='ec:'+digest(dict(workspace=row['workspace_id'],principal=row['principal_id'],operation=row['operation_id'])):
        reason='ORIGINAL_COMMAND_ID_INVALID'
    elif (store.db.execute('SELECT 1 FROM evidence_identity_derivations WHERE contribution_id=?',(contribution,)).fetchone()
          or store.db.execute('SELECT 1 FROM evidence_coalescence_derivations WHERE contribution_id=?',(contribution,)).fetchone()):
        reason='DERIVED_CONTRIBUTION_IS_NOT_ORIGINAL'
    elif store.db.execute('SELECT 1 FROM evidence_producer_bindings WHERE contribution_id=?',(contribution,)).fetchone():
        reason='USE_EXISTING_PRODUCER_AUTHORITY'
    else:
        raw=row['result_json']
        if not isinstance(raw,str) or len(raw.encode())>16384:reason='ORIGINAL_COMMAND_RECEIPT_INVALID'
        else:
            try:
                result=json.loads(raw,object_pairs_hook=_unique_pairs)
                valid=(isinstance(result,dict) and set(result)=={'assertion_id','revision'}
                    and result['assertion_id']==row['assertion_id'] and type(result['revision']) is int
                    and result['revision']==row['assertion_revision'] and isinstance(row['input_digest'],str)
                    and re.fullmatch('[0-9a-f]{64}',row['input_digest']))
            except (ValueError,TypeError,RecursionError):valid=False
            if not valid:reason='ORIGINAL_COMMAND_RECEIPT_INVALID'
    value=dict(schema='seraph.native-original-authority/1',supported=reason is None,
        reason_codes=[] if reason is None else [reason],truth_verified=False,exclusive_ownership_proven=False)
    if reason is None:
        value['binding_fingerprint']=digest(dict(contribution=dict(row),receipt=result))
    return value
