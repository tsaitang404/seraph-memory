"""Explicit authenticated browser proof; never accesses production or a model."""
import json,os,socket,ssl,subprocess,tempfile,threading,unittest,secrets
from pathlib import Path
from seraph_platform.service import ToolService
from seraph_platform.web_auth import WebAccounts
from seraph_platform.web_server import website
from seraph_platform import PlatformStore,Session
from seraph_platform.evidence_append_policy import EvidenceAppendPolicy
from seraph_platform.automation import AutomationPolicy

ROOT=Path(__file__).resolve().parents[1]
@unittest.skipUnless(os.environ.get('SERAPH_EVIDENCE_SETTINGS_RENDERER')=='1','Explicit isolated renderer required')
class EvidenceSettingsRendererTests(unittest.TestCase):
 def test_authenticated_save_reload_native_policy(self):
  scratch=ROOT/'artifacts/evidence-settings-renderer';scratch.mkdir(parents=True,exist_ok=True)
  with tempfile.TemporaryDirectory(dir=scratch) as directory:
   state=Path(directory);store=PlatformStore(state/'knowledge.db');self.addCleanup(store.close);owner=Session(store.bootstrap('Synthetic','Owner')['principal_id']);scope=store.create_scope(owner,'Synthetic settings');accounts=WebAccounts(state/'accounts.db');self.addCleanup(accounts.close);password=secrets.token_urlsafe(24)
   accounts.create('admin',password,principal_id=owner.principal_id,scope_ids=[scope])
   cert=state/'cert.pem';key=state/'key.pem'
   subprocess.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-days','1','-subj','/CN=127.0.0.1','-addext','subjectAltName=IP:127.0.0.1','-keyout',str(key),'-out',str(cert)],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,check=True)
   with socket.socket() as reservation:reservation.bind(('127.0.0.1',0));port=reservation.getsockname()[1]
   origin='https://127.0.0.1:'+str(port);server=website(ToolService(store,[]),accounts,origin=origin,port=port)
   context=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);context.load_cert_chain(cert,key);server.socket=context.wrap_socket(server.socket,server_side=True)
   thread=threading.Thread(target=server.serve_forever,kwargs={'poll_interval':.01},daemon=True);thread.start()
   try:
    environment=dict(os.environ,XDG_CONFIG_HOME=str(state/'config'),XDG_DATA_HOME=str(state/'data'),XDG_CACHE_HOME=str(state/'cache'),TMPDIR=str(state));environment.pop('ELECTRON_RUN_AS_NODE',None)
    config=state/'renderer.json';config.write_text(json.dumps(dict(state=str(state),origin=origin,password=password,certificate=str(cert))));config.chmod(0o600)
    result=subprocess.run(['electron45','--ozone-platform=headless','--ozone-override-screen-size=1440,1100',str(ROOT/'scripts/validate_evidence_settings_renderer.cjs'),str(config)],text=True,capture_output=True,env=environment,timeout=55)
    self.assertEqual(result.returncode,0,'Renderer acceptance failed: '+result.stderr[-1200:])
    target=os.environ.get('SERAPH_EVIDENCE_SETTINGS_SCREENSHOT')
    if target:
     target=Path(target).resolve();self.assertTrue(target.is_relative_to(ROOT/'artifacts'))
     with target.open('xb') as output:output.write((state/'settings.png').read_bytes())
   finally:server.shutdown();thread.join();server.server_close()
   policy=EvidenceAppendPolicy(store).get(owner,scope);self.assertEqual(policy['revision'],2);self.assertEqual(policy['values'],dict(enabled=False,append_at=.97,confirm_below=.7));self.assertEqual(AutomationPolicy(store).get(owner,scope)['revision'],0);self.assertEqual(store.db.execute('SELECT count(*) FROM assertions').fetchone()[0],0)
