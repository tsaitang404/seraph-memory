"""Packaged native-plugin host. Explicit scope, identity, secrets and loop only."""
import json
from .core import Session,PlatformError,digest,encode
from .plugins import PluginRegistry
from .config_sync import ConfigDocuments,DocumentSync,HermesFiles
from .hermes_instances import HermesInstances
from .trilium_connector import TriliumConnector
from .client import ClientError


class NativePluginWorker:
    def __init__(self,store,*,resolver,files_factory=None,git_resolver=None,git_fetcher_factory=None,git_writer_factory=None,plugin_http_transport=None,gateway_enabled=False,gateway_resolver=None,gateway_client_factory=None,gateway_timeout=60,gateway_cleanup_timeout=2,instance_id=None,skill_routes=None):
        from .gateway_transport import validate_budgets
        validate_budgets(gateway_timeout,gateway_cleanup_timeout);self.gateway_timeout=gateway_timeout;self.gateway_cleanup_timeout=gateway_cleanup_timeout
        if type(gateway_enabled) is not bool:raise PlatformError('GATEWAY_NETWORK_FLAG','Use an explicit gateway network flag.')
        self.gateway_enabled=gateway_enabled;self.gateway_resolver=gateway_resolver;self.gateway_client_factory=gateway_client_factory
        self.store=store;self.plugins=PluginRegistry(store);self.resolver=resolver;self.instance_id=instance_id
        if instance_id is not None and not isinstance(instance_id,str):raise PlatformError('HERMES_INSTANCE_ID','Use an explicit Hermes instance identity.')
        self.git_resolver=git_resolver or (lambda ref:None);self.git_fetcher_factory=git_fetcher_factory;self.git_writer_factory=git_writer_factory
        self.files_factory=files_factory or self._hermes_files;self.plugin_http_transport=plugin_http_transport
        self.skill_routes=skill_routes
    def _hermes_files(self,home):
        try:from tools.memory_tool_store import MemoryStore
        except ImportError:raise PlatformError('PLUGIN_AGENT_UNAVAILABLE','Hermes file adapter is not installed.') from None
        return HermesFiles(home,lock=MemoryStore._file_lock)
    def _verify_instance(self,session,scope):
        if self.instance_id:
            return HermesInstances(self.store).runtime_config(session,scope,instance_id=self.instance_id)
        return None
    def _state(self,session,scope,key,default):
        if self.instance_id:
            HermesInstances(self.store).active_for_worker(session,scope,instance_id=self.instance_id)
            row=self.store.db.execute('SELECT value_json FROM hermes_instance_runtime_state WHERE scope_id=? AND instance_id=? AND plugin_id=? AND key=?',(scope,self.instance_id,'trilium',key)).fetchone()
            return default if row is None else json.loads(row[0])
        row=self.store.db.execute('SELECT value_json FROM plugin_runtime_state WHERE scope_id=? AND plugin_id=? AND key=?',(scope,'trilium',key)).fetchone()
        return default if row is None else json.loads(row[0])
    def _save(self,session,scope,key,value):
        with self.store.transaction():
            if self.instance_id:
                HermesInstances(self.store).active_for_worker(session,scope,instance_id=self.instance_id)
                self.store.db.execute('INSERT INTO hermes_instance_runtime_state VALUES (?,?,?,?,?,?,?) ON CONFLICT(scope_id,instance_id,plugin_id,key) DO UPDATE SET value_json=excluded.value_json,revision=hermes_instance_runtime_state.revision+1,updated_at=excluded.updated_at',(scope,self.instance_id,'trilium',key,encode(value),1,self.store.clock()))
            else:
                self.store.db.execute('INSERT INTO plugin_runtime_state VALUES (?,?,?,?) ON CONFLICT(scope_id,plugin_id,key) DO UPDATE SET value_json=excluded.value_json',(scope,'trilium',key,encode(value)))
    def _page(self,session,scope,table,cursor,limit):
        with self.store.transaction():
            self.store._admin(session);self.store._authorize(session,scope,'write')
            after=self._state(session,scope,cursor,'')
            instance_clause=' AND instance_id=?' if self.instance_id and table=='plugin_documents' else ''
            params=[scope,after]
            if instance_clause:params.append(self.instance_id)
            rows=self.store.db.execute('SELECT id FROM '+table+' WHERE scope_id=? AND id>?'+instance_clause+' ORDER BY id LIMIT ?',(*params,limit)).fetchall()
            self._save(session,scope,cursor,rows[-1]['id'] if len(rows)==limit else '')
            return [r['id'] for r in rows]
    def _priority(self,session,scope,kind,*,files=None,profile=None,limit=5):
        """Persist event cursors and FIFO priorities; periodic scans remain repair."""
        key=kind+'_signal_cursor';pending_key=kind+'_pending'
        table='plugin_documents' if kind=='document' else 'trilium_sync_maps'
        with self.store.transaction():
            self.store._admin(session);self.store._authorize(session,scope,'work')
            maximum=self.store.db.execute('SELECT COALESCE(MAX(sequence),0) FROM outbox WHERE scope_id=?',(scope,)).fetchone()[0]
            cursor=self._state(session,scope,key,None);pending=list(dict.fromkeys([*self._state(session,scope,kind+'_inflight',[]),*self._state(session,scope,pending_key,[])]))
            if cursor is None:cursor=maximum
            events=self.store.db.execute("SELECT * FROM outbox WHERE scope_id=? AND sequence>? AND sequence<=? AND event_type IN ('source.recorded','entity.updated','entity.type_changed','entity.identity_changed','trilium.identity_review_confirmed','assertion.created','assertion.updated','acceptance.changed','profile.file_created','profile.file_updated') ORDER BY sequence LIMIT 1000",(scope,cursor,maximum)).fetchall()
            candidates=[]
            for event in events:
                identity=event['aggregate_id']
                if event['event_type'].startswith('profile.'):
                    if kind=='document':candidates.extend(r[0] for r in self.store.db.execute('''SELECT h.document_id FROM profile_binding_heads h JOIN profile_binding_revisions b USING(scope_id,document_id,revision) JOIN profile_files f ON f.id=b.file_id WHERE h.scope_id=? AND f.preset_id=(SELECT preset_id FROM profile_files WHERE scope_id=? AND id=?)''',(scope,scope,identity)))
                    continue
                if event['event_type']=='source.recorded':
                    if kind=='document':candidates.extend(r[0] for r in self.store.db.execute('SELECT id FROM plugin_documents WHERE scope_id=? AND source_id=?',(scope,identity)))
                    candidates.extend(r[0] for r in self.store.db.execute('SELECT DISTINCT m.id FROM '+table+''' m JOIN legacy_http_revisions r
                        ON r.scope_id=m.scope_id AND r.note_id=m.note_id WHERE m.scope_id=? AND r.source_id=? AND r.source_revision=?''',(scope,identity,event['aggregate_revision'])))
                elif kind=='graph':
                    if event['event_type']=='trilium.identity_review_confirmed':
                        from .plugin_identity import reviewed_entities
                        ids=sorted(reviewed_entities(self.store,scope,event['event_id']))
                        candidates.extend(r[0] for r in self.store.db.execute('SELECT id FROM trilium_sync_maps WHERE scope_id=? AND entity_id IN (SELECT value FROM json_each(?))',(scope,encode(ids))))
                    elif event['event_type']=='entity.identity_changed':
                        from .plugin_identity import affected_entities
                        ids=sorted(affected_entities(self.store,scope,event['event_id']))
                        candidates.extend(r[0] for r in self.store.db.execute('SELECT id FROM trilium_sync_maps WHERE scope_id=? AND entity_id IN (SELECT value FROM json_each(?))',(scope,encode(ids))))
                    elif event['event_type'].startswith('entity.'):
                        candidates.extend(r[0] for r in self.store.db.execute('SELECT id FROM trilium_sync_maps WHERE scope_id=? AND entity_id=?',(scope,identity)))
                    else:
                        candidates.extend(r[0] for r in self.store.db.execute("""SELECT DISTINCT m.id FROM trilium_sync_maps m JOIN assertion_revisions r
                            ON r.scope_id=m.scope_id AND (json_extract(r.body_json,'$.subject_id')=m.entity_id OR json_extract(r.body_json,'$.object_entity_id')=m.entity_id)
                            WHERE m.scope_id=? AND r.assertion_id=?""",(scope,identity)))
            if self.instance_id:
                table_column='instance_id'
                candidates=[key for key in candidates if self.store.db.execute('SELECT 1 FROM '+table+' WHERE scope_id=? AND id=? AND '+table_column+'=?',(scope,key,self.instance_id)).fetchone()]
                pending=[key for key in pending if self.store.db.execute('SELECT 1 FROM '+table+' WHERE scope_id=? AND id=? AND '+table_column+'=?',(scope,key,self.instance_id)).fetchone()]
            self._save(session,scope,pending_key,list(dict.fromkeys([*pending,*candidates])))
            self._save(session,scope,key,events[-1]['sequence'] if len(events)==1000 else maximum)
            if kind=='document':
                rows=self.store.db.execute("""SELECT d.id,d.relative_path,r.content,b.content AS baseline FROM plugin_documents d JOIN sources s ON s.id=d.source_id
                    JOIN source_revisions r ON r.source_id=s.id AND r.revision=s.current_revision
                    JOIN plugin_document_baselines b ON b.document_id=d.id AND b.revision=d.revision
                    WHERE d.scope_id=? AND d.profile_id=? AND (? IS NULL OR d.instance_id=?) ORDER BY d.id LIMIT 10001""",(scope,profile,self.instance_id,self.instance_id)).fetchall()
                if len(rows)>10000:raise PlatformError('PLUGIN_WORKLOAD_TOO_LARGE','Page the configured file profile explicitly.')
            else:rows=[]
        # No database transaction is held while taking Agent locks or reading files.
        for row in rows:
            try:
                with files.locked(row['relative_path']):local=files.read(row['relative_path'])
                if local!=row['baseline'] or row['content']!=row['baseline']:candidates.append(row['id'])
            except (PlatformError,OSError):candidates.append(row['id'])
        with self.store.transaction():
            pending=list(dict.fromkeys([*self._state(session,scope,pending_key,pending),*candidates]))
            if len(pending)>10000:raise PlatformError('PLUGIN_WORKLOAD_TOO_LARGE','Pending plugin work exceeds its bounded page.')
            ready=pending[:limit];self._save(session,scope,pending_key,pending[limit:]);self._save(session,scope,kind+'_inflight',ready)
            return ready
    def _retry_priority(self,session,scope,kind,key,error):
        if error not in ('TRILIUM_TRANSPORT_ERROR','TRILIUM_REMOTE_ERROR','CLIENT_TRANSPORT_ERROR'):return
        with self.store.transaction():self._save(session,scope,kind+'_pending',list(dict.fromkeys([*self._state(session,scope,kind+'_pending',[]),key])))
    def documents(self,session,scope,limit=5):
        instance_config=self._verify_instance(session,scope)
        h=self.plugins.require(session,scope,'hermes','files.read','files.write')
        if instance_config and (h['config'].get('profile_id') != instance_config['profile_id'] or h['config'].get('home') != instance_config['home']):
            raise PlatformError('PLUGIN_PROFILE','Hermes plugin configuration disagrees with the registered instance.')
        t=self.plugins.require(session,scope,'trilium','notes.read','notes.write')
        config=t['config']
        from .plugin_sdk import NativePluginHost
        host=NativePluginHost(self.store,resolve_secret=self.resolver,http_transport=self.plugin_http_transport)
        binding=host.bind(session,scope,plugin_id='trilium',configuration_revision=t['revision'],capabilities=['notes.read','notes.write'])
        transport=host.trilium_transport(binding,timeout=15)
        remote=TriliumConnector(config['endpoint'],config['instance_id'],config['credential_ref'],lambda _:None,timeout=15,allow_writes=True,host_request=transport.request_json)
        files=self.files_factory(h['config']['home'])
        if self.skill_routes is not None:
            from .skill_routes import routed_files
            files=routed_files(files,self.skill_routes,self.store,session,scope,h['config']['profile_id'],self.instance_id)
        sync=DocumentSync(self.store,files=files,remote=remote,instance_id=self.instance_id);out=[]
        local_files=HermesInstances(self.store).load_local_files(session,scope,instance_id=self.instance_id,files=sync.files) if self.instance_id else None
        from .memory_projection import HermesMemoryProjection
        projection=HermesMemoryProjection(self.store).project(session,scope,instance_id=self.instance_id,files=sync.files) if self.instance_id else {'state':'legacy'}
        from .profile_delivery import ProfileApply
        profile=ProfileApply(self.store,files=sync.files,remote=remote,instance_id=self.instance_id).process_one(session,scope)
        ready=self._priority(session,scope,'document',files=sync.files,profile=h['config']['profile_id'],limit=limit)
        for key in dict.fromkeys([*ready,*self._page(session,scope,'plugin_documents','document_cursor',limit)]):
            try:
                from .profile_bindings import ProfileBindings
                bridge=ProfileBindings(self.store).reconcile(session,scope,key)
                if bridge['blocked']:
                    out.append({'document_id':key,'state':bridge['state']});continue
                result=sync.enqueue(session,scope,document_id=key)
                if result['state']=='failed' and result.get('payload',{}).get('attempt_id'):
                    result=sync.reconcile(session,scope,attempt_id=result['payload']['attempt_id'])
                out.append({'document_id':key,'state':result['state']})
            except (PlatformError,ClientError) as e:
                self._retry_priority(session,scope,'document',key,e.code);out.append({'document_id':key,'error_code':e.code})
        processed=sync.process_one(session,scope)
        from .profile_bindings import ProfileBindings
        for key in self._page(session,scope,'plugin_documents','profile_return_cursor',limit):
            try:ProfileBindings(self.store).reconcile(session,scope,key)
            except (PlatformError,ClientError) as e:out.append({'document_id':key,'error_code':e.code})
        self._save(session,scope,'document_inflight',[])
        return {'checked':out,'delivery':processed['state'],'profile_delivery':profile['state'],'memory_projection':projection['state'],
                'instance_files':None if local_files is None else {'revision':local_files['revision'],
                'soul_loaded':bool(local_files['soul']),'skill_count':len(local_files['skills']),
                'tool_grant_count':len(local_files['tool_grants'])}}
    def graphs(self,session,scope,limit=5):
        instance_config=self._verify_instance(session,scope)
        active=self.plugins.require(session,scope,'trilium','notes.read','notes.write','graph.sync')
        from .trilium_connections import TriliumConnections
        from .trilium_mapping import TriliumMapping
        from .trilium_intents import TriliumWriteIntents
        from .trilium_push_queue import TriliumPushQueue
        mapping=TriliumMapping(self.store);registry=TriliumConnections(self.store);out=[]
        def policy():
            now=self.plugins.require(session,scope,'trilium','notes.read','notes.write','graph.sync')
            if now!=active:raise PlatformError('PLUGIN_VERSION_CHANGED','Plugin settings changed during execution.')
        def destination(who,where,intent,config):
            policy();expected=active['config'];values=config['values']
            if intent['instance_id']!=expected['instance_id'] or values['endpoint']!=expected['endpoint'] or values['credential_ref']!=expected['credential_ref']:
                raise PlatformError('PLUGIN_REMOTE','This delivery is outside the configured plugin destination.')
        def resolve(ref):policy();return self.resolver(ref)
        queue=TriliumPushQueue(self.store,resolver=resolve,enabled=True,host_guard=destination)
        delivered=queue.process_one(session,scope)
        ready=self._priority(session,scope,'graph',limit=limit)
        for key in dict.fromkeys([*ready,*self._page(session,scope,'trilium_sync_maps','graph_cursor',limit)]):
            try:
                current=mapping.get(session,scope,mapping_id=key)
                if current.get('sync_write_blocked'):raise PlatformError('TRILIUM_IDENTITY_REVIEW_REQUIRED','Review merged note identity before plugin synchronization.')
                config=registry.get(session,scope,instance_id=current['instance_id'])
                destination(session,scope,current,config)
                # Stable operation receipts avoid duplicate plan journals on idle polls.
                client=TriliumConnector(config['values']['endpoint'],current['instance_id'],config['values']['credential_ref'],resolve,timeout=15)
                observed=client.observe(current['note_id']);snapshot=mapping.snapshot(session,scope,current['entity_id'])
                if observed.blob_id==current['remote_revision'] and digest(snapshot['document'])==digest(current['baseline']):
                    out.append({'mapping_id':key,'state':'unchanged'});continue
                op='plugin-graph:'+digest([key,current['revision'],observed.blob_id,snapshot['version'],config['revision']])
                prepared=mapping.prepare_html(session,scope,mapping_id=key,expected_revision=current['revision'],raw_content=observed.content,remote_revision=observed.blob_id,operation_id=op)
                plan=prepared['plan'];state=plan['status']
                if state=='proposal' and plan['direction']=='pull' and not plan['push_required']:
                    policy()
                    mapping.apply_pull(session,scope,plan_id=prepared['plan_id'],expected_revision=current['revision'],expected_remote_revision=observed.blob_id,reason='Authenticated Trilium plugin observation of manual correction',operation_id='plugin-pull:'+digest(op));state='pulled'
                elif plan.get('blocker')=='REMOTE_COMPARE_AND_SET_REQUIRED' and not plan['conflicts'] and not plan['review']:
                    policy()
                    intent=TriliumWriteIntents(self.store).stage(session,scope,plan_id=prepared['plan_id'],configuration_revision=config['revision'],reason='Plugin delivers a conflict-free platform change',operation_id='plugin-intent:'+digest(op))
                    queue.enqueue(session,scope,intent_id=intent['intent_id'],operation_id='plugin-enqueue:'+digest(op));state='queued'
                elif state=='unchanged':
                    policy()
                    mapping.acknowledge(session,scope,plan_id=prepared['plan_id'],expected_revision=current['revision'],operation_id='plugin-ack:'+digest(op))
                out.append({'mapping_id':key,'state':state})
            except (PlatformError,ClientError) as e:
                self._retry_priority(session,scope,'graph',key,e.code);out.append({'mapping_id':key,'error_code':e.code})
        self._save(session,scope,'graph_inflight',[])
        return {'checked':out,'delivery':None if delivered is None else delivered['state']}
    def git(self,session,scope,limit=5):
        self.store._admin(session);self.store._authorize(session,scope,'work')
        kinds=['git.repository.read/1',*['git.publication.'+k+'/1' for k in ('prepare','push','observe')]]
        now=self.store.clock()
        job=self.store.db.execute("SELECT kind FROM jobs WHERE scope_id=? AND kind IN ("+','.join('?' for _ in kinds)+") AND ((state IN ('queued','retry_wait') AND run_after<=?) OR (state='running' AND lease_until<=?)) ORDER BY run_after,created_at,id LIMIT 1",[scope,*kinds,now,now]).fetchone()
        if job is None:return {'state':'idle'}
        from .git_repository import GitRepository
        from .git_transport import GitFetcher
        from pathlib import Path
        parent=Path(self.store.path).parent/'git-work'
        if parent.is_symlink():raise PlatformError('GIT_HOST_DIRECTORY','Git scratch must not be a symlink.')
        parent.mkdir(mode=0o700,exist_ok=True)
        if job['kind']=='git.repository.read/1':
            fetcher=self.git_fetcher_factory(parent) if self.git_fetcher_factory else GitFetcher(scratch=parent,resolver=self.git_resolver)
            result=GitRepository(self.store).process_one(session,scope,fetcher=fetcher)
        else:
            from .git_publication import GitPublication
            from .git_writer import GitWriter
            writer=self.git_writer_factory(parent) if self.git_writer_factory else GitWriter(scratch=parent,resolver=self.git_resolver)
            result=GitPublication(self.store).process_one(session,scope,kind=job['kind'].split('.')[2].split('/')[0],writer=writer)
        return {'state':result['state'],'job_id':result.get('id'),'error_code':result.get('error_code')}

    def gateway(self,session,scope,limit=5):
        if not self.gateway_enabled:return {'state':'network_disabled'}
        from .gateway import Gateway
        from .gateway_transport import MCPUpstreamClient
        factory=self.gateway_client_factory or (lambda config,**kwargs:MCPUpstreamClient(config,resolve_secret=self.gateway_resolver,timeout=self.gateway_timeout,cleanup_timeout=self.gateway_cleanup_timeout,**kwargs))
        result=Gateway(self.store).process_one(session,scope,client_factory=factory)
        return {'state':result['state'],'job_id':result.get('id'),'error_code':result.get('error_code')}

    def step(self,session,scope,*,limit=5):
        with self.store.transaction():self.store._admin(session);self.store._authorize(session,scope,'work')
        results={}
        for kind in ('documents','graphs','git','gateway'):
            try:results[kind]=getattr(self,kind)(session,scope,limit=limit)
            except (PlatformError,ClientError) as e:results[kind]={'error_code':e.code}
        self._save(session,scope,'last_step',results);return results


def main(argv=None):
    import argparse,signal,threading,sys
    from pathlib import Path
    from .core import PlatformStore
    from .worker import load_secret_map
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--skill-routes',type=Path,help='Private host allowlist of existing Hermes skill bindings moved into Magpie')
    parser.add_argument('--database',type=Path,required=True);parser.add_argument('--principal',required=True);parser.add_argument('--scope',required=True);parser.add_argument('--instance-id',help='Registered Hermes instance identity; required for instance-scoped runtime state')
    parser.add_argument('--git-secrets',type=Path,help='Explicit existing Git secret-reference file; no fallback to Trilium credentials');parser.add_argument('--trilium-secrets',type=Path);parser.add_argument('--once',action='store_true')
    parser.add_argument('--enable-gateway-network',action='store_true');parser.add_argument('--gateway-secrets',type=Path,help='Existing private MCP upstream reference map; never falls back to Trilium, Git or model credentials')
    parser.add_argument('--gateway-timeout',type=float,default=60);parser.add_argument('--gateway-cleanup-timeout',type=float,default=2)
    from .upstream_runtime import add_host_arguments,open_host_vault
    add_host_arguments(parser)
    args=parser.parse_args(argv);store=vault=None;stop=threading.Event()
    try:
        if not args.database.is_file() or args.database.is_symlink():raise ValueError()
        secrets=load_secret_map(args.trilium_secrets) if args.trilium_secrets else {};store=PlatformStore(args.database);worker=NativePluginWorker(store,resolver=lambda ref:secrets.get(ref),git_resolver=(lambda ref:load_secret_map(args.git_secrets).get(ref)) if args.git_secrets else None,gateway_enabled=args.enable_gateway_network,gateway_resolver=(lambda ref:load_secret_map(args.gateway_secrets).get(ref)) if args.gateway_secrets else None,gateway_timeout=args.gateway_timeout,gateway_cleanup_timeout=args.gateway_cleanup_timeout,instance_id=args.instance_id,skill_routes=args.skill_routes)
        if args.upstream_oauth_owner is not None and args.upstream_oauth_owner!=args.principal:raise ValueError('The native worker must use the original vault owner')
        vault,providers=open_host_vault(worker,args,resolve_secret=worker.gateway_resolver)
        if vault is not None:
            from .upstream_activation import ActivatedResolver
            worker.gateway_resolver=ActivatedResolver(vault,providers,static_fallback=worker.gateway_resolver)
        for sig in (signal.SIGINT,signal.SIGTERM):signal.signal(sig,lambda *_:stop.set())
        while not stop.is_set():
            result=worker.step(Session(args.principal),args.scope)
            if args.once:print(json.dumps(result));return 0
            stop.wait(10)
        return 0
    except (PlatformError,ClientError) as e:print(e.code,file=sys.stderr);return 1
    except Exception:print('PLUGIN_HOST_FAILED',file=sys.stderr);return 1
    finally:
        if vault is not None:vault.close()
        if store is not None:store.close()


if __name__=='__main__':raise SystemExit(main())
