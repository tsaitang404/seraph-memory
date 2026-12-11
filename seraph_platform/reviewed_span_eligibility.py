"""Validate a current native reviewed-link decision before using its frozen quote."""
import hashlib
from .core import digest
from .reviewed_evidence_spans import ReviewedEvidenceSpans


def claim(store,session,scope,row,report,document):
    from .extraction import Extraction
    current=Extraction(store)._decision(scope,row['job_id'],row['ordinal'])
    if (current is None or current['action']!='link_existing' or current['revision']!=row['decision_revision']
        or current['principal_id']!=row['principal_id']
        or any(current[key]!=row[other] for key,other in (('target_assertion_id','assertion_id'),
            ('target_revision','assertion_revision'),('source_id','source_id'),('source_revision','source_revision')))):
        raise ValueError('Current reviewed-link decision differs.')
    span=ReviewedEvidenceSpans(store).get(session,scope,contribution_id=row['id'])
    if span is None:raise ValueError('No native frozen reviewed quote.')
    if any(span[key]!=row[other] for key,other in (('contribution_id','id'),('job_id','job_id'),('ordinal','ordinal'),
        ('decision_revision','decision_revision'),('assertion_id','assertion_id'),('assertion_revision','assertion_revision'),
        ('source_id','source_id'),('source_revision','source_revision'))):raise ValueError('Reviewed quote binding differs.')
    if span['decision_digest']!=digest(dict(current)):raise ValueError('Frozen decision digest differs.')
    outer=store.db.execute('''SELECT input_digest,CASE WHEN length(CAST(result_json AS BLOB))<=16384 THEN result_json END result_json
        FROM operations WHERE workspace_id=? AND principal_id=? AND operation_id=?''',
        (row['workspace_id'],row['principal_id'],current['operation_id'])).fetchone()
    if outer is None:raise ValueError('Missing native review operation receipt.')
    request=dict(job_id=row['job_id'],ordinal=row['ordinal'],action='link_existing',preview_digest=current['preview_digest'],
        reason=current['reason'],assertion_id=row['assertion_id'])
    target=dict(assertion_id=row['assertion_id'],revision=row['assertion_revision'])
    expected=dict(job_id=row['job_id'],ordinal=row['ordinal'],action='link_existing',resolution_applied=True,
        linked_assertion=target,created_entities=0,created_assertions=0,assessment_applied=False,promoted=False)
    receipt=document(outer['result_json']);decision_result=document(current['result_json'])
    if (outer['input_digest']!=digest(dict(kind='extraction.review_resolve',scope_id=scope,payload=request))
        or receipt!=expected or decision_result!=expected):raise ValueError('Native review receipt differs.')
    proposals=[item for item in report['review'] if item['ordinal']==row['ordinal']]
    if len(proposals)!=1 or any(item['ordinal']==row['ordinal'] for item in report['ingested']):raise ValueError('Original held proposal differs.')
    proposal=proposals[0];evidence=proposal['proposal']['evidence']
    if (digest(proposal)!=span['proposal_digest'] or evidence['start']!=span['start'] or evidence['end']!=span['end']
        or hashlib.sha256(evidence['quote'].encode()).hexdigest()!=span['quote_sha256']):raise ValueError('Frozen reviewed quote differs.')
    return dict(assertion_id=row['assertion_id'],assertion_revision=row['assertion_revision'],source_id=row['source_id'],source_revision=row['source_revision'],
        span_start=span['start'],span_end=span['end'],quote_digest=digest(evidence['quote']),
        reviewed_span_digest=digest(span),review_receipt_input=outer['input_digest'],decision_revision=current['revision'])
