"""Verify retained native withdrawal authority for reopening one linked decision.

This never withdraws evidence, revives support, transfers confidence or grants
caller permission. Only an explicit existing review command may reopen later.
"""
import json
from .core import digest,PlatformError
from .evidence_producers import EvidenceProducers


def linked_withdrawal_proof(store,scope,job,ordinal,decision):
 binding=EvidenceProducers(store).link(scope,job,ordinal,decision['revision'])
 context=dict(schema='seraph.linked-proposal-withdrawal/1',scope_id=scope,job_id=job,ordinal=ordinal,
  decision_revision=decision['revision'],assertion_id=decision['target_assertion_id'],assertion_revision=decision['target_revision'],
  source_id=decision['source_id'],source_revision=decision['source_revision'],read_only=True,permission_granted=False)
 if binding is None:return {**context,'status':'unproven','reason_code':'PRODUCER_UNPROVEN'}
 if any(binding[k]!=context[k] for k in ('job_id','ordinal','decision_revision','assertion_id','assertion_revision','source_id','source_revision')):
  return {**context,'status':'unproven','reason_code':'PRODUCER_DECISION_CHANGED'}
 context['contribution_id']=binding['contribution_id']
 row=store.db.execute('''SELECT w.*,o.input_digest,o.result_json FROM evidence_contribution_withdrawals w
  JOIN operations o ON o.workspace_id=w.workspace_id AND o.principal_id=w.principal_id AND o.operation_id=w.operation_id
  WHERE w.scope_id=? AND w.contribution_id=?''',(scope,binding['contribution_id'])).fetchone()
 if row is None:return {**context,'status':'unproven','reason_code':'CONTRIBUTION_NOT_WITHDRAWN'}
 try:
  raw=row['result_json']
  if not isinstance(raw,str) or len(raw.encode())>1_000_000:raise ValueError()
  result=json.loads(raw)
  request=dict(contribution_id=binding['contribution_id'],preview_digest=row['preview_digest'],reason=row['reason'],confirm_withdraw=True)
  common=(result['contribution_id']==binding['contribution_id'] and result['assertion_id']==binding['assertion_id']
   and result['withdrawn'] is True and result['physical_edges_deleted']==0 and result['model_called'] is False)
  single=row['input_digest']==digest(dict(kind='evidence.withdraw',scope_id=scope,payload=request))
  propagated=row['input_digest']==digest(dict(kind='evidence.propagation_withdraw',scope_id=scope,payload=request))
  if single:
   valid=(common and result['assertion_revision']==binding['assertion_revision'] and result['knowledge_paused'] is True
    and result['feedback']['review']['assertion_id']==binding['assertion_id']
    and result['feedback']['review']['assertion_revision']==binding['assertion_revision']
    and result['feedback']['review']['status']=='needs_review' and result['feedback']['review']['confidence'] is None)
  elif propagated:
   holds=result['holds']
   valid=(common and result['schema']=='seraph.evidence-propagation-receipt/1' and result['scope_id']==scope
    and isinstance(holds,list) and 1<=len(holds)<=1000 and len({h['assertion_revision'] for h in holds})==len(holds)
    and any(h['assertion_revision']==binding['assertion_revision'] for h in holds)
    and all(type(h['assertion_revision']) is int and h['assertion_revision']>0 and type(h['review_revision']) is int and h['review_revision']>0
     and h['status']=='needs_review' and h['confidence'] is None and isinstance(h['feedback_id'],str) and h['feedback_id'] for h in holds))
  else:valid=False
 except (KeyError,TypeError,ValueError,PlatformError):valid=False
 if not valid:return {**context,'status':'unproven','reason_code':'WITHDRAWAL_RECEIPT_UNPROVEN'}
 return {**context,'status':'verified','withdrawal_kind':'single_version' if single else 'inherited_versions',
  'withdrawal_fingerprint':digest(dict(contribution_id=binding['contribution_id'],input_digest=row['input_digest'],result_digest=digest(result)))}
