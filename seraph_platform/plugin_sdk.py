"""Versioned cooperative SDK for audited in-process native plugins, not a sandbox.

Bindings pin the existing scope, principal, configuration and capability ceiling.
No user entrypoints, dynamic imports, raw database handles or secret values are
part of this interface. Native Python code remains trusted platform code.
"""
import json
import re
from .core import fail,text,revision,digest,encode
from .plugins import PluginRegistry
from .privacy import credential_like

API_VERSION=1
EVENT_CAPABILITIES={
 'skill.published':'repository.read',
 'profile.file_created':'files.read','profile.file_updated':'files.read',
 'entity.updated':'graph.sync','entity.type_changed':'graph.sync','entity.identity_changed':'graph.sync',
 'assertion.created':'graph.sync','assertion.updated':'graph.sync','acceptance.changed':'graph.sync',
}
CORE_CAPABILITIES={
 'skill.export':'repository.read',
 'entity.get':'graph.sync','entity.resolve':'graph.sync','assertion.get':'graph.sync',
}


class NativePluginHost:
    api_version=API_VERSION
    def __init__(self,store,*,resolve_secret=None,http_transport=None,clock=None):
        self._store=store;self._network_options=dict(resolve_secret=resolve_secret,transport=http_transport,clock=clock);self._network=None
    def bind(self,session,scope_id,*,plugin_id,configuration_revision,capabilities):
        revision(configuration_revision)
        if not isinstance(capabilities,(list,tuple)) or not capabilities or any(not isinstance(c,str) for c in capabilities) or len(set(capabilities))!=len(capabilities):fail('PLUGIN_SDK_CAPABILITIES','Supply a nonempty exact capability ceiling.')
        binding=PluginBinding(self._store,session,scope_id,plugin_id,configuration_revision,frozenset(capabilities),host=self)
        binding.check();return binding

    def trilium_transport(self,binding,*,timeout=30):
        from .plugin_network import PluginNetworkHost
        if self._network is None:self._network=PluginNetworkHost(self,**self._network_options)
        handle=self._network.issue(binding)
        host=self._network
        class Transport:
            def request_json(self,payload):return host.request_json(binding,handle,payload,timeout=timeout)
        return Transport()


class PluginBinding:
    def __init__(self,store,session,scope,plugin,config_revision,capabilities,*,host):
        self._store=store;self._session=session;self._scope=scope;self._plugin=plugin
        self._revision=config_revision;self._capabilities=capabilities;self._manifest_digest=None;self._host=host
    def check(self,*capabilities):
        if not set(capabilities)<=self._capabilities:fail('PLUGIN_SDK_CAPABILITY','Operation exceeds this binding capability ceiling.')
        with self._store.transaction():
            self._store._admin(self._session);self._store._authorize(self._session,self._scope,'work')
            value=PluginRegistry(self._store).require(self._session,self._scope,self._plugin,*sorted(self._capabilities))
            if value['revision']!=self._revision:fail('GIT_CONFIGURATION_CHANGED' if self._plugin=='git' else 'PLUGIN_CONFIGURATION_CHANGED','Plugin binding configuration changed; bind a newly reviewed operation.')
            if self._manifest_digest is None:self._manifest_digest=value['manifest_digest']
            elif self._manifest_digest!=value['manifest_digest']:fail('PLUGIN_VERSION_CHANGED','Packaged code changed during the operation.')
            return value
    def config(self):return self.check()['config']
    def core(self,name,arguments):
        capability=CORE_CAPABILITIES.get(name)
        if capability is None or not isinstance(arguments,dict) or set(arguments)&{'session','scope_id','principal_id'}:fail('PLUGIN_SDK_COMMAND','Use an allowlisted scoped core operation; identity is host controlled.')
        with self._store.transaction():
            self.check(capability)
            from .skill_git import SkillGit
            def resolve_entity(session,scope,*,entity_id):
                from .entity_redirects import EntityRedirects
                self._store._authorize(session,scope,'read')
                return EntityRedirects(self._store)._resolve_in_snapshot(scope,text(entity_id,'entity_id'))
            methods={'entity.resolve':resolve_entity,'skill.export':SkillGit(self._store).export,'entity.get':self._store.get_entity,'assertion.get':self._store.get_assertion}
            import inspect
            try:inspect.signature(methods[name]).bind(self._session,self._scope,**arguments)
            except TypeError:fail('PLUGIN_SDK_COMMAND','Arguments do not match the core operation contract.')
            return methods[name](self._session,self._scope,**arguments)
    @staticmethod
    def _key(key):
        if not isinstance(key,str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._/-]{0,127}',key) or any(p in ('','..','.') for p in key.split('/')):fail('PLUGIN_STATE_KEY','Use a bounded logical state key, without filesystem traversal.')
        return key
    def state_get(self,key):
        key=self._key(key)
        with self._store.transaction():
            self.check()
            row=self._store.db.execute('SELECT r.* FROM plugin_state_heads h JOIN plugin_state_revisions r USING(scope_id,plugin_id,state_key,revision) WHERE scope_id=? AND plugin_id=? AND state_key=?',(self._scope,self._plugin,key)).fetchone()
            return {'key':key,'revision':0,'value':None} if row is None else {'key':key,'revision':row['revision'],'value':json.loads(row['value_json'])}
    def state_put(self,key,value,*,expected_revision,reason,operation_id):
        key=self._key(key);revision(expected_revision,zero=True);reason=text(reason,'reason',1500);text(operation_id,'operation_id')
        if operation_id!=operation_id.strip():fail('INPUT_INVALID','Operation ID must not contain surrounding whitespace.')
        raw=encode(value)
        if len(raw.encode())>16384:fail('PLUGIN_STATE_SIZE','Operational state is limited to 16 KiB per key.')
        if credential_like(raw) or credential_like(key) or credential_like(reason):fail('PLUGIN_STATE_SECRET','Store only non-secret operational metadata; use host-managed credential references.')
        self.check()
        op='plugin-state:'+digest({'scope':self._scope,'plugin':self._plugin,'operation_id':operation_id})
        payload={'plugin_id':self._plugin,'configuration_revision':self._revision,'key':key,'value':value,'expected_revision':expected_revision,'reason':reason}
        def action():
            self.check();old=self.state_get(key)
            if old['revision']!=expected_revision:fail('REVISION_CONFLICT','Plugin state changed; read before updating.')
            version=expected_revision+1
            self._store.db.execute('INSERT INTO plugin_state_revisions VALUES (?,?,?,?,?,?,?,?,?,?)',(self._scope,self._plugin,key,version,raw,self._revision,self._session.principal_id,reason,op,self._store.clock()))
            self._store.db.execute('INSERT INTO plugin_state_heads VALUES (?,?,?,?) ON CONFLICT(scope_id,plugin_id,state_key) DO UPDATE SET revision=excluded.revision',(self._scope,self._plugin,key,version))
            return self.state_get(key)
        return self._store._command(self._session,self._scope,'write',op,'plugin.state_put',payload,action)
    def state_history(self,key,*,before_revision=None,limit=25):
        key=self._key(key)
        if before_revision is not None:revision(before_revision)
        if type(limit) is not int or not 1<=limit<=100:fail('INPUT_INVALID','Use bounded state history pages.')
        with self._store.transaction():
            self.check()
            rows=self._store.db.execute('SELECT * FROM plugin_state_revisions WHERE scope_id=? AND plugin_id=? AND state_key=? AND revision<? ORDER BY revision DESC LIMIT ?',(self._scope,self._plugin,key,before_revision or 9223372036854775807,limit+1)).fetchall()
            items=[]
            for row in rows[:limit]:
                value=dict(row);value['value']=json.loads(value.pop('value_json'));items.append(value)
            return {'items':items,'next_before':rows[limit-1]['revision'] if len(rows)>limit else None}
    def events(self,*,event_types,after_sequence=0,limit=25):
        revision(after_sequence,zero=True)
        if not isinstance(event_types,list) or not event_types or len(event_types)>32 or any(not isinstance(t,str) or t not in EVENT_CAPABILITIES for t in event_types) or len(set(event_types))!=len(event_types):fail('PLUGIN_SDK_EVENTS','Use explicit supported event types.')
        if type(limit) is not int or not 1<=limit<=100:fail('INPUT_INVALID','Use bounded event pages.')
        with self._store.transaction():
            self.check(*(EVENT_CAPABILITIES[t] for t in event_types))
            rows=self._store.db.execute('SELECT sequence,event_id,aggregate_type,aggregate_id,aggregate_revision,event_type,created_at FROM outbox WHERE scope_id=? AND sequence>? AND event_type IN ('+','.join('?' for _ in event_types)+') ORDER BY sequence LIMIT ?',[self._scope,after_sequence,*event_types,limit+1]).fetchall()
            items=[dict(r) for r in rows[:limit]]
            from .plugin_identity import identity_transition
            for item in items:
                if item['event_type']=='entity.identity_changed':item['identity_transition']=identity_transition(self._store,self._scope,item['event_id'])
            return {'items':items,'next_after':rows[limit-1]['sequence'] if len(rows)>limit else None,'last_sequence':rows[min(len(rows),limit)-1]['sequence'] if rows else after_sequence}

    def job_status(self,job_id):
        job_id=text(job_id,'job_id')
        with self._store.transaction():
            self.check()
            row=self._store.db.execute('SELECT id,kind,state,attempts,fencing_token,error_code,created_at,updated_at FROM jobs WHERE id=? AND scope_id=?',(job_id,self._scope)).fetchone()
            if row is None or not row['kind'].startswith(self._plugin+'.'):fail('NOT_FOUND','Task is unavailable in this plugin namespace.')
            return dict(row)
    def contributions(self):
        return list(self.check()['manifest']['contributions'])
