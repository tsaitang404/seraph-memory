"""Native trusted-code plugin registry. No import from user paths or cloud creation."""
import json
from .core import fail,text,revision,digest,encode
from .privacy import credential_like

MANIFESTS={
 'gateway':{'id':'gateway','name':'MCP 网关','version':'2.0.0','api_version':1,
            'capabilities':['upstreams.read','upstreams.configure','tools.verify','tools.route','tools.write'],'contributions':['settings.gateway']},
 'git':{'id':'git','name':'Git Skill 仓库','version':'2.0.0','api_version':1,
        'capabilities':['repository.read','repository.write'],'contributions':['settings.git','skills.git','skills.publish']},
 'hermes':{'id':'hermes','name':'Hermes 配置接入','version':'1.0.0','api_version':1,
           'capabilities':['files.read','files.write'],'contributions':['settings.hermes','documents.hermes']},
 'trilium':{'id':'trilium','name':'Trilium 同步','version':'1.0.0','api_version':1,
            'capabilities':['notes.read','notes.write','graph.sync'],'contributions':['settings.trilium','graph.toolbar','documents.sync']},
}


class PluginRegistry:
    def __init__(self,store):self.store=store

    def inspect(self,session,scope_id,*,plugin_id):
        if plugin_id not in MANIFESTS:fail('PLUGIN_UNKNOWN','Use a packaged registered plugin.')
        with self.store.transaction():
            self.store._authorize(session,scope_id,'read')
            r=self.store.db.execute('SELECT r.* FROM plugin_heads h JOIN plugin_revisions r USING(scope_id,plugin_id,revision) WHERE h.scope_id=? AND h.plugin_id=?',(scope_id,plugin_id)).fetchone()
            manifest=json.loads(encode(MANIFESTS[plugin_id]));current=digest(manifest)
            changed=bool(r and r['manifest_digest']!=current);compatible=manifest.get('api_version')==1
            stored_grants=[] if r is None else json.loads(r['grants_json'])
            configured=False if r is None else bool(r['enabled'])
            return dict(manifest=manifest,manifest_digest=current,stored_manifest_digest=None if r is None else r['manifest_digest'],
                revision=0 if r is None else r['revision'],enabled=configured and not changed and compatible,configured_enabled=configured,compatible=compatible,
                grants=stored_grants,effective_grants=stored_grants if configured and not changed and compatible else [],config={} if r is None else json.loads(r['config_json']),review_required=changed,
                state='api_unsupported' if not compatible else 'review_required' if changed else 'enabled' if configured else 'disabled',
                ungranted_capabilities=sorted(set(manifest['capabilities'])-set(stored_grants)),
                obsolete_grants=sorted(set(stored_grants)-set(manifest['capabilities'])))

    def get(self,session,scope_id,*,plugin_id):
        value=self.inspect(session,scope_id,plugin_id=plugin_id)
        if not value['compatible']:fail('PLUGIN_API_UNSUPPORTED','This packaged plugin requires an unsupported host API.')
        if value['review_required']:fail('PLUGIN_VERSION_CHANGED','Review plugin manifest changes before execution.')
        return value

    def list(self,session,scope_id):
        # Inspection remains available when one plugin cannot run under a changed manifest.
        return {'items':[self.inspect(session,scope_id,plugin_id=k) for k in sorted(MANIFESTS)]}

    def history(self,session,scope_id,*,plugin_id,before_revision=None,limit=25):
        plugin_id=text(plugin_id,'plugin_id',128)
        if type(limit) is not int or not 1<=limit<=100:fail('INPUT_INVALID','Use bounded plugin history pages.')
        if before_revision is not None:revision(before_revision)
        with self.store.transaction():
            self.store._authorize(session,scope_id,'read')
            rows=self.store.db.execute('SELECT * FROM plugin_revisions WHERE scope_id=? AND plugin_id=? AND revision<? ORDER BY revision DESC LIMIT ?',(scope_id,plugin_id,before_revision or 9223372036854775807,limit+1)).fetchall()
            current=digest(MANIFESTS[plugin_id]) if plugin_id in MANIFESTS else None
            items=[]
            for row in rows[:limit]:
                r=dict(row);r['grants']=json.loads(r.pop('grants_json'));r['config']=json.loads(r.pop('config_json'));r['enabled']=bool(r['enabled']);r['matches_current_manifest']=r['manifest_digest']==current;items.append(r)
            return {'items':items,'next_before':rows[limit-1]['revision'] if len(rows)>limit else None,'packaged':plugin_id in MANIFESTS}

    def _configuration(self,plugin_id,enabled,grants,config):
        if plugin_id not in MANIFESTS:fail('PLUGIN_UNKNOWN','Use a packaged registered plugin.')
        if MANIFESTS[plugin_id].get('api_version')!=1:fail('PLUGIN_API_UNSUPPORTED','This packaged plugin requires an unsupported host API.')
        if (type(enabled) is not bool or not isinstance(grants,list) or any(not isinstance(g,str) or g not in MANIFESTS[plugin_id]['capabilities'] for g in grants)
                or len(set(grants))!=len(grants) or not isinstance(config,dict) or credential_like(encode({k:v for k,v in config.items() if k!='credential_ref'}))):
            fail('PLUGIN_CONFIGURATION','Supply bounded non-secret settings and declared grants.')
        config=json.loads(encode(config));grants=sorted(grants)
        if plugin_id=='hermes':
            from pathlib import Path
            if set(config)!={'profile_id','home'} or not isinstance(config['home'],str) or not Path(config['home']).is_absolute():fail('PLUGIN_CONFIGURATION','Use an explicit Hermes home and profile identity.')
            text(config['profile_id'],'profile_id',100)
        elif plugin_id=='gateway':
            if config:fail('PLUGIN_CONFIGURATION','Gateway enablement has no inline upstreams or secrets; use the scoped upstream registry.')
        elif plugin_id=='git':
            from .git_transport import configuration
            config=configuration(config)
        else:
            from .trilium_connector import TriliumConnector
            if set(config)!={'instance_id','endpoint','credential_ref'}:fail('PLUGIN_CONFIGURATION','Reuse an explicit Trilium connection and credential reference.')
            TriliumConnector(config['endpoint'],config['instance_id'],config['credential_ref'],lambda _:None)
        return grants,config

    def _append(self,session,scope,plugin,enabled,grants,config,old_revision,reason,operation):
        rev=old_revision+1
        self.store.db.execute('INSERT INTO plugin_revisions VALUES (?,?,?,?,?,?,?,?,?,?,?)',(scope,plugin,rev,digest(MANIFESTS[plugin]),int(enabled),encode(grants),encode(config),reason,session.principal_id,operation,self.store.clock()))
        self.store.db.execute('INSERT INTO plugin_heads VALUES (?,?,?) ON CONFLICT(scope_id,plugin_id) DO UPDATE SET revision=excluded.revision',(scope,plugin,rev))
        self.store._event(scope,'plugin',plugin,rev,'plugin.configured',operation)
        return self.get(session,scope,plugin_id=plugin)

    def review_preview(self,session,scope_id,*,plugin_id,enabled,grants,config):
        proposed_grants,proposed_config=self._configuration(plugin_id,enabled,grants,config)
        with self.store.transaction():
            old=self.inspect(session,scope_id,plugin_id=plugin_id)
            result={'plugin_id':plugin_id,'expected_revision':old['revision'],'manifest':old['manifest'],
                'manifest_digest':old['manifest_digest'],'stored_manifest_digest':old['stored_manifest_digest'],
                'review_required':old['review_required'],'previous_enabled':old['configured_enabled'],
                'previous_grants':old['grants'],'previous_config':old['config'],
                'enabled':enabled,'grants':proposed_grants,'config':proposed_config,
                'newly_requested_grants':sorted(set(proposed_grants)-set(old['grants'])),
                'removed_grants':sorted(set(old['grants'])-set(proposed_grants)),
                'network_request_made':False,'external_resources_created':False}
            return {**result,'plan_digest':digest(result)}

    def review_apply(self,session,scope_id,*,plugin_id,enabled,grants,config,expected_revision,plan_digest,reason,operation_id):
        revision(expected_revision,zero=True);reason=text(reason,'reason',1500)
        def action():
            self.store._admin(session)
            plan=self.review_preview(session,scope_id,plugin_id=plugin_id,enabled=enabled,grants=grants,config=config)
            if plan['expected_revision']!=expected_revision or plan['plan_digest']!=plan_digest:fail('REVISION_CONFLICT','Plugin settings or packaged manifest changed; review the current plan again.')
            return self._append(session,scope_id,plugin_id,enabled,plan['grants'],plan['config'],expected_revision,reason,operation_id)
        with self.store.transaction():
            self.store._admin(session)
            return self.store._command(session,scope_id,'admin',operation_id,'plugin.review_apply',dict(plugin_id=plugin_id,enabled=enabled,grants=grants,config=config,expected_revision=expected_revision,plan_digest=plan_digest,reason=reason),action)

    def configure(self,session,scope_id,*,plugin_id,enabled,grants,config,expected_revision,reason,operation_id):
        revision(expected_revision,zero=True);reason=text(reason,'reason',1500)
        grants,config=self._configuration(plugin_id,enabled,grants,config)
        payload=dict(plugin_id=plugin_id,enabled=enabled,grants=grants,config=config,expected_revision=expected_revision,reason=reason)
        with self.store.transaction():
            self.store._admin(session)
            def apply():
                old=self.get(session,scope_id,plugin_id=plugin_id)
                if old['revision']!=expected_revision:fail('REVISION_CONFLICT','Plugin settings changed.')
                return self._append(session,scope_id,plugin_id,enabled,grants,config,expected_revision,reason,operation_id)
            return self.store._command(session,scope_id,'admin',operation_id,'plugin.configure',payload,apply)

    def require(self,session,scope_id,plugin_id,*capabilities):
        value=self.get(session,scope_id,plugin_id=plugin_id)
        if not value['enabled'] or not set(capabilities)<=set(value['grants']):fail('PLUGIN_DISABLED','Plugin or requested host capability is disabled.')
        return value
