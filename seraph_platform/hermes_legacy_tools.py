"""Opt-in old tool names over one host-pinned imported instance."""
import copy
import hashlib
import json
from .client import ClientError
from .privacy import credential_like


class LegacyHermesTools:
    def __init__(self,client,instance_id,*,retrieval_mode='native-structural'):
        if not isinstance(instance_id,str) or not instance_id.strip() or len(instance_id)>200:
            raise ClientError('CLIENT_CONFIGURATION')
        if retrieval_mode not in ('native-structural','legacy-no-vector'):raise ClientError('CLIENT_CONFIGURATION')
        self.retrieval_mode=retrieval_mode
        self.client,self.instance_id=client,instance_id
        self.current_session=None;self.seen={};self.seen_entities={};self.requests={};self.request_bytes=0

    def session(self,session_id):
        if session_id!=self.current_session:
            self.seen.clear();self.seen_entities.clear();self.requests.clear();self.request_bytes=0;self.current_session=session_id

    def operation(self,args,kwargs):
        operation=args.get('operation_id')
        if 'operation_id' not in args:
            call_id=kwargs.get('tool_call_id')
            if isinstance(call_id,str) and 1<=len(call_id)<=2000 and self.current_session:
                operation='hermes-legacy-call:'+hashlib.sha256(json.dumps([
                    self.client.binding_id,self.instance_id,self.current_session,call_id]).encode()).hexdigest()
        if not isinstance(operation,str) or not operation or operation!=operation.strip() or len(operation)>200:
            raise ClientError('LEGACY_OPERATION_ID_REQUIRED')
        return operation

    def remember(self,operation,identity,payload):
        if operation in self.requests:
            original,saved=self.requests[operation]
            if original!=identity:raise ClientError('LEGACY_OPERATION_REUSED')
            return saved
        size=len(json.dumps(payload,ensure_ascii=False).encode())
        if len(self.requests)>=1000 or self.request_bytes+size>4194304:raise ClientError('LEGACY_REQUEST_CACHE_FULL')
        self.requests[operation]=(identity,payload);self.request_bytes+=size
        return payload

    def validate(self):
        # Verify the fixed import exists, but do not treat a health read as
        # content actually shown to the Agent for later feedback.
        self.client.call('legacy_fact_read',{'instance_id':self.instance_id,'action':'list','limit':1})
        if self.retrieval_mode=='legacy-no-vector':
            available=self.client.call('legacy_fact_read',{'instance_id':self.instance_id,'action':'contradict','limit':1})
            if available.get('archived_hrr_values')!=0 or available.get('analysis_performed') is not False:
                raise ClientError('LEGACY_HRR_UNSUPPORTED')

    def schemas(self):
        mode=(' Probe/related/reason use the legacy lexical search fallback; no entity resolution or semantic reasoning is performed.'
              if self.retrieval_mode=='legacy-no-vector' else ' Related follows eligible explicit relations one canonical hop; exact entity names must resolve to one canonical identity. Original and canonical names can recall the same imported links without rewriting historical IDs.')
        return [{'name':'fact_store','description':'Legacy compatibility for one configured imported instance. Supported: add/update/remove/search/list/probe/related/reason/get_entity/update_entity_type/contradict. Update supports content/tags/category on a previously read fact; no trust_delta, implicit merge or shared body modification. Read again after writes. Remove requires a fact read in this session, withdraws its source and preserves historical IDs/content; it does not delete shared independently supported knowledge. Add reports review_required when native retrieval is held; it never clears review. Eligibility is only the write-time snapshot; perform a fresh read before using content. Add requires stable operation_id or host tool_call_id, creates L2 only, no invented trust or entity creation. get_entity reads one integer entity ID and preserves its original native identity; redirected results add canonical_entity_id/revision, requires_identity_review and legacy_edit_blocked. When blocked, review the canonical identity instead of attempting an alias edit. update_entity_type requires that entity to have been read in this session, binds the exact revision, and preserves identity/history. contradict currently reports missing archived HRR vectors with analysis_performed=false and empty results; it does not establish consistency or run semantic analysis, and rejects snapshots containing vectors until the HRR implementation is validated. No entity deletion, merge, reviewed flag or orphan cleanup. min_trust filters historical imports only; new native facts have null trust. Search preserves legacy no-vector OR/stopword and tag recall with BM25/Jaccard ranking over eligible current facts; scores are not confidence. Redirected fact endpoints and imported entity links add identity review metadata while preserving content and native revisions; identity hints do not grant retrieval approval or transfer confidence. Read a fact before feedback.'+mode,
            'parameters':{'type':'object','properties':{'action':{'type':'string','enum':['add','update','remove','search','list','probe','related','reason','get_entity','update_entity_type','contradict']},
                'entity_id':{'type':'integer','minimum':0,'maximum':9223372036854775807},'entity_type':{'type':'string','minLength':1,'maxLength':100},
                'fact_id':{'type':'integer','minimum':0},'content':{'type':'string'},'title':{'type':'string'},'tags':{'type':'string'},'operation_id':{'type':'string'},
                'query':{'type':'string'},'entity':{'type':'string'},'entities':{'type':'array','items':{'type':'string'}},
                'category':{'type':'string','enum':['user_pref','project','tool','general']},
                'min_trust':{'type':'number','minimum':0,'maximum':1},'limit':{'type':'integer','minimum':1,'maximum':100}},
                'required':['action'],'additionalProperties':False}},
            {'name':'fact_feedback','description':'Helpful/unhelpful feedback on a legacy fact read in this session. Bound to the exact read revisions; changed content fails. Helpful never increases confidence. Supply stable operation_id if the host does not provide tool_call_id; reuse it on retry.',
             'parameters':{'type':'object','properties':{'action':{'type':'string','enum':['helpful','unhelpful']},
                'fact_id':{'type':'integer','minimum':0},'operation_id':{'type':'string'}},
                'required':['action','fact_id'],'additionalProperties':False}}]

    def handle(self,name,args,**kwargs):
        try:
            if not isinstance(args,dict):raise ClientError('CLIENT_ARGUMENTS')
            if name not in ('fact_store','fact_feedback'):raise ClientError('CLIENT_UNKNOWN_TOOL')
            if name=='fact_store':
                if args.get('action')=='contradict':
                    if set(args)-{'action','category','limit'}:raise ClientError('CLIENT_ARGUMENTS')
                    return json.dumps(self.client.call('legacy_fact_read',{'instance_id':self.instance_id,**args}))
                if args.get('action')=='get_entity':
                    if set(args)-{'action','entity_id'} or type(args.get('entity_id')) is not int:
                        raise ClientError('CLIENT_ARGUMENTS')
                    result=self.client.call('legacy_entity_get',{'instance_id':self.instance_id,'entity_id':args['entity_id']})
                    self.seen_entities[args['entity_id']]=result['entity_revision']
                    if len(self.seen_entities)>1000:self.seen_entities.pop(next(iter(self.seen_entities)))
                    return json.dumps(result,ensure_ascii=False)
                if args.get('action')=='update_entity_type':
                    if (set(args)-{'action','entity_id','entity_type','operation_id'} or type(args.get('entity_id')) is not int
                            or not isinstance(args.get('entity_type'),str) or not args['entity_type'].strip()
                            or len(args['entity_type'])>100):
                        raise ClientError('CLIENT_ARGUMENTS')
                    if credential_like(args['entity_type']):raise ClientError('CREDENTIAL_CONTENT')
                    operation=self.operation(args,kwargs)
                    identity=('update_entity_type',args['entity_id'],args['entity_type'])
                    if operation in self.requests:
                        original,payload=self.requests[operation]
                        if original!=identity:raise ClientError('LEGACY_OPERATION_REUSED')
                    else:
                        if args['entity_id'] not in self.seen_entities:raise ClientError('LEGACY_ENTITY_READ_REQUIRED')
                        payload=self.remember(operation,identity,{'instance_id':self.instance_id,'entity_id':args['entity_id'],
                            'entity_type':args['entity_type'],'expected_revision':self.seen_entities[args['entity_id']],
                            'operation_id':operation,'reason':'Agent requested type correction of the exact previously read legacy entity.'})
                    return json.dumps(self.client.call('legacy_entity_retype',copy.deepcopy(payload)))
                if args.get('action')=='add':
                    if set(args)-{'action','content','title','tags','category','operation_id'} or not isinstance(args.get('content'),str):
                        raise ClientError('CLIENT_ARGUMENTS')
                    values={key:value for key,value in args.items() if key not in ('action','operation_id')}
                    if len(json.dumps(values,ensure_ascii=False).encode())>240000:raise ClientError('CLIENT_ARGUMENTS')
                    if credential_like(json.dumps(values,ensure_ascii=False)):raise ClientError('CREDENTIAL_CONTENT')
                    operation=self.operation(args,kwargs)
                    identity=('add',hashlib.sha256(json.dumps(values,sort_keys=True).encode()).hexdigest())
                    payload=self.remember(operation,identity,{'instance_id':self.instance_id,'operation_id':operation,**values})
                    result=self.client.call('legacy_fact_add',copy.deepcopy(payload))
                    return json.dumps({**result,'status':'added' if result['retrieval_eligible_at_write'] else 'review_required',
                        'already_existed':result['status']=='existing'})
                if args.get('action')=='update':
                    if set(args)-{'action','fact_id','content','tags','category','operation_id'} or type(args.get('fact_id')) is not int:
                        raise ClientError('CLIENT_ARGUMENTS')
                    values={key:value for key,value in args.items() if key in ('content','tags','category')}
                    if not values or len(json.dumps(values,ensure_ascii=False).encode())>240000:raise ClientError('CLIENT_ARGUMENTS')
                    if credential_like(json.dumps(values,ensure_ascii=False)):raise ClientError('CREDENTIAL_CONTENT')
                    operation=self.operation(args,kwargs)
                    identity=('update',args['fact_id'],hashlib.sha256(json.dumps(values,sort_keys=True).encode()).hexdigest())
                    if operation in self.requests:
                        original,payload=self.requests[operation]
                        if original!=identity:raise ClientError('LEGACY_OPERATION_REUSED')
                    else:
                        if args['fact_id'] not in self.seen:raise ClientError('LEGACY_READ_REQUIRED')
                        payload=self.remember(operation,identity,{'instance_id':self.instance_id,'fact_id':args['fact_id'],
                            **copy.deepcopy(self.seen[args['fact_id']]),'operation_id':operation,**values})
                    return json.dumps(self.client.call('legacy_fact_update',copy.deepcopy(payload)))
                if args.get('action')=='remove':
                    if set(args)-{'action','fact_id','operation_id'} or type(args.get('fact_id')) is not int:
                        raise ClientError('CLIENT_ARGUMENTS')
                    operation=self.operation(args,kwargs);identity=('remove',args['fact_id'])
                    if operation in self.requests:
                        original,payload=self.requests[operation]
                        if original!=identity:raise ClientError('LEGACY_OPERATION_REUSED')
                    else:
                        if args['fact_id'] not in self.seen:raise ClientError('LEGACY_READ_REQUIRED')
                        payload=self.remember(operation,identity,{'instance_id':self.instance_id,'fact_id':args['fact_id'],
                            **copy.deepcopy(self.seen[args['fact_id']]),'operation_id':operation,
                            'reason':'Agent requested withdrawal of the exact previously read legacy fact.'})
                    return json.dumps(self.client.call('legacy_fact_remove',copy.deepcopy(payload)))
                allowed={'action','query','entity','entities','category','min_trust','limit','operation_id'}
                if set(args)-allowed or args.get('action') not in ('search','list','probe','related','reason'):
                    raise ClientError('LEGACY_ACTION_NOT_SUPPORTED')
                payload={'instance_id':self.instance_id,'min_trust':.3,**{key:value for key,value in args.items() if key!='operation_id'}}
                original=args['action']
                fallback=self.retrieval_mode=='legacy-no-vector' and original in ('probe','related','reason')
                if fallback:
                    if args.get('query') is not None:raise ClientError('CLIENT_ARGUMENTS')
                    if original=='reason':
                        names=args.get('entities')
                        if (args.get('entity') is not None or not isinstance(names,list) or not 1<=len(names)<=20
                                or any(not isinstance(n,str) or not n.strip() or len(n)>500 for n in names)):
                            raise ClientError('CLIENT_ARGUMENTS')
                        query=' '.join(names)
                    else:
                        query=args.get('entity')
                        if args.get('entities') is not None or not isinstance(query,str) or not query.strip():raise ClientError('CLIENT_ARGUMENTS')
                    if len(query)>500:raise ClientError('CLIENT_ARGUMENTS')
                    payload.pop('entity',None);payload.pop('entities',None)
                    payload.update(action='search',query=query)
                result=self.client.call('legacy_fact_read',payload)
                if fallback:result={**result,'method':'legacy_no_vector_search_fallback','requested_action':original,
                    'semantic_analysis_performed':False,'entity_resolution_performed':False}

                for item in result.get('facts',result.get('results',[])):
                    self.seen[item['fact_id']]={'expected_revisions':copy.deepcopy(item['native_revisions']),'expected_fact_revision':item['fact_revision']}
                    if len(self.seen)>1000:self.seen.pop(next(iter(self.seen)))
                return json.dumps(result,ensure_ascii=False)
            if set(args)-{'action','fact_id','operation_id'} or args.get('action') not in ('helpful','unhelpful') or type(args.get('fact_id')) is not int:
                raise ClientError('CLIENT_ARGUMENTS')
            operation=self.operation(args,kwargs)
            identity=('feedback',args['fact_id'],args['action'])
            if operation in self.requests:
                original,payload=self.requests[operation]
                if original!=identity:raise ClientError('LEGACY_OPERATION_REUSED')
            else:
                if args['fact_id'] not in self.seen:raise ClientError('LEGACY_READ_REQUIRED')
                payload={'instance_id':self.instance_id,'fact_id':args['fact_id'],'action':args['action'],
                    **copy.deepcopy(self.seen[args['fact_id']]),'operation_id':operation}
                payload=self.remember(operation,identity,payload)
            return json.dumps(self.client.call('legacy_fact_feedback',copy.deepcopy(payload)),ensure_ascii=False)
        except ClientError as exc:return json.dumps({'error':exc.code})
