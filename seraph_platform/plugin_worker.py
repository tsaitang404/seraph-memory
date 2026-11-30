"""Packaged native-plugin host. Explicit scope, identity, secrets and loop only."""
import json
from .core import Session,PlatformError,digest,encode
from .plugins import PluginRegistry
from .config_sync import ConfigDocuments,DocumentSync,HermesFiles
from .trilium_connector import TriliumConnector
from .client import ClientError


class NativePluginWorker:
    def __init__(self,store,*,resolver,files_factory=None):
        self.store=store;self.plugins=PluginRegistry(store);self.resolver=resolver
        self.files_factory=files_factory or self._hermes_files
    def _hermes_files(self,home):
        try:from tools.memory_tool_store import MemoryStore
        except ImportError:raise PlatformError('PLUGIN_AGENT_UNAVAILABLE','Hermes file adapter is not installed.') from None
        return HermesFiles(home,lock=MemoryStore._file_lock)
    def _state(self,scope,key,default):
        row=self.store.db.execute('SELECT value_json FROM plugin_runtime_state WHERE scope_id=? AND plugin_id=? AND key=?',(scope,'trilium',key)).fetchone()
        return default if row is None else json.loads(row[0])
    def _save(self,scope,key,value):
        with self.store.transaction():self.store.db.execute('INSERT INTO plugin_runtime_state VALUES (?,?,?,?) ON CONFLICT(scope_id,plugin_id,key) DO UPDATE SET value_json=excluded.value_json',(scope,'trilium',key,encode(value)))
    def _page(self,session,scope,table,cursor,limit):
        with self.store.transaction():
            self.store._admin(session);self.store._authorize(session,scope,'write')
            after=self._state(scope,cursor,'');rows=self.store.db.execute('SELECT id FROM '+table+' WHERE scope_id=? AND id>? ORDER BY id LIMIT ?',(scope,after,limit)).fetchall()
            self._save(scope,cursor,rows[-1]['id'] if len(rows)==limit else '')
            return [r['id'] for r in rows]
    def documents(self,session,scope,limit=5):
        h=self.plugins.require(session,scope,'hermes','files.read','files.write');t=self.plugins.require(session,scope,'trilium','notes.read','notes.write')
        config=t['config'];remote=TriliumConnector(config['endpoint'],config['instance_id'],config['credential_ref'],self.resolver,timeout=15,allow_writes=True)
        sync=DocumentSync(self.store,files=self.files_factory(h['config']['home']),remote=remote);out=[]
        for key in self._page(session,scope,'plugin_documents','document_cursor',limit):
            try:
                result=sync.enqueue(session,scope,document_id=key)
                if result['state']=='failed' and result.get('payload',{}).get('attempt_id'):
                    result=sync.reconcile(session,scope,attempt_id=result['payload']['attempt_id'])
                out.append({'document_id':key,'state':result['state']})
            except (PlatformError,ClientError) as e:out.append({'document_id':key,'error_code':e.code})
        processed=sync.process_one(session,scope)
        return {'checked':out,'delivery':processed['state']}
    def graphs(self,session,scope,limit=5):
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
        for key in self._page(session,scope,'trilium_sync_maps','graph_cursor',limit):
            try:
                current=mapping.get(session,scope,mapping_id=key);config=registry.get(session,scope,instance_id=current['instance_id'])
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
            except (PlatformError,ClientError) as e:out.append({'mapping_id':key,'error_code':e.code})
        return {'checked':out,'delivery':None if delivered is None else delivered['state']}
    def step(self,session,scope,*,limit=5):
        with self.store.transaction():self.store._admin(session);self.store._authorize(session,scope,'work')
        results={}
        for kind in ('documents','graphs'):
            try:results[kind]=getattr(self,kind)(session,scope,limit=limit)
            except (PlatformError,ClientError) as e:results[kind]={'error_code':e.code}
        self._save(scope,'last_step',results);return results


def main(argv=None):
    import argparse,signal,threading,sys
    from pathlib import Path
    from .core import PlatformStore
    from .worker import load_secret_map
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--database',type=Path,required=True);parser.add_argument('--principal',required=True);parser.add_argument('--scope',required=True)
    parser.add_argument('--trilium-secrets',type=Path,required=True);parser.add_argument('--once',action='store_true')
    args=parser.parse_args(argv);store=None;stop=threading.Event()
    try:
        if not args.database.is_file() or args.database.is_symlink():raise ValueError()
        secrets=load_secret_map(args.trilium_secrets);store=PlatformStore(args.database);worker=NativePluginWorker(store,resolver=lambda ref:secrets.get(ref))
        for sig in (signal.SIGINT,signal.SIGTERM):signal.signal(sig,lambda *_:stop.set())
        while not stop.is_set():
            result=worker.step(Session(args.principal),args.scope)
            if args.once:print(json.dumps(result));return 0
            stop.wait(10)
        return 0
    except (PlatformError,ClientError) as e:print(e.code,file=sys.stderr);return 1
    except Exception:print('PLUGIN_HOST_FAILED',file=sys.stderr);return 1
    finally:
        if store is not None:store.close()


if __name__=='__main__':raise SystemExit(main())
