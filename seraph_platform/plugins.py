"""Native trusted-code plugin registry. No import from user paths or cloud creation."""
import json
from .core import fail,text,revision,digest,encode
from .privacy import credential_like

MANIFESTS={
 'git':{'id':'git','name':'Git Skill 仓库','version':'1.0.0','api_version':1,
        'capabilities':['repository.read'],'contributions':['settings.git','skills.git']},
 'hermes':{'id':'hermes','name':'Hermes 配置接入','version':'1.0.0','api_version':1,
           'capabilities':['files.read','files.write'],'contributions':['settings.hermes','documents.hermes']},
 'trilium':{'id':'trilium','name':'Trilium 同步','version':'1.0.0','api_version':1,
            'capabilities':['notes.read','notes.write','graph.sync'],'contributions':['settings.trilium','graph.toolbar','documents.sync']},
}


class PluginRegistry:
    def __init__(self,store):self.store=store

    def get(self,session,scope_id,*,plugin_id):
        if plugin_id not in MANIFESTS:fail('PLUGIN_UNKNOWN','Use a packaged registered plugin.')
        with self.store.transaction():
            self.store._authorize(session,scope_id,'read')
            r=self.store.db.execute('SELECT r.* FROM plugin_heads h JOIN plugin_revisions r USING(scope_id,plugin_id,revision) WHERE h.scope_id=? AND h.plugin_id=?',(scope_id,plugin_id)).fetchone()
            manifest=json.loads(encode(MANIFESTS[plugin_id]))
            if r and r['manifest_digest']!=digest(manifest):fail('PLUGIN_VERSION_CHANGED','Review plugin manifest changes before execution.')
            return dict(manifest=manifest,revision=0 if r is None else r['revision'],enabled=False if r is None else bool(r['enabled']),grants=[] if r is None else json.loads(r['grants_json']),config={} if r is None else json.loads(r['config_json']))

    def list(self,session,scope_id):
        return {'items':[self.get(session,scope_id,plugin_id=k) for k in sorted(MANIFESTS)]}

    def configure(self,session,scope_id,*,plugin_id,enabled,grants,config,expected_revision,reason,operation_id):
        if plugin_id not in MANIFESTS:fail('PLUGIN_UNKNOWN','Use a packaged registered plugin.')
        revision(expected_revision,zero=True);reason=text(reason,'reason',1500)
        if (type(enabled) is not bool or not isinstance(grants,list) or any(g not in MANIFESTS[plugin_id]['capabilities'] for g in grants)
                or len(set(grants))!=len(grants) or not isinstance(config,dict) or credential_like(encode({k:v for k,v in config.items() if k!='credential_ref'}))):
            fail('PLUGIN_CONFIGURATION','Supply bounded non-secret settings and declared grants.')
        config=json.loads(encode(config));grants=sorted(grants)
        if plugin_id=='hermes':
            from pathlib import Path
            if set(config)!={'profile_id','home'} or not isinstance(config['home'],str) or not Path(config['home']).is_absolute():fail('PLUGIN_CONFIGURATION','Use an explicit Hermes home and profile identity.')
            text(config['profile_id'],'profile_id',100)
        elif plugin_id=='git':
            from .git_transport import configuration
            config=configuration(config)
        else:
            from .trilium_connector import TriliumConnector
            if set(config)!={'instance_id','endpoint','credential_ref'}:fail('PLUGIN_CONFIGURATION','Reuse an explicit Trilium connection and credential reference.')
            TriliumConnector(config['endpoint'],config['instance_id'],config['credential_ref'],lambda _:None)
        payload=dict(plugin_id=plugin_id,enabled=enabled,grants=grants,config=config,expected_revision=expected_revision,reason=reason)
        with self.store.transaction():
            self.store._admin(session)
            def apply():
                old=self.get(session,scope_id,plugin_id=plugin_id)
                if old['revision']!=expected_revision:fail('REVISION_CONFLICT','Plugin settings changed.')
                rev=expected_revision+1
                self.store.db.execute('INSERT INTO plugin_revisions VALUES (?,?,?,?,?,?,?,?,?,?,?)',(scope_id,plugin_id,rev,digest(MANIFESTS[plugin_id]),int(enabled),encode(grants),encode(config),reason,session.principal_id,operation_id,self.store.clock()))
                self.store.db.execute('INSERT INTO plugin_heads VALUES (?,?,?) ON CONFLICT(scope_id,plugin_id) DO UPDATE SET revision=excluded.revision',(scope_id,plugin_id,rev))
                self.store._event(scope_id,'plugin',plugin_id,rev,'plugin.configured',operation_id)
                return self.get(session,scope_id,plugin_id=plugin_id)
            return self.store._command(session,scope_id,'admin',operation_id,'plugin.configure',payload,apply)

    def require(self,session,scope_id,plugin_id,*capabilities):
        value=self.get(session,scope_id,plugin_id=plugin_id)
        if not value['enabled'] or not set(capabilities)<=set(value['grants']):fail('PLUGIN_DISABLED','Plugin or requested host capability is disabled.')
        return value
