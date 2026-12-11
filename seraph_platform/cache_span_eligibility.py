"""Per-assertion original append proof; never memoized as a source-wide exception."""
import hashlib
from .core import digest,fail,PlatformError
from .models import strict_json
from .trust import EvidenceTrust
from .cache_append_spans import CacheAppendSpans

MAX_ROWS=100
MAX_BYTES=8*1024*1024


def candidate(store,session,scope,record,source_id,source_revision):
    if not store.db.in_transaction or store._transaction_token is None:
        fail('INTERPRETATION_CONTEXT','Inspect quote eligibility in the promotion snapshot.')
    store._authorize(session,scope,'read')
    trust=EvidenceTrust(store)
    head=store.db.execute('SELECT current_revision FROM sources WHERE id=? AND scope_id=?',(source_id,scope)).fetchone()
    att=trust._head('source',scope,source_id)
    if head is None or head[0]!=source_revision:return 'STALE_SOURCE',None
    if not att or att['source_revision']!=source_revision or att['status']!='verified':return 'SOURCE_UNVERIFIED',None
    if store.db.execute("""SELECT 1 FROM trilium_notes n JOIN migration_decision_heads h ON h.batch_id=n.batch_id
        AND (h.review_id='note:'||n.note_id OR h.review_id='invalid:note:'||n.note_id)
        JOIN migration_decision_events e ON e.id=h.event_id
        WHERE n.scope_id=? AND n.source_id=? AND e.action IN ('historical','retract') LIMIT 1""",(scope,source_id)).fetchone():
        return 'MIGRATION_SOURCE_WITHDRAWN',None
    lineage=trust.lineage(scope,source_id,source_revision)
    if lineage['invalid_ancestor']:return 'INVALID_SOURCE_ANCESTRY',None
    if not lineage['derived']:return 'CACHE_SPAN_PROOF_UNPROVEN',None
    args=(scope,record['assertion_id'],record['revision'],source_id,source_revision)
    active=store.db.execute('''SELECT 1 FROM active_assertion_evidence WHERE scope_id=? AND assertion_id=?
        AND assertion_revision=? AND source_id=? AND source_revision=?''',args).fetchone()
    if not active:return 'CACHE_SPAN_PROOF_UNPROVEN',None
    rows=store.db.execute('''SELECT c.*,b.job_id,b.ordinal,b.decision_revision,b.kind producer_kind,
        s.workspace_id scope_workspace,p.workspace_id actor_workspace,
        w.contribution_id withdrawn,d.contribution_id inherited,
        o.input_digest receipt_input,CASE WHEN length(CAST(o.result_json AS BLOB))<=16384 THEN o.result_json END receipt
        FROM evidence_contributions c JOIN evidence_producer_bindings b ON b.contribution_id=c.id AND b.scope_id=c.scope_id
        JOIN scopes s ON s.id=c.scope_id JOIN principals p ON p.id=c.principal_id
        LEFT JOIN operations o ON o.workspace_id=c.workspace_id AND o.principal_id=c.principal_id AND o.operation_id=c.operation_id
        LEFT JOIN evidence_contribution_withdrawals w ON w.contribution_id=c.id
        LEFT JOIN evidence_identity_derivations d ON d.contribution_id=c.id
        WHERE c.scope_id=? AND c.assertion_id=? AND c.assertion_revision=? AND c.source_id=? AND c.source_revision=?
        AND ((b.kind='extraction.auto' AND b.decision_revision=0) OR (b.kind='extraction.review_link' AND b.decision_revision>0))
        ORDER BY c.sequence LIMIT ?''',(*args,MAX_ROWS+1)).fetchall()
    if len(rows)>MAX_ROWS:return 'CACHE_SPAN_PROOF_LIMIT',None
    if not rows:return 'MODEL_DERIVED_SOURCE',None
    source=store.get_source(session,scope,source_id,source_revision);content=source['content']
    used=len(content.encode());invalid=False
    def document(raw):
        nonlocal used
        if not isinstance(raw,str):raise ValueError()
        used+=len(raw.encode())
        if used>MAX_BYTES:fail('CACHE_SPAN_PROOF_LIMIT','Quote proof exceeds its bounded content budget.')
        return strict_json(raw)
    for row in rows:
        if row['withdrawn'] is not None or row['inherited'] is not None:continue
        try:
            automatic=row['producer_kind']=='extraction.auto'
            operation=f"extract:{row['job_id']}:{row['ordinal']}" if automatic else f"extraction-review:{row['job_id']}:{row['ordinal']}:{row['decision_revision']}"
            if (row['origin_kind']!='assertion.create' or row['workspace_id']!=row['scope_workspace']
                or row['workspace_id']!=row['actor_workspace']
                or row['operation_id']!=operation
                or row['id']!='ec:'+digest(dict(workspace=row['workspace_id'],principal=row['principal_id'],operation=row['operation_id']))):raise ValueError()
            job=store.db.execute('''SELECT state,kind,input_digest,dedupe_key,max_attempts,
                CASE WHEN length(CAST(payload_json AS BLOB))<=1000000 THEN payload_json END payload_json,
                CASE WHEN length(CAST(input_versions_json AS BLOB))<=1000000 THEN input_versions_json END input_versions_json,
                CASE WHEN length(CAST(result_json AS BLOB))<=1000000 THEN result_json END result_json
                FROM jobs WHERE scope_id=? AND id=?''',(scope,row['job_id'])).fetchone()
            if job is None or job['kind']!='knowledge.extract' or job['state']!='succeeded' or job['max_attempts']!=3:raise ValueError()
            payload=document(job['payload_json']);versions=document(job['input_versions_json']);report=document(job['result_json'])
            expected_versions=[dict(type='source',id=source_id,revision=source_revision),
                dict(type='model_configuration',id=scope,revision=payload['model_revision'])]
            from .extraction_aliases import RECIPES,historical_shape
            if not historical_shape(payload,scope,versions):raise ValueError()
            if (payload['source_id']!=source_id or payload['source_revision']!=source_revision
                or payload['recipe'] not in RECIPES or versions[:2]!=expected_versions
                or job['input_digest']!=digest(dict(kind='knowledge.extract',payload=payload,input_versions=versions,max_attempts=3,run_after=None))
                or job['dedupe_key']!='extract:'+digest([payload,versions]) or report['recipe']!=payload['recipe']
                or report['promoted']!=0 or report['created_entities']!=0):raise ValueError()
            target=dict(assertion_id=record['assertion_id'],revision=record['revision'])
            if automatic:
                claim=store.db.execute('SELECT * FROM extraction_claims WHERE scope_id=? AND job_id=? AND ordinal=?',
                    (scope,row['job_id'],row['ordinal'])).fetchone()
                matches=[item for item in report['ingested'] if item['ordinal']==row['ordinal']]
                if matches!=[dict(ordinal=row['ordinal'],**target)]:raise ValueError()
            else:
                from .reviewed_span_eligibility import claim as reviewed_claim
                claim=reviewed_claim(store,session,scope,row,report,document)
            if claim is None or any(claim[key]!=row[key] for key in ('assertion_id','assertion_revision','source_id','source_revision')):raise ValueError()
            receipt=document(row['receipt'])
            if receipt!=target or type(receipt['revision']) is not int:raise ValueError()
            if row['receipt_input']!=digest(dict(kind='assertion.create',scope_id=scope,
                payload=dict(body=record['body'],source_id=source_id,source_revision=source_revision))):raise ValueError()
            start,end=claim['span_start'],claim['span_end'];quote=content[start:end]
            source_hash=hashlib.sha256(content.encode()).hexdigest()
            if (not 0<=start<end<=len(content) or digest(quote)!=claim['quote_digest']
                or source_hash!=source['content_hash'] or source_hash!=payload['source_digest']
                or automatic and quote.strip()!=record['body']['text']):raise ValueError()
            origin=CacheAppendSpans(store).classify(session,scope,source_id=source_id,source_revision=source_revision,start=start,end=end)
            if origin['span_origin']!='agent_append' or origin['span_model_derived'] is not False or not origin['source_lineage_valid']:continue
            proof=dict(contribution_id=row['id'],job_id=row['job_id'],ordinal=row['ordinal'],
                source_id=source_id,source_revision=source_revision,start=start,end=end,quote_sha256=origin['quote_sha256'],
                origin_source_id=origin['origin_source_id'],origin_source_revision=origin['origin_source_revision'],
                producer_kind=row['producer_kind'],decision_revision=row['decision_revision'])
            proof['proof_digest']=digest(dict(proof=proof,claim=dict(claim),receipt_input=row['receipt_input'],
                job_input=job['input_digest'],job_result=hashlib.sha256(job['result_json'].encode()).hexdigest(),attestation_revision=att['revision']))
            return None,dict(source_id=source_id,source_revision=source_revision,attestation_revision=att['revision'],
                family=att['origin_family'],origin_ref=att['origin_ref'],content_hash=source_hash,
                roots=sorted(lineage['roots']),ancestor_families=sorted(lineage['families']),span_proof=proof)
        except PlatformError as error:
            if error.code=='CACHE_SPAN_PROOF_LIMIT':return error.code,None
            invalid=True
        except (ValueError,TypeError,KeyError,IndexError,RecursionError):invalid=True
    return ('CACHE_SPAN_PROOF_UNPROVEN' if invalid else 'MODEL_DERIVED_SOURCE'),None
