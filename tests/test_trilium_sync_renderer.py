"""Actual local login/page/CAS workflow, no existing accounts or notes."""
import json,os,secrets,socket,ssl,subprocess,tempfile,threading,unittest
from pathlib import Path
from seraph_platform.service import ToolService
from seraph_platform.web_auth import WebAccounts
from seraph_platform.web_server import website
from seraph_platform.plugins import PluginRegistry
import test_trilium_identity_delivery as fixtures

ROOT=Path(__file__).resolve().parents[1]
@unittest.skipUnless(os.environ.get('SERAPH_TRILIUM_SYNC_RENDERER')=='1','Explicit isolated sync renderer required')
class SyncRendererTests(unittest.TestCase):
 def test_authenticated_existing_note_identity_review_and_reload(self):
  h=fixtures.IdentityDeliveryTests();self.addCleanup(h.doCleanups);h.setUp()
  h.h.api.cancel(h.session,h.scope,review_id=h.staged['review_id'],expected_content_digest=h.staged['content_digest'],
   reason='Synthetic browser starts with no active review',operation_id='cancel-renderer-initial-stage')
  PluginRegistry(h.store).configure(h.session,h.scope,plugin_id='trilium',enabled=True,
   grants=['notes.read','notes.write','graph.sync'],config=dict(instance_id='merge-import',endpoint=h.remote.endpoint,
   credential_ref='secret://synthetic-loopback-only'),expected_revision=0,reason='Synthetic existing graph contribution',operation_id='renderer-plugin')
  scratch=ROOT/'artifacts/trilium-sync-renderer';scratch.mkdir(parents=True,exist_ok=True)
  with tempfile.TemporaryDirectory(dir=scratch) as directory:
   state=Path(directory);accounts=WebAccounts(state/'accounts.db');self.addCleanup(accounts.close);password=secrets.token_urlsafe(24)
   accounts.create('admin',password,principal_id=h.session.principal_id,scope_ids=[h.scope])
   service=ToolService(h.store,[],trilium_resolver=lambda _:h.remote.token,trilium_read_enabled=True,trilium_write_enabled=True)
   original=service.call;calls=[]
   def called(credential,name,arguments):calls.append(name);return original(credential,name,arguments)
   service.call=called
   cert=state/'cert.pem';key=state/'key.pem'
   subprocess.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-days','1','-subj','/CN=127.0.0.1','-addext','subjectAltName=IP:127.0.0.1','-keyout',str(key),'-out',str(cert)],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,check=True)
   with socket.socket() as reservation:reservation.bind(('127.0.0.1',0));port=reservation.getsockname()[1]
   origin='https://127.0.0.1:'+str(port);server=website(service,accounts,origin=origin,port=port)
   context=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);context.load_cert_chain(cert,key);server.socket=context.wrap_socket(server.socket,server_side=True)
   thread=threading.Thread(target=server.serve_forever,kwargs={'poll_interval':.01},daemon=True);thread.start()
   try:
    config=state/'renderer.json';config.write_text(json.dumps(dict(state=str(state),origin=origin,password=password,certificate=str(cert),proof=h.merged.proof['source_id'])));config.chmod(0o600)
    env=dict(os.environ,XDG_CONFIG_HOME=str(state/'config'),XDG_DATA_HOME=str(state/'data'),XDG_CACHE_HOME=str(state/'cache'),TMPDIR=str(state));env.pop('ELECTRON_RUN_AS_NODE',None)
    run=subprocess.run(['electron45','--ozone-platform=headless','--ozone-override-screen-size=1440,1100',str(ROOT/'scripts/validate_trilium_sync_renderer.cjs'),str(config)],env=env,text=True,capture_output=True,timeout=55)
    self.assertEqual(run.returncode,0,'Sync page verification failed: '+run.stderr[-1200:])
    report=json.loads((state/'report.json').read_text());self.assertTrue(report['admission_restored_after_reload'])
    self.assertTrue(report['graph_contribution_navigation']);self.assertTrue(report['detached_graph_action_inert'])
    self.assertTrue(report['disabled_plugin_entry_removed']);self.assertTrue(report['existing_graph_preserved'])
    plugin=PluginRegistry(h.store).get(h.session,h.scope,plugin_id='trilium')
    self.assertFalse(plugin['enabled']);self.assertEqual(set(plugin['grants']),{'notes.read','notes.write','graph.sync'})
    self.assertGreaterEqual(calls.count('trilium_identity_review_sources'),1)
    self.assertEqual(calls.count('trilium_identity_review_stage'),1);self.assertEqual(calls.count('trilium_identity_review_send'),1)
    self.assertEqual(calls.count('trilium_sync_pause_set'),2)
    from seraph_platform.trilium_sync_pause import TriliumSyncPause
    paused=TriliumSyncPause(h.store).get(h.session,h.scope,mapping_id=h.mapping);self.assertFalse(paused['paused']);self.assertEqual(paused['revision'],2)
    self.assertEqual(h.changed,1);self.assertEqual(h.store.db.execute('SELECT COUNT(*) FROM trilium_sync_maps').fetchone()[0],1)
    self.assertEqual(h.store.db.execute('SELECT entity_id,revision FROM trilium_sync_maps WHERE id=?',(h.mapping,)).fetchone()[:],(h.merged.ids[1],2))
    target=os.environ.get('SERAPH_TRILIUM_SYNC_SCREENSHOT')
    if target:
     target=Path(target).resolve();self.assertTrue(target.is_relative_to(ROOT/'artifacts'))
     with target.open('xb') as output:output.write((state/'sync.png').read_bytes())
    target=os.environ.get('SERAPH_TRILIUM_TOOLBAR_SCREENSHOT')
    if target:
     target=Path(target).resolve();self.assertTrue(target.is_relative_to(ROOT/'artifacts'))
     with target.open('xb') as output:output.write((state/'toolbar.png').read_bytes())
   finally:server.shutdown();thread.join();server.server_close()
