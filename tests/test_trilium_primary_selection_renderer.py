"""Authenticated production UI selecting, cancelling and reviewing synthetic notes."""
import json,os,secrets,socket,ssl,subprocess,tempfile,threading,unittest
from pathlib import Path
from seraph_platform.service import ToolService
from seraph_platform.web_auth import WebAccounts
from seraph_platform.web_server import website
from seraph_platform.plugins import PluginRegistry
from seraph_platform.trilium_sync_identity import TriliumSyncIdentity
import test_trilium_primary_role_delivery as fixtures

ROOT=Path(__file__).resolve().parents[1]
@unittest.skipUnless(os.environ.get('SERAPH_TRILIUM_PRIMARY_RENDERER')=='1','Explicit isolated primary selection renderer required')
class PrimarySelectionRendererTests(unittest.TestCase):
 def test_authenticated_choice_cancel_reselect_and_primary_review_persist(self):
  h=fixtures.PrimaryRoleDeliveryTests();self.addCleanup(h.doCleanups);h.setUp();h.h.cancel()
  before=h.secondary_rows()
  PluginRegistry(h.store).configure(h.session,h.scope,plugin_id='trilium',enabled=True,grants=['notes.read','notes.write','graph.sync'],config=dict(instance_id=h.instance,endpoint=h.remote.endpoint,credential_ref='secret://synthetic-primary'),expected_revision=0,reason='Synthetic existing plugin',operation_id='primary-renderer-plugin')
  scratch=ROOT/'artifacts/trilium-primary-renderer';scratch.mkdir(parents=True,exist_ok=True)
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
    config=state/'renderer.json';config.write_text(json.dumps(dict(state=str(state),origin=origin,password=password,certificate=str(cert),proof=h.h.h.h.f.proof['source_id'],note=h.note)));config.chmod(0o600)
    env=dict(os.environ,XDG_CONFIG_HOME=str(state/'config'),XDG_DATA_HOME=str(state/'data'),XDG_CACHE_HOME=str(state/'cache'),TMPDIR=str(state));env.pop('ELECTRON_RUN_AS_NODE',None)
    run=subprocess.run(['electron45','--ozone-platform=headless','--ozone-override-screen-size=1440,1100',str(ROOT/'scripts/validate_trilium_primary_selection_renderer.cjs'),str(config)],env=env,text=True,capture_output=True,timeout=55)
    self.assertEqual(run.returncode,0,'Primary selection UI failed: '+run.stderr[-1400:])
    report=json.loads((state/'report.json').read_text());self.assertTrue(report['selection_restored_after_reload']);self.assertTrue(report['primary_ready_after_reload'])
    self.assertEqual(h.writes,1);self.assertEqual(before,h.secondary_rows());self.assertEqual(h.h.state()['revision'],5)
    self.assertEqual(calls.count('trilium_note_selection_select'),2);self.assertEqual(calls.count('trilium_note_selection_cancel'),1)
    self.assertEqual(calls.count('trilium_identity_review_stage'),1);self.assertEqual(calls.count('trilium_identity_review_send'),1)
    self.assertTrue(TriliumSyncIdentity(h.store).get(h.session,h.scope,mapping_id=h.primary)['resume_eligible']);self.assertFalse(TriliumSyncIdentity(h.store).get(h.session,h.scope,mapping_id=h.secondary)['resume_eligible'])
    target=os.environ.get('SERAPH_TRILIUM_PRIMARY_SCREENSHOT')
    if target:
     path=Path(target).resolve();self.assertTrue(path.is_relative_to(ROOT/'artifacts'))
     with path.open('xb') as output:output.write((state/'choice.png').read_bytes())
    target=os.environ.get('SERAPH_TRILIUM_PRIMARY_CONFIRMED_SCREENSHOT')
    if target:
     path=Path(target).resolve();self.assertTrue(path.is_relative_to(ROOT/'artifacts'))
     with path.open('xb') as output:output.write((state/'confirmed.png').read_bytes())
   finally:server.shutdown();thread.join();server.server_close()
