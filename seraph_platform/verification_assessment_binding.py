"""Read-only linkage from a native report to the exact assessment operation.

Current stored review selection is separate from source validity and L3 truth.
"""
from .core import digest,encode,fail
from .models import strict_json
from .verification_report_binding import inspect as report_proof

def inspect(store,scope,job):
 if not store.db.in_transaction or store._transaction_token is None:fail('REVIEW_BINDING_CONTEXT','Inspect assessment in an authorized native snapshot.')
 if report_proof(store,scope,job) is None:return None
 result=job['result']
 if result['applied'] is not True:return None
 try:
  p=job['payload'];s=result['submission'];review=result['review'];actor=job['lease_owner']
  operation=f"verification:{job['id']}:{job['fencing_token']}"
  rows=store.db.execute('SELECT * FROM review_revisions WHERE scope_id=? AND assertion_id=? AND principal_id=? AND operation_id=? LIMIT 2',(scope,p['assertion_id'],actor,operation)).fetchall()
  if len(rows)!=1:raise ValueError()
  row=rows[0]
  if len(row['evidence_json'].encode())>32768 or len(row['reason'].encode())>8192:raise ValueError()
  workspace=store.db.execute('SELECT workspace_id FROM scopes WHERE id=?',(scope,)).fetchone()[0]
  receipt=store.db.execute('SELECT input_digest,result_json FROM operations WHERE workspace_id=? AND principal_id=? AND operation_id=?',(workspace,actor,operation)).fetchone()
  expected=dict(assertion_id=p['assertion_id'],assertion_revision=p['assertion_revision'],expected_review_revision=p['review_revision'],status='needs_review' if s['outcome']=='uncertain' else s['outcome'],confidence=s['confidence'],evidence=s['evidence'],reason=s['reason'])
  valid=(receipt is not None and len(receipt['result_json'].encode())<=16384
   and receipt['input_digest']==digest(dict(kind='knowledge.assess',scope_id=scope,payload=expected))
   and strict_json(receipt['result_json'])==review
   and row['assertion_revision']==p['assertion_revision'] and row['revision']==p['review_revision']+1
   and row['status']==expected['status'] and row['confidence']==s['confidence']
   and row['evidence_json']==encode(s['evidence']) and row['reason']==s['reason']
   and review['assertion_id']==p['assertion_id'] and review['assertion_revision']==p['assertion_revision']
   and type(review['review_revision']) is int and review['review_revision']>=row['revision'])
  if not valid:raise ValueError()
  assertion=store.db.execute('SELECT current_revision FROM assertions WHERE scope_id=? AND id=?',(scope,p['assertion_id'])).fetchone()
  if assertion is None:raise ValueError()
  current=store.db.execute('SELECT revision,status,confidence FROM review_revisions WHERE scope_id=? AND assertion_id=? AND assertion_revision=? ORDER BY revision DESC LIMIT 1',(scope,p['assertion_id'],assertion[0])).fetchone()
  if current is None:current={'revision':0,'status':'unassessed','confidence':None}
 except (KeyError,ValueError,TypeError,RecursionError):fail('MAPPING_INTEGRITY','Report assessment differs from the exact native review receipt.')
 return dict(job_id=job['id'],assertion_id=p['assertion_id'],assertion_revision=p['assertion_revision'],assessment_review_revision=row['revision'],returned_review_revision=review['review_revision'],assessment_status=row['status'],assessment_confidence=row['confidence'],current_assertion_revision=assertion[0],current_selected_review_revision=current['revision'],current_review_status=current['status'],current_review_confidence=current['confidence'],assessment_is_latest=assertion[0]==p['assertion_revision'] and current['revision']==row['revision'],assessment_operation_verified=True,current_source_validity_checked=False,acceptance_proven=False,factual_truth_proven=False)
