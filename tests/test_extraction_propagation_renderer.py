"""Opt-in actual authenticated UI; synthetic local memory, no existing session."""
import json,os,secrets,socket,ssl,subprocess,tempfile,threading,unittest
from pathlib import Path
from seraph_platform.service import ToolService
from seraph_platform.web_auth import WebAccounts
from seraph_platform.web_server import website
import test_extraction_inherited_correction as fixtures

ROOT=Path(__file__).resolve().parents[1]
@unittest.skipUnless(os.environ.get('SERAPH_EVIDENCE_PROPAGATION_RENDERER')=='1','Explicit isolated evidence renderer required')
class ExtractionPropagationRendererTests(unittest.TestCase):
 def test_original_proposal_to_complete_withdrawal_preserves_decision(self):
  t=fixtures.InheritedLinkCorrectionTests();t.setUp();self.addCleanup(t.doCleanups);t.inherit();f=t.f;claim_id=t.target['assertion_id']
  original_decision=f.extraction._decision(f.scope,t.job['id'],0)
  f.store.accept(f.admin,f.scope,claim_id,assertion_revision=2,expected_assertion_revision=2,expected_acceptance_revision=0,reason='Synthetic accepted current',operation_id='proposal-browser-accept')
  scratch=ROOT/'artifacts/extraction-propagation-renderer';scratch.mkdir(parents=True,exist_ok=True)
  with tempfile.TemporaryDirectory(dir=scratch) as directory:
   state=Path(directory);accounts=WebAccounts(state/'accounts.db');self.addCleanup(accounts.close);password=secrets.token_urlsafe(24)
   accounts.create('admin',password,principal_id=f.admin.principal_id,scope_ids=[f.scope])
   service=ToolService(f.store,[]);original=service.call;calls=[]
   def called(credential,name,arguments):calls.append(name);return original(credential,name,arguments)
   service.call=called
   cert=state/'cert.pem';key=state/'key.pem'
   subprocess.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-days','1','-subj','/CN=127.0.0.1','-addext','subjectAltName=IP:127.0.0.1','-keyout',str(key),'-out',str(cert)],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,check=True)
   with socket.socket() as reservation:reservation.bind(('127.0.0.1',0));port=reservation.getsockname()[1]
   origin='https://127.0.0.1:'+str(port);server=website(service,accounts,origin=origin,port=port)
   context=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);context.load_cert_chain(cert,key);server.socket=context.wrap_socket(server.socket,server_side=True)
   thread=threading.Thread(target=server.serve_forever,kwargs={'poll_interval':.01},daemon=True);thread.start()
   try:
    config=state/'renderer.json';config.write_text(json.dumps(dict(state=str(state),origin=origin,password=password,certificate=str(cert),assertion_id=claim_id)));config.chmod(0o600)
    env=dict(os.environ,XDG_CONFIG_HOME=str(state/'config'),XDG_DATA_HOME=str(state/'data'),XDG_CACHE_HOME=str(state/'cache'),TMPDIR=str(state));env.pop('ELECTRON_RUN_AS_NODE',None)
    run=subprocess.run(['electron45','--ozone-platform=headless','--ozone-override-screen-size=1440,1100',str(ROOT/'scripts/validate_extraction_propagation_renderer.cjs'),str(config)],env=env,text=True,capture_output=True,timeout=55)
    self.assertEqual(run.returncode,0,'Evidence page verification failed: '+run.stderr[-1600:])
    report=json.loads((state/'report.json').read_text());self.assertTrue(report['linked_proposal_handoff']);self.assertTrue(report['old_decision_preserved']);self.assertTrue(report['explicit_reopen_confirmed']);self.assertTrue(report['new_reviewed_link_confirmed']);self.assertTrue(report['reload_preserves_hold']);self.assertTrue(report['real_renderer'])
    self.assertEqual(calls.count('evidence_propagation_apply'),1);self.assertEqual(calls.count('evidence_propagation_preview'),1)
    self.assertEqual(f.store.db.execute('SELECT count(*) FROM evidence_contribution_withdrawals').fetchone()[0],1)
    self.assertEqual(f.store.db.execute('SELECT count(*) FROM assertion_evidence WHERE assertion_id=?',(claim_id,)).fetchone()[0],4)
    self.assertEqual(f.store.db.execute('SELECT status FROM acceptances WHERE assertion_id=?',(claim_id,)).fetchone()[0],'disputed')
    old=dict(f.store.db.execute('SELECT * FROM extraction_review_resolutions WHERE scope_id=? AND job_id=? AND ordinal=0',(f.scope,t.job['id'])).fetchone());old['revision']=1
    self.assertEqual(old,original_decision);self.assertEqual(f.extraction._decision(f.scope,t.job['id'],0)['revision'],3);self.assertEqual(f.transport.calls,1)
    self.assertEqual(calls.count('extraction_review_reopen'),1);self.assertEqual(calls.count('extraction_review_resolve'),1)
    from seraph_platform.review import KnowledgeReview
    current_review=KnowledgeReview(f.store).get(f.admin,f.scope,claim_id,assertion_revision=2);self.assertEqual(current_review['status'],'needs_review');self.assertIsNone(current_review['confidence'])
    target=os.environ.get('SERAPH_EXTRACTION_PROPAGATION_SCREENSHOT')
    if target:
     target=Path(target).resolve();self.assertTrue(target.is_relative_to(ROOT/'artifacts'))
     with target.open('xb') as output:output.write((state/'receipt.png').read_bytes())
    target=os.environ.get('SERAPH_EXTRACTION_REVIEWED_SCREENSHOT')
    if target:
     target=Path(target).resolve();self.assertTrue(target.is_relative_to(ROOT/'artifacts'))
     with target.open('xb') as output:output.write((state/'reviewed.png').read_bytes())
   finally:server.shutdown();thread.join();server.server_close()
