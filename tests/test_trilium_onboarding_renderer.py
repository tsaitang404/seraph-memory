"""Authenticated real renderer: adopt, bind an existing template, recover lost CAS."""
import json,os,secrets,socket,ssl,subprocess,tempfile,threading,unittest
from pathlib import Path
from unittest.mock import patch
from contextlib import nullcontext
from seraph_platform.service import ToolService
from seraph_platform.web_auth import WebAccounts
from seraph_platform.web_server import website
from seraph_platform.plugins import PluginRegistry
from seraph_platform.trilium_mapping import TriliumMapping
from seraph_platform.trilium_connector import TriliumConnector
from seraph_platform.trilium_html import compose,decode
import test_trilium_adoption as fixtures

ROOT=Path(__file__).resolve().parents[1]
@unittest.skipUnless(os.environ.get('SERAPH_TRILIUM_ONBOARDING_RENDERER')=='1','Explicit isolated onboarding renderer required')
class OnboardingRendererTests(unittest.TestCase):
 def test_first_adoption_cancel_reload_and_explicit_delivery(self):self.run_case('adopt')
 def test_existing_managed_note_binds_without_remote_write(self):self.run_case('managed')
 def test_unknown_delivery_recovers_by_observation_without_resend(self):self.run_case('unknown')
 def run_case(self,mode):
  h=fixtures.AdoptionTests();self.addCleanup(h.doCleanups);h.setUp()
  h.raw+='<script>window.__noteInjected=1</script>';h.remote.reply['content']=h.raw
  if mode=='managed':h.remote.reply['content']=compose(TriliumMapping(h.store).snapshot(h.session,h.scope,h.entity)['document'],manual_html=h.raw)
  original_content=h.remote.reply['content']
  PluginRegistry(h.store).configure(h.session,h.scope,plugin_id='trilium',enabled=True,grants=['notes.read','notes.write','graph.sync'],config=dict(instance_id='fixture',endpoint=h.remote.endpoint,credential_ref='secret://fixture'),expected_revision=0,reason='Synthetic existing destination',operation_id='onboarding-renderer-plugin')
  scratch=ROOT/'artifacts/trilium-onboarding-renderer';scratch.mkdir(parents=True,exist_ok=True)
  with tempfile.TemporaryDirectory(dir=scratch) as directory:
   state=Path(directory);accounts=WebAccounts(state/'accounts.db');self.addCleanup(accounts.close);password=secrets.token_urlsafe(24)
   accounts.create('admin',password,principal_id=h.session.principal_id,scope_ids=[h.scope])
   service=ToolService(h.store,[],trilium_resolver=lambda _:h.remote.token,trilium_read_enabled=True,trilium_write_enabled=True)
   original=service.call;calls=[];faults=[]
   def called(credential,name,arguments):
    calls.append(name)
    try:return original(credential,name,arguments)
    except RuntimeError:faults.append(name);raise
   service.call=called
   cert=state/'cert.pem';key=state/'key.pem'
   subprocess.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-days','1','-subj','/CN=127.0.0.1','-addext','subjectAltName=IP:127.0.0.1','-keyout',str(key),'-out',str(cert)],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,check=True)
   with socket.socket() as reservation:reservation.bind(('127.0.0.1',0));port=reservation.getsockname()[1]
   origin='https://127.0.0.1:'+str(port);server=website(service,accounts,origin=origin,port=port)
   context=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);context.load_cert_chain(cert,key);server.socket=context.wrap_socket(server.socket,server_side=True)
   thread=threading.Thread(target=server.serve_forever,kwargs={'poll_interval':.01},daemon=True);thread.start()
   native=TriliumConnector.compare_replace
   def interrupted(client,**kwargs):native(client,**kwargs);raise RuntimeError('Synthetic crash after successful CAS')
   try:
    config=state/'renderer.json';config.write_text(json.dumps(dict(state=str(state),origin=origin,password=password,certificate=str(cert),mode=mode)));config.chmod(0o600)
    env=dict(os.environ,XDG_CONFIG_HOME=str(state/'config'),XDG_DATA_HOME=str(state/'data'),XDG_CACHE_HOME=str(state/'cache'),TMPDIR=str(state));env.pop('ELECTRON_RUN_AS_NODE',None)
    with (patch.object(TriliumConnector,'compare_replace',interrupted) if mode=='unknown' else nullcontext()):
     run=subprocess.run(['electron45','--ozone-platform=headless','--ozone-override-screen-size=1440,1100',str(ROOT/'scripts/validate_trilium_onboarding_renderer.cjs'),str(config)],env=env,text=True,capture_output=True,timeout=55)
    self.assertEqual(run.returncode,0,'Onboarding UI '+mode+' failed: '+run.stderr[-1600:])
    report=json.loads((state/'report.json').read_text());self.assertTrue(report['ready_after_reload'])
    self.assertEqual(h.store.db.execute('SELECT count(*) FROM trilium_sync_maps').fetchone()[0],1)
    self.assertEqual(h.changed,0 if mode=='managed' else 1);self.assertTrue(decode(h.remote.reply['content']).manual_html.endswith(h.raw))
    self.assertEqual(faults,['trilium_adoption_send'] if mode=='unknown' else [])
    if mode=='managed':
     self.assertEqual(original_content,h.remote.reply['content']);self.assertEqual(calls.count('trilium_note_bind_observed'),1);self.assertEqual(calls.count('trilium_adoption_stage'),0)
    else:
     self.assertEqual(calls.count('trilium_adoption_stage'),2 if mode=='adopt' else 1);self.assertEqual(calls.count('trilium_adoption_send'),1)
     self.assertEqual(calls.count('trilium_adoption_confirm'),1 if mode=='unknown' else 0)
     self.assertEqual(calls.count('trilium_adoption_cancel'),1 if mode=='adopt' else 0)
    target=os.environ.get('SERAPH_TRILIUM_ONBOARDING_SCREENSHOT_PREFIX')
    if target:
     prefix=Path(target).resolve();self.assertTrue(prefix.is_relative_to(ROOT/'artifacts'))
     for name in ('plan','ready'):
      source=state/(name+'.png')
      if source.exists():
       with Path(str(prefix)+'-'+mode+'-'+name+'.png').open('xb') as output:output.write(source.read_bytes())
   finally:server.shutdown();thread.join();server.server_close()
