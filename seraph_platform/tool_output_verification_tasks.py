"""Stored task state and current evidence bindings remain distinct audit facts."""
from copy import deepcopy
from .core import encode

NAMES=frozenset({'verification_get','verification_evidence_status'})


def schemas(obj,json_defs):
    key={'type':'string','minLength':1};count={'type':'integer','minimum':0};rev={'type':'integer','minimum':1}
    number={'type':'number'};sha={'type':'string','pattern':'^[0-9a-f]{64}$'}
    nullable=lambda value:{'anyOf':[{'type':'null'},value]}
    data={'$ref':'#/$defs/jsonValue'}
    job=obj({'id':key,'scope_id':key,'kind':{'type':'string','enum':['knowledge.verify','knowledge.adjudicate']},
        'dedupe_key':key,'input_digest':sha,'state':{'type':'string','enum':['queued','running','retry_wait','succeeded','failed','cancelled','superseded']},
        'attempts':count,'max_attempts':{'type':'integer','minimum':1,'maximum':100},'run_after':number,
        'lease_owner':nullable(key),'lease_until':nullable(number),'fencing_token':count,
        'completion_digest':nullable(sha),'retry_digest':nullable(sha),'error_code':nullable({'type':'string'}),
        'created_at':number,'updated_at':number,'payload':data,
        'input_versions':{'type':'array','maxItems':100,'items':obj({'type':key,'id':key,'revision':rev})},'result':data})
    direct=deepcopy(job);direct['$defs']=deepcopy(json_defs)
    binding=obj({'schema':{'type':'string','enum':['seraph.evidence-task-binding/1']},'bound_epoch':count,'current_epoch':nullable(count)})
    endpoint=obj({'schema':{'type':'string','enum':['seraph.endpoint-review-task-binding/1']},'bound_digest':sha,'current_digest':nullable(sha)})
    proof=obj({'schema':{'type':'string','enum':['seraph.resumed-verification-generation/1']},'job_id':key,'scope_id':key,
        'kind':{'type':'string','enum':['knowledge.verify','knowledge.adjudicate']},'input_digest':sha,
        'previous_fencing_token':rev,'fencing_token':rev,'attempts':{'type':'integer','minimum':0,'maximum':100},
        'previous_max_attempts':{'type':'integer','minimum':1,'maximum':99},'max_attempts':{'type':'integer','minimum':2,'maximum':100},
        'receipt_sha256':sha,'native_receipt_checked':{'type':'boolean','enum':[True]},'previous_generation_applied':{'type':'boolean','enum':[False]},'read_only':{'type':'boolean','enum':[True]}})
    status=obj({'schema':{'type':'string','enum':['seraph.verification-evidence-status/1']},'job':job,
        'evidence_binding':nullable(binding),'endpoint_review_binding':nullable(endpoint),'resumption_proofs':{'type':'array','minItems':1,'maxItems':100,'items':proof},'read_only':{'type':'boolean','enum':[True]}},optional=('resumption_proofs',))
    status['$defs']=deepcopy(json_defs)
    return {'verification_get':direct,'verification_evidence_status':status}


def consistent(name,value,arguments):
    job=value if name=='verification_get' else value['job']
    if job['attempts']>job['max_attempts'] or job['fencing_token']<job['attempts']:return False
    if job['state']=='running':
        if job['lease_owner'] is None or job['lease_until'] is None:return False
    elif job['lease_until'] is not None:return False
    pairs=[(r['type'],r['id']) for r in job['input_versions']]
    if len(pairs)!=len(set(pairs)):return False
    if arguments is not None and (job['scope_id']!=arguments['scope_id'] or job['id']!=arguments['job_id']):return False
    if name=='verification_get':return True
    proofs=value.get('resumption_proofs',[])
    if len({p['previous_fencing_token'] for p in proofs})!=len(proofs):return False
    for proof in proofs:
        if (proof['job_id']!=job['id'] or proof['scope_id']!=job['scope_id'] or proof['kind']!=job['kind'] or proof['input_digest']!=job['input_digest']
                or proof['previous_fencing_token']<proof['attempts'] or proof['fencing_token']!=proof['previous_fencing_token']+1 or proof['fencing_token']>job['fencing_token'] or proof['max_attempts']>job['max_attempts'] or proof['attempts']>job['attempts']
                or not proof['attempts']<=proof['previous_max_attempts']<proof['max_attempts']<=100 or not 1<=proof['max_attempts']-proof['previous_max_attempts']<=10):return False
    payload=job['payload']
    for field,key,bound in (('evidence_binding','evidence_epoch','bound_epoch'),('endpoint_review_binding','endpoint_review_digest','bound_digest')):
        present=isinstance(payload,dict) and key in payload;binding=value[field]
        if present!=(binding is not None):return False
        if present and encode(binding[bound])!=encode(payload[key]):return False
    return True
