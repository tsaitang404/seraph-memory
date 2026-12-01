"""Scoped, versioned MCP upstream discovery and explicit read-only verification.

No transparent calls, OAuth objects, credential creation or automatic retries.
"""
import json,re
from .core import fail,text,revision,digest,encode,identifier,PlatformError
from .plugins import PluginRegistry
from .plugin_sdk import NativePluginHost
from .queue import JobQueue
from .privacy import credential_like
from .gateway_transport import configuration,client_lifecycle,record_cleanup


def _upstream_id(value):
    if not isinstance(value,str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,39}',value):fail('GATEWAY_ID','Use a stable ordinary upstream identifier.')
    return value


def tool_name(scope,key,name):
    prefix='gw_'+digest([scope,key])[:12]+'_'
    return prefix+name[:95]+'_'+digest(name)[:16]


class Gateway:
    def __init__(self,store):self.store=store;self.plugins=PluginRegistry(store);self.queue=JobQueue(store)
    def _row(self,scope,key):
        row=self.store.db.execute('SELECT r.* FROM gateway_upstream_heads h JOIN gateway_upstream_revisions r USING(scope_id,upstream_id,revision) WHERE h.scope_id=? AND h.upstream_id=?',(scope,key)).fetchone()
        if row is None:fail('NOT_FOUND','Upstream is unavailable in this scope.')
        return dict(row)
    def get(self,session,scope_id,*,upstream_id):
        with self.store.transaction():
            self.store._authorize(session,scope_id,'read');row=self._row(scope_id,upstream_id);plugin=self.plugins.inspect(session,scope_id,plugin_id='gateway')
            observed=self.store.db.execute('SELECT o.* FROM gateway_observations o JOIN gateway_requests r ON r.job_id=o.job_id WHERE r.scope_id=? AND r.upstream_id=? AND r.upstream_revision=? AND r.plugin_revision=? ORDER BY o.rowid DESC LIMIT 1',(scope_id,upstream_id,row['revision'],plugin['revision'])).fetchone()
            oauth=self.store.db.execute('SELECT state FROM gateway_authorization_bindings WHERE scope_id=? AND upstream_id=? AND upstream_revision=?',(scope_id,upstream_id,row['revision'])).fetchone()
            verified=None if observed is None else self.store.db.execute('SELECT v.verified_at FROM gateway_verifications v JOIN gateway_requests r ON r.job_id=v.job_id JOIN gateway_observations o ON o.job_id=v.discovery_job_id WHERE r.scope_id=? AND r.upstream_id=? AND r.upstream_revision=? AND r.plugin_revision=? AND o.tools_digest=? AND o.server_info_json=? AND o.protocol_version=? ORDER BY v.rowid DESC LIMIT 1',(scope_id,upstream_id,row['revision'],plugin['revision'],observed['tools_digest'],observed['server_info_json'],observed['protocol_version'])).fetchone()
            return {'oauth_binding_state':None if oauth is None else oauth['state'],'upstream_id':upstream_id,'revision':row['revision'],'owner_principal_id':row['owner_principal_id'],'config':json.loads(row['config_json']),
                'state':'plugin_disabled' if not plugin['enabled'] else 'call_verified' if verified else 'tools_loaded' if observed else 'configured_not_checked',
                'discovery_job_id':None if observed is None else observed['job_id'],'tools_count':0 if observed is None else len(json.loads(observed['tools_json'])),
                'credential_used':None if observed is None else bool(observed['credential_used']),'observed_at':None if observed is None else observed['observed_at'],'verified_at':None if verified is None else verified['verified_at'],
                'current_connection_unchecked':True,'transparent_calls_enabled':None,'routing_requires_host_and_policy':True}
    def list(self,session,scope_id,*,after='',limit=25):
        if not isinstance(after,str) or len(after)>40 or type(limit) is not int or not 1<=limit<=100:fail('INPUT_INVALID','Use bounded upstream pages.')
        with self.store.transaction():
            self.store._authorize(session,scope_id,'read')
            rows=self.store.db.execute('SELECT upstream_id FROM gateway_upstream_heads WHERE scope_id=? AND upstream_id>? ORDER BY upstream_id LIMIT ?',(scope_id,after,limit+1)).fetchall()
            return {'items':[self.get(session,scope_id,upstream_id=r['upstream_id']) for r in rows[:limit]],'next_after':rows[limit-1]['upstream_id'] if len(rows)>limit else None}
    def configuration_preview(self,session,scope_id,*,upstream_id,values):
        key=_upstream_id(upstream_id);values=configuration(values)
        if credential_like(encode({k:v for k,v in values.items() if k!='credential_ref'})):fail('GATEWAY_CONFIGURATION','Never put credentials in upstream metadata.')
        with self.store.transaction():
            self.store._admin(session);self.store._authorize(session,scope_id,'write');self.plugins.require(session,scope_id,'gateway','upstreams.configure')
            previous=None
            for row in self.store.db.execute('SELECT r.* FROM gateway_upstream_heads h JOIN gateway_upstream_revisions r USING(scope_id,upstream_id,revision) WHERE h.scope_id=?',(scope_id,)):
                old=json.loads(row['config_json'])
                if row['upstream_id']==key:previous={**dict(row),'config':old}
                else:
                    if digest([scope_id,row['upstream_id']])[:12]==digest([scope_id,key])[:12]:fail('GATEWAY_NAMESPACE_COLLISION','Use an unambiguous stable upstream namespace.')
                    if all(old[k]==values[k] for k in ('endpoint','auth','credential_ref')):fail('GATEWAY_UPSTREAM_EXISTS','Reuse the existing endpoint and credential identity; do not create a replacement.')
            plan={'upstream_id':key,'values':values,'expected_revision':0 if previous is None else previous['revision'],'previous_config':None if previous is None else previous['config'],'network_request_made':False}
            return {**plan,'plan_digest':digest(plan)}
    def configure(self,session,scope_id,*,upstream_id,values,expected_revision,reason,operation_id,plan_digest=None):
        key=_upstream_id(upstream_id);values=configuration(values);revision(expected_revision,zero=True);reason=text(reason,'reason',1500)
        def action():
            plan=self.configuration_preview(session,scope_id,upstream_id=key,values=values)
            if plan['expected_revision']!=expected_revision or plan_digest is not None and plan['plan_digest']!=plan_digest:fail('REVISION_CONFLICT','Upstream metadata changed; preview current values and reuse the existing ID.')
            owner=self._row(scope_id,key)['owner_principal_id'] if expected_revision else session.principal_id
            self.store.db.execute('INSERT INTO gateway_upstream_revisions VALUES (?,?,?,?,?,?,?,?,?)',(scope_id,key,expected_revision+1,encode(values),owner,session.principal_id,reason,operation_id,self.store.clock()))
            self.store.db.execute('INSERT INTO gateway_upstream_heads VALUES (?,?,?) ON CONFLICT(scope_id,upstream_id) DO UPDATE SET revision=excluded.revision',(scope_id,key,expected_revision+1))
            return self.get(session,scope_id,upstream_id=key)
        payload=dict(upstream_id=key,values=values,expected_revision=expected_revision,reason=reason)
        if plan_digest is not None:payload['plan_digest']=plan_digest
        return self.store._command(session,scope_id,'write',operation_id,'gateway.configure',payload,action)
    def _request(self,session,scope,key,kind,expected_revision,reason,operation_id,*,discovery_job_id=None,arguments=None):
        key=_upstream_id(key);revision(expected_revision);reason=text(reason,'reason',1500)
        if arguments is None:arguments={}
        if not isinstance(arguments,dict) or len(encode(arguments))>16384 or credential_like(encode(arguments)):fail('GATEWAY_VERIFICATION_ARGUMENTS','Only bounded non-secret synthetic verification arguments may be recorded.')
        def action():
            self.store._admin(session);self.store._authorize(session,scope,'work');p=self.plugins.require(session,scope,'gateway','upstreams.read',*(['tools.verify'] if kind=='verify' else []));row=self._row(scope,key)
            if row['revision']!=expected_revision:fail('REVISION_CONFLICT','Review current upstream configuration.')
            if row['owner_principal_id']!=session.principal_id:fail('GATEWAY_OWNER','Only the configured owner may queue native work.')
            config=json.loads(row['config_json'])
            from .upstream_activation import authorization_binding
            authorization_binding(self.store,scope,key)
            if kind=='verify':
                observed=self._observation(scope,key,discovery_job_id,expected_revision,p['revision'])
                if not config['verification_tool'] or not any(t['name']==config['verification_tool'] for t in json.loads(observed['tools_json'])):fail('GATEWAY_VERIFICATION_TOOL','Explicitly configure an existing reviewed read-only verification tool first.')
            payload={'actor':session.principal_id,'nonce':identifier(),'arguments':arguments}
            job=self.queue._enqueue(scope,kind='gateway.'+kind+'/1',dedupe_key='gateway:'+payload['nonce'],payload=payload,input_versions=[],max_attempts=1)
            self.store.db.execute('INSERT INTO gateway_requests VALUES (?,?,?,?,?,?,?,?,?,?,?)',(job['id'],scope,key,expected_revision,p['revision'],session.principal_id,kind,discovery_job_id,digest(payload),reason,self.store.clock()))
            return {'job_id':job['id'],'state':job['state'],'network_request_made':False}
        return self.store._command(session,scope,'write',operation_id,'gateway.'+kind,dict(upstream_id=key,expected_revision=expected_revision,reason=reason,discovery_job_id=discovery_job_id,arguments=arguments),action)
    def discover(self,session,scope_id,*,upstream_id,expected_revision,reason,operation_id):return self._request(session,scope_id,upstream_id,'discover',expected_revision,reason,operation_id)
    def verify(self,session,scope_id,*,upstream_id,expected_revision,discovery_job_id,arguments,reason,operation_id):return self._request(session,scope_id,upstream_id,'verify',expected_revision,reason,operation_id,discovery_job_id=discovery_job_id,arguments=arguments)
    def _observation(self,scope,key,job,upstream_revision,plugin_revision):
        row=self.store.db.execute('SELECT o.* FROM gateway_observations o JOIN gateway_requests r ON r.job_id=o.job_id WHERE o.job_id=? AND r.scope_id=? AND r.upstream_id=? AND r.upstream_revision=? AND r.plugin_revision=?',(job,scope,key,upstream_revision,plugin_revision)).fetchone()
        if row is None:fail('GATEWAY_DISCOVERY_REQUIRED','Use a native complete discovery of this current configuration.')
        return row
    def status(self,session,scope_id,*,job_id):
        with self.store.transaction():
            self.store._authorize(session,scope_id,'read')
            row=self.store.db.execute('SELECT * FROM gateway_requests WHERE job_id=? AND scope_id=? AND principal_id=?',(job_id,scope_id,session.principal_id)).fetchone()
            if row is None:fail('NOT_FOUND','Gateway task is unavailable for this identity.')
            job=self.queue.get(session,scope_id,job_id)
            observed=self.store.db.execute('SELECT tools_json,credential_used FROM gateway_observations WHERE job_id=?',(job_id,)).fetchone()
            verified=self.store.db.execute('SELECT tool_name,result_digest FROM gateway_verifications WHERE job_id=?',(job_id,)).fetchone()
            result={'state':'tools_loaded','tools_count':len(json.loads(observed['tools_json'])),'credential_used':bool(observed['credential_used'])} if observed else {'state':'call_verified','tool_name':verified['tool_name'],'result_digest':verified['result_digest']} if verified else None
            return {'job_id':job_id,'kind':row['kind'],'state':job['state'],'error_code':job['error_code'],'native_observation':bool(observed),'native_verification':bool(verified),'result':result,'session_cleanup':(lambda r:None if r is None else dict(r))(self.store.db.execute('SELECT outcome,attempted,recorded_at FROM gateway_session_cleanups WHERE job_id=?',(job_id,)).fetchone())}
    def requests(self,session,scope_id,*,after='',limit=25):
        if not isinstance(after,str) or type(limit) is not int or not 1<=limit<=100:fail('INPUT_INVALID','Use bounded task pages.')
        with self.store.transaction():
            self.store._authorize(session,scope_id,'read')
            rows=self.store.db.execute('SELECT job_id FROM gateway_requests WHERE scope_id=? AND principal_id=? AND job_id>? ORDER BY job_id LIMIT ?',(scope_id,session.principal_id,after,limit+1)).fetchall()
            return {'items':[self.status(session,scope_id,job_id=r['job_id']) for r in rows[:limit]],'next_after':rows[limit-1]['job_id'] if len(rows)>limit else None}
    def history(self,session,scope_id,*,upstream_id,before_revision=None,limit=25):
        if before_revision is not None:revision(before_revision)
        if type(limit) is not int or not 1<=limit<=100:fail('INPUT_INVALID','Use bounded metadata history pages.')
        with self.store.transaction():
            self.get(session,scope_id,upstream_id=upstream_id)
            rows=self.store.db.execute('SELECT * FROM gateway_upstream_revisions WHERE scope_id=? AND upstream_id=? AND revision<? ORDER BY revision DESC LIMIT ?',(scope_id,upstream_id,before_revision or 9223372036854775807,limit+1)).fetchall()
            items=[]
            for row in rows[:limit]:
                value=dict(row);value['config']=json.loads(value.pop('config_json'));items.append(value)
            return {'items':items,'next_before':rows[limit-1]['revision'] if len(rows)>limit else None}
    def tools(self,session,scope_id,*,upstream_id,after='',limit=25):
        if not isinstance(after,str) or len(after)>128 or type(limit) is not int or not 1<=limit<=100:fail('INPUT_INVALID','Use bounded tool pages.')
        with self.store.transaction():
            current=self.get(session,scope_id,upstream_id=upstream_id)
            if current['discovery_job_id'] is None:return {'items':[],'next_after':None}
            observed=self.store.db.execute('SELECT tools_json FROM gateway_observations WHERE job_id=?',(current['discovery_job_id'],)).fetchone();tools=sorted((t for t in json.loads(observed[0]) if t['name']>after),key=lambda t:t['name'])
            return {'items':[{**t,'name':tool_name(scope_id,upstream_id,t['name']),'upstream_tool_name':t['name'],'verification_selected':t['name']==current['config']['verification_tool']} for t in tools[:limit]],'next_after':tools[limit-1]['name'] if len(tools)>limit else None,'call_routing_enabled':None,'descriptors_only':True}
    def process_one(self,session,scope_id,*,client_factory):
        with self.store.transaction():
            self.store._admin(session);job=self.queue.claim(session,scope_id,kinds=['gateway.discover/1','gateway.verify/1'],lease_seconds=600)
            if job is None:return {'state':'idle'}
        req=None;binding=None
        def guard():
            nonlocal req,binding
            with self.store.transaction():
                self.queue._running(self.queue._owned(session,scope_id,job['id'],job['fencing_token']))
                row=self.store.db.execute('SELECT * FROM gateway_requests WHERE job_id=? AND scope_id=?',(job['id'],scope_id)).fetchone()
                if row is None or row['principal_id']!=session.principal_id or row['payload_digest']!=digest(job['payload']) or job['kind']!='gateway.'+row['kind']+'/1':fail('GATEWAY_REQUEST_UNTRUSTED','Only recorded host-owned gateway requests may access upstreams.')
                req=dict(row)
                if binding is None:binding=NativePluginHost(self.store).bind(session,scope_id,plugin_id='gateway',configuration_revision=req['plugin_revision'],capabilities=['upstreams.read','tools.verify'] if req['kind']=='verify' else ['upstreams.read'])
                binding.check();current=self._row(scope_id,req['upstream_id'])
                if current['revision']!=req['upstream_revision'] or current['owner_principal_id']!=session.principal_id:fail('GATEWAY_CONFIGURATION_CHANGED','Upstream changed after this operation was queued.')
                return json.loads(current['config_json'])
        def network_guard():
            config=guard()
            with self.store._lock:
                if self.store.db.in_transaction:fail('GATEWAY_TRANSACTION','Network cannot hold a database transaction open.')
            return config
        cleanup=[]
        try:
            config=guard()
            from .upstream_activation import authorization_binding
            with self.store.transaction():oauth_binding=authorization_binding(self.store,scope_id,req['upstream_id'])
            options={} if oauth_binding is None else {'authorization_binding':oauth_binding}
            with client_lifecycle(client_factory(config,before_request=network_guard,**options),cleanup) as client:
                found=client.discover();guard()
                names=[tool_name(scope_id,req['upstream_id'],t['name']) for t in found['tools']]
                if len(set(names))!=len(names):fail('GATEWAY_NAMESPACE_COLLISION','Do not expose ambiguous namespaced tools.')
                if req['kind']=='discover':outcome={'state':'tools_loaded','tools_count':len(found['tools']),'credential_used':found['credential_used']}
                else:
                    old=self._observation(scope_id,req['upstream_id'],req['discovery_job_id'],req['upstream_revision'],req['plugin_revision'])
                    if digest(found['tools'])!=old['tools_digest'] or encode(found['server_info'])!=old['server_info_json'] or found['protocol_version']!=old['protocol_version']:fail('GATEWAY_CATALOG_CHANGED','Catalog changed; explicitly rediscover before verification.')
                    result=client.call(config['verification_tool'],job['payload']['arguments']);guard()
                    if result.get('isError',False):fail('GATEWAY_TOOL_ERROR','Verification tool returned an upstream business error; not verified.')
                    outcome={'state':'call_verified','tool_name':config['verification_tool'],'result_digest':digest(result)}
            def effect():
                guard()
                if req['kind']=='discover':self.store.db.execute('INSERT INTO gateway_observations VALUES (?,?,?,?,?,?,?)',(job['id'],encode(found['tools']),digest(found['tools']),encode(found['server_info']),found['protocol_version'],int(found['credential_used']),self.store.clock()))
                else:self.store.db.execute('INSERT INTO gateway_verifications VALUES (?,?,?,?,?)',(job['id'],req['discovery_job_id'],config['verification_tool'],outcome['result_digest'],self.store.clock()))
                record_cleanup(self.store,scope_id,session.principal_id,cleanup[0] if cleanup else None,job_id=job['id'])
                return outcome
            return self.queue.complete(session,scope_id,job['id'],job['fencing_token'],result=outcome,effect=effect)
        except PlatformError as error:
            with self.store.transaction():
                result=self.queue.retry(session,scope_id,job['id'],job['fencing_token'],error_code=error.code,retryable=False)
                record_cleanup(self.store,scope_id,session.principal_id,cleanup[0] if cleanup else None,job_id=job['id'])
                return result
