"""Explicit authenticated browser proof; never accesses production or a model."""
import json,os,socket,ssl,subprocess,tempfile,threading,unittest,secrets
from pathlib import Path
from seraph_platform.service import ToolService
from seraph_platform.web_auth import WebAccounts
from seraph_platform.web_server import website
import test_adjudication_consumer as fixtures
from seraph_platform.verification_consumer import AdjudicationConsumer

ROOT=Path(__file__).resolve().parents[1]
@unittest.skipUnless(os.environ.get('SERAPH_VERIFICATION_RESUME_RENDERER')=='1','Explicit isolated renderer required')
class VerificationResumeRendererTests(unittest.TestCase):
 def test_authenticated_explicit_budget_resumption(self):
  h=fixtures.AdjudicationConsumerTests();self.addCleanup(h.doCleanups);h.setUp();h.allow()
  def uncertain(*args):
   value=h.evaluator(*args);value.update(outcome='uncertain',confidence=.2);return value
  consumer=AdjudicationConsumer(h.client,uncertain)
  for _ in range(3):outcome=consumer.run_once();h.f.now+=100
  self.assertEqual(outcome['job_state'],'failed')
  before=list(h.f.store.db.iterdump())
  scratch=ROOT/'artifacts/verification-resume-renderer';scratch.mkdir(parents=True,exist_ok=True)
  with tempfile.TemporaryDirectory(dir=scratch) as directory:
   state=Path(directory);accounts=WebAccounts(state/'accounts.db');self.addCleanup(accounts.close);password=secrets.token_urlsafe(24)
   accounts.create('admin',password,principal_id=h.f.owner.principal_id,scope_ids=[h.f.scope])
   cert=state/'cert.pem';key=state/'key.pem'
   subprocess.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-days','1','-subj','/CN=127.0.0.1','-addext','subjectAltName=IP:127.0.0.1','-keyout',str(key),'-out',str(cert)],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,check=True)
   with socket.socket() as reservation:reservation.bind(('127.0.0.1',0));port=reservation.getsockname()[1]
   service=ToolService(h.f.store,[]);original=service.call;writes=[]
   def called(credential,name,arguments):
    if name=='verification_resume':
     self.assertEqual(list(h.f.store.db.iterdump()),before);writes.append(dict(arguments))
    return original(credential,name,arguments)
   service.call=called
   origin='https://127.0.0.1:'+str(port);server=website(service,accounts,origin=origin,port=port)
   context=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);context.load_cert_chain(cert,key);server.socket=context.wrap_socket(server.socket,server_side=True)
   thread=threading.Thread(target=server.serve_forever,kwargs={'poll_interval':.01},daemon=True);thread.start()
   try:
    environment=dict(os.environ,XDG_CONFIG_HOME=str(state/'config'),XDG_DATA_HOME=str(state/'data'),XDG_CACHE_HOME=str(state/'cache'),TMPDIR=str(state));environment.pop('ELECTRON_RUN_AS_NODE',None)
    config=state/'renderer.json';config.write_text(json.dumps(dict(state=str(state),origin=origin,password=password,certificate=str(cert),task_id=outcome['job_id'])));config.chmod(0o600)
    result=subprocess.run(['electron45','--ozone-platform=headless','--ozone-override-screen-size=1440,1100',str(ROOT/'scripts/validate_verification_resume_renderer.cjs'),str(config)],text=True,capture_output=True,env=environment,timeout=55)
    self.assertEqual(result.returncode,0,'Renderer acceptance failed: '+result.stderr[-1200:])
    target=os.environ.get('SERAPH_VERIFICATION_RESUME_SCREENSHOT')
    if target:
     target=Path(target).resolve();self.assertTrue(target.is_relative_to(ROOT/'artifacts'))
     with target.open('xb') as output:output.write((state/'resume.png').read_bytes())
     with target.with_name(target.stem+'-preview.png').open('xb') as output:output.write((state/'preview.png').read_bytes())
   finally:server.shutdown();thread.join();server.server_close()
   self.assertEqual(len(writes),1)
   row=h.f.store.db.execute('SELECT state,attempts,max_attempts FROM jobs WHERE id=?',(outcome['job_id'],)).fetchone()
   self.assertEqual(tuple(row),('queued',3,6));self.assertEqual(h.f.store.db.execute('SELECT count(*) FROM review_revisions').fetchone()[0],0)
   receipts=h.f.store.db.execute('SELECT result_json FROM operations WHERE principal_id=? AND operation_id=?',(h.f.owner.principal_id,writes[0]['operation_id'])).fetchall()
   self.assertEqual(len(receipts),1);self.assertEqual(json.loads(receipts[0][0])['schema'],'seraph.verification-resume/1')
