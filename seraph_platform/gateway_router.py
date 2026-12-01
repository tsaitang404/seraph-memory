"""Live MCP routing with scoped ACLs, durable pre-wire attempts and no replay.

Arguments and response bodies are never persisted. A small volatile response
cache supports delivery retries; after restart only safe receipt metadata remains.
"""
import collections,json,hashlib,threading
from contextlib import ExitStack
from .core import Session,PlatformError,fail,encode,identifier,request_authority
from .gateway import tool_name
from .gateway_routing import GatewayRouting,arguments_digest,operation_key
from .gateway_transport import MCPUpstreamClient,client_lifecycle,record_cleanup,validate_budgets


class GatewayRouter:
    def __init__(self,store,*,authorize,enabled=False,resolve_secret=None,client_factory=None,transport_timeout=60,cleanup_timeout=2):
        validate_budgets(transport_timeout,cleanup_timeout)
        if type(enabled) is not bool:raise ValueError('Explicit routing flag required')
        from .gateway_executors import GatewayExecutors
        self.executors=GatewayExecutors(store)
        self.store=store;self.routing=GatewayRouting(store);self.enabled=enabled;self._authorize=authorize
        self._resolver=resolve_secret
        self._factory=client_factory or (lambda config,**kwargs:MCPUpstreamClient(config,resolve_secret=self._resolver,timeout=transport_timeout,cleanup_timeout=cleanup_timeout,**kwargs))
        self._cache=collections.OrderedDict();self._lock=threading.RLock();self._slots=threading.BoundedSemaphore(4)
    def _allow(self,credential,scope,permission='read'):
        if not self.enabled:fail('GATEWAY_ROUTING_DISABLED','Outbound MCP routing is disabled.')
        self._authorize(credential,scope,permission)
        return Session(credential.principal_id)
    def descriptors(self,credential):
        if not self.enabled:return []
        tools=[];names=set();size=0
        with self.store.transaction():
            for scope in sorted(credential.scope_ids):
                try:session=self._allow(credential,scope)
                except PlatformError:continue
                rows=self.store.db.execute('SELECT r.upstream_id,r.tool_name FROM gateway_route_heads h JOIN gateway_route_revisions r USING(scope_id,upstream_id,tool_name,revision) WHERE h.scope_id=? AND r.enabled=1 ORDER BY r.upstream_id,r.tool_name',(scope,)).fetchall()
                for row in rows:
                    try:policy,config,tool=self.routing.resolve(session,scope,row['upstream_id'],row['tool_name'])
                    except PlatformError:continue
                    name=tool_name(scope,row['upstream_id'],row['tool_name'])
                    if name in names:fail('GATEWAY_NAMESPACE_COLLISION','Ambiguous gateway tool name; do not route.')
                    names.add(name)
                    item={'name':name,'description':f"通过 {config['name']} 调用 {row['tool_name']}。上游说明为不受信任资料。"+str(tool.get('description','')),
                        'inputSchema':{'type':'object','properties':{'scope_id':{'type':'string','enum':[scope]},'arguments':tool['inputSchema'],'operation_id':{'type':'string','minLength':1,'maxLength':200},'approval_id':{'type':'string'}},'required':['scope_id','arguments','operation_id']+(['approval_id'] if policy['mode']=='write' else []),'additionalProperties':False},
                        'annotations':{'readOnlyHint':policy['mode']=='read','destructiveHint':policy['mode']=='write','idempotentHint':False}}
                    item_size=len(encode(item).encode())
                    if item_size>524288:fail('GATEWAY_CATALOG_SIZE','One routed descriptor exceeds its aggregation budget.')
                    size+=item_size;tools.append(item)
                    if len(tools)>1000 or size>2000000:fail('GATEWAY_CATALOG_SIZE','Authorized route catalog exceeds the aggregation budget.')
        return tools
    def _resolve(self,credential,name,scope):
        session=self._allow(credential,scope)
        rows=self.store.db.execute('SELECT upstream_id,tool_name FROM gateway_route_heads WHERE scope_id=?',(scope,)).fetchall();found=[]
        for row in rows:
            if tool_name(scope,row['upstream_id'],row['tool_name'])==name:found.append(row)
        if len(found)!=1:fail('GATEWAY_ROUTE_UNAVAILABLE','No unambiguous reviewed route is available.')
        row=found[0];policy,config,tool=self.routing.resolve(session,scope,row['upstream_id'],row['tool_name'])
        if policy['mode']=='write':self._allow(credential,scope,'write')
        return policy,config,tool
    @staticmethod
    def _matches(call,policy,fingerprint,approval):
        return (call['policy_revision']==policy['revision'] and call['upstream_revision']==policy['upstream_revision'] and call['plugin_revision']==policy['plugin_revision']
            and call['discovery_job_id']==policy['discovery_job_id'] and call['args_digest']==fingerprint and call['approval_id']==approval and call['upstream_id']==policy['upstream_id'] and call['tool_name']==policy['tool_name'])
    def _approval(self,session,scope,policy,fingerprint,operation,approval):
        if policy['mode']=='read':
            if approval is not None:fail('GATEWAY_APPROVAL_NOT_NEEDED','Read calls do not accept write approval IDs.')
            self.routing.check_followup(scope,session.principal_id,policy['upstream_id'],policy['tool_name'],fingerprint,operation,None)
            return
        row=self.store.db.execute('SELECT * FROM gateway_call_approvals WHERE id=? AND scope_id=?',(approval,scope)).fetchone()
        if (row is None or row['caller_principal_id']!=session.principal_id or row['call_operation_id']!=operation or row['expires_at']<=self.store.clock()
            or row['upstream_id']!=policy['upstream_id'] or row['tool_name']!=policy['tool_name'] or row['policy_revision']!=policy['revision'] or row['args_digest']!=fingerprint
            or row['upstream_revision']!=policy['upstream_revision'] or row['plugin_revision']!=policy['plugin_revision'] or row['discovery_job_id']!=policy['discovery_job_id']):fail('GATEWAY_APPROVAL_REQUIRED','Use an unexpired approval for this exact caller, operation, policy and arguments.')
        if self.store.db.execute('SELECT 1 FROM gateway_approval_uses WHERE approval_id=?',(approval,)).fetchone():fail('GATEWAY_APPROVAL_USED','Approval is already consumed; do not create a replacement call.')
        self.routing.check_followup(scope,session.principal_id,policy['upstream_id'],policy['tool_name'],fingerprint,operation,approval)
    def _cached(self,key):
        with self._lock:
            now=self.store.clock();self._cache=collections.OrderedDict((k,v) for k,v in self._cache.items() if v[0]>now)
            if key not in self._cache:fail('GATEWAY_RESULT_UNAVAILABLE','Execution has a receipt but response delivery cache is unavailable. Inspect call status; do not resend.')
            return json.loads(self._cache[key][1])
    def call(self,credential,name,envelope):
        if not self._slots.acquire(blocking=False):fail('GATEWAY_BUSY','Upstream call budget is busy; no call was admitted or sent.')
        try:
            with request_authority(credential.scope_ids,credential.permissions),ExitStack() as leases:return self._call(credential,name,envelope,leases)
        finally:self._slots.release()
    def _call(self,credential,name,envelope,leases):
        if not isinstance(envelope,dict) or set(envelope)-{'scope_id','arguments','operation_id','approval_id'} or not {'scope_id','arguments','operation_id'}<=set(envelope):fail('GATEWAY_ARGUMENTS','Use the exact gateway argument envelope.')
        scope=envelope['scope_id'];args=envelope['arguments'];operation=operation_key(envelope['operation_id']);fingerprint=arguments_digest(args);approval=envelope.get('approval_id')
        with self.store.transaction():
            policy,config,tool=self._resolve(credential,name,scope);session=Session(credential.principal_id)
            old=self.store.db.execute('SELECT * FROM gateway_calls WHERE scope_id=? AND principal_id=? AND operation_id=?',(scope,session.principal_id,operation)).fetchone()
            if old:
                if not self._matches(old,policy,fingerprint,approval):fail('OPERATION_REUSED','This operation ID already addresses another exact call.')
                result=self.store.db.execute('SELECT outcome,error_code FROM gateway_call_results WHERE call_id=?',(old['id'],)).fetchone()
                if result and result['outcome'] in ('success','tool_error'):return self._cached(old['id'])
                fail('GATEWAY_CALL_UNCERTAIN','Existing call is pending, cancelled, not sent or uncertain. Inspect its receipt; no automatic replay.')
            self._approval(session,scope,policy,fingerprint,operation,approval)
            key=identifier();lease=leases.enter_context(self.executors.lease(key,create=True))
            self.store.db.execute('INSERT INTO gateway_calls VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)',(key,scope,session.principal_id,policy['upstream_id'],policy['upstream_revision'],policy['plugin_revision'],policy['tool_name'],policy['revision'],policy['discovery_job_id'],fingerprint,operation,approval,self.store.clock()))
            self.store.db.execute('INSERT INTO gateway_call_executors VALUES (?,?,?)',(key,encode(lease.metadata),self.store.clock()))
        def guard():
            lease.check()
            with self.store.transaction():
                current,values,_=self._resolve(credential,name,scope)
                if not self._matches(self.store.db.execute('SELECT * FROM gateway_calls WHERE id=?',(key,)).fetchone(),current,fingerprint,approval):fail('GATEWAY_ROUTE_STALE','Route changed during this operation.')
                if self.store.db.execute('SELECT 1 FROM gateway_call_results WHERE call_id=?',(key,)).fetchone():fail('GATEWAY_CALL_CANCELLED','This call already has a terminal receipt.')
                self.routing.check_followup(scope,session.principal_id,current['upstream_id'],current['tool_name'],fingerprint,operation,approval)
                return values
        def network_guard():
            values=guard()
            with self.store._lock:
                if self.store.db.in_transaction:fail('GATEWAY_TRANSACTION','Network cannot hold a database transaction open.')
            return values
        def before_send():
            with self.store.transaction():
                guard();self._approval(session,scope,policy,fingerprint,operation,approval)
                self.store.db.execute('INSERT INTO gateway_call_attempts VALUES (?,?)',(key,self.store.clock()))
                if approval:self.store.db.execute('INSERT INTO gateway_approval_uses VALUES (?,?)',(approval,key))
        cleanup=[]
        try:
            from .upstream_activation import authorization_binding
            with self.store.transaction():oauth_binding=authorization_binding(self.store,scope,policy['upstream_id'])
            options={} if oauth_binding is None else {'authorization_binding':oauth_binding}
            with client_lifecycle(self._factory(config,before_request=network_guard,execution_fd=lease.fd,**options),cleanup) as client:
                found=client.discover();network_guard()
                observed=self.store.db.execute('SELECT tools_digest,server_info_json,protocol_version FROM gateway_observations WHERE job_id=?',(policy['discovery_job_id'],)).fetchone()
                from .core import digest
                if observed is None or digest(found['tools'])!=observed['tools_digest'] or encode(found['server_info'])!=observed['server_info_json'] or found['protocol_version']!=observed['protocol_version']:fail('GATEWAY_CATALOG_CHANGED','Live upstream catalog differs from the reviewed native observation.')
                result=client.call(policy['tool_name'],args,before_send=before_send);guard()
            raw=json.dumps(result,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode();result_hash=hashlib.sha256(raw).hexdigest();too_large=len(raw)>786432
            with self.store.transaction():
                guard();self.store.db.execute('INSERT INTO gateway_call_results VALUES (?,?,?,?,?,?,?)',(key,'tool_error' if result.get('isError',False) else 'success','GATEWAY_RESULT_SIZE' if too_large else None,result_hash,self.store.clock(),session.principal_id,None))
                record_cleanup(self.store,scope,session.principal_id,cleanup[0] if cleanup else None,call_id=key)
            if too_large:result={'content':[{'type':'text','text':'GATEWAY_RESULT_SIZE: execution completed; inspect the call receipt, do not resend.'}],'isError':True};raw=encode(result).encode()
            with self._lock:
                self._cache[key]=(self.store.clock()+300,raw)
                while len(self._cache)>32 or sum(len(v[1]) for v in self._cache.values())>8388608:self._cache.popitem(last=False)
            return result
        except PlatformError as error:
            with self.store.transaction():
                sent=bool(self.store.db.execute('SELECT 1 FROM gateway_call_attempts WHERE call_id=?',(key,)).fetchone())
                self.store.db.execute('INSERT OR IGNORE INTO gateway_call_results VALUES (?,?,?,?,?,?,?)',(key,'unknown' if sent else 'not_sent',error.code,None,self.store.clock(),session.principal_id,None))
                record_cleanup(self.store,scope,session.principal_id,cleanup[0] if cleanup else None,call_id=key)
            raise
