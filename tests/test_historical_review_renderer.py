"""Opt-in production UI acceptance against isolated synthetic historical data."""
import json,os,secrets,socket,ssl,subprocess,tempfile,threading,unittest
from pathlib import Path
from seraph_platform.service import ToolService
from seraph_platform.web_auth import WebAccounts
from seraph_platform.web_server import website
import test_historical_reconciliation as fixtures

ROOT=Path(__file__).resolve().parents[1]


@unittest.skipUnless(os.environ.get('SERAPH_HISTORICAL_REVIEW_RENDERER')=='1','Explicit isolated historical renderer required')
class HistoricalReviewRendererTests(unittest.TestCase):
 def test_independent_resolution_and_explicit_historical_restoration(self):
  h=fixtures.HistoricalReconciliationTests();h.setUp();self.addCleanup(h.doCleanups)
  job=h.claim();h.api.report(h.f.agent,h.f.scope,job['id'],job['fencing_token'],**h.submission(job))
  store=h.f.store;before=h.knowledge();calls=[]
  scratch=ROOT/'artifacts/historical-review-renderer';scratch.mkdir(parents=True,exist_ok=True)
  with tempfile.TemporaryDirectory(dir=scratch) as directory:
   state=Path(directory);accounts=WebAccounts(state/'accounts.db');self.addCleanup(accounts.close)
   password=secrets.token_urlsafe(24);accounts.create('admin',password,principal_id=h.f.admin.principal_id,scope_ids=[h.f.scope])
   service=ToolService(store,[]);original=service.call
   def called(credential,name,arguments):
    calls.append(name);return original(credential,name,arguments)
   service.call=called
   cert=state/'cert.pem';key=state/'key.pem'
   subprocess.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-days','1','-subj','/CN=127.0.0.1','-addext','subjectAltName=IP:127.0.0.1','-keyout',str(key),'-out',str(cert)],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,check=True)
   with socket.socket() as reservation:reservation.bind(('127.0.0.1',0));port=reservation.getsockname()[1]
   origin='https://127.0.0.1:'+str(port);server=website(service,accounts,origin=origin,port=port)
   context=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);context.load_cert_chain(cert,key);server.socket=context.wrap_socket(server.socket,server_side=True)
   thread=threading.Thread(target=server.serve_forever,kwargs={'poll_interval':.01},daemon=True);thread.start()
   try:
    config=state/'renderer.json';config.write_text(json.dumps(dict(state=str(state),origin=origin,password=password,certificate=str(cert),source=h.source)));config.chmod(0o600)
    env=dict(os.environ,XDG_CONFIG_HOME=str(state/'config'),XDG_DATA_HOME=str(state/'data'),XDG_CACHE_HOME=str(state/'cache'),TMPDIR=str(state));env.pop('ELECTRON_RUN_AS_NODE',None)
    run=subprocess.run(['electron45','--ozone-platform=headless','--ozone-override-screen-size=1440,1100',str(ROOT/'scripts/validate_historical_review_renderer.cjs'),str(config)],env=env,text=True,capture_output=True,timeout=75)
    self.assertEqual(run.returncode,0,'Historical UI failed: '+run.stderr[-1800:])
    report=json.loads((state/'report.json').read_text());self.assertTrue(report['real_authenticated_renderer']);self.assertTrue(report['reload_guards_repeat_restoration'])
    self.assertEqual(calls.count('historical_review_resolve'),1);self.assertEqual(calls.count('historical_acceptance_restore'),1)
    self.assertEqual(store.get_accepted(h.f.admin,h.f.scope,h.aid)['revision'],1)
    after=h.knowledge()
    for table in ('assertion_revisions','assertion_interpretations'):self.assertEqual(before[table],after[table])
    self.assertEqual(store.get_assertion(h.f.admin,h.f.scope,h.aid)['revision'],2)
    self.assertFalse(store.db.execute('PRAGMA foreign_key_check').fetchall())
    target=os.environ.get('SERAPH_HISTORICAL_REVIEW_SCREENSHOT')
    if target:
     path=Path(target).resolve();self.assertTrue(path.is_relative_to(ROOT/'artifacts'))
     with path.open('xb') as output:output.write((state/'history.png').read_bytes())
   finally:server.shutdown();thread.join(5);server.server_close()
