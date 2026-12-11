"""Explicit authenticated browser proof; never accesses production or a model."""
import json,os,socket,ssl,subprocess,tempfile,threading,unittest,secrets
from pathlib import Path
from seraph_platform.service import ToolService
from seraph_platform.web_auth import WebAccounts
from seraph_platform.web_server import website
from seraph_platform import PlatformStore,Session
from seraph_platform.evidence_append_policy import EvidenceAppendPolicy
from seraph_platform.automation import AutomationPolicy
import test_evidence_source_reviews as fixtures
from seraph_platform.review import KnowledgeReview

ROOT=Path(__file__).resolve().parents[1]
@unittest.skipUnless(os.environ.get('SERAPH_SOURCE_ADJUDICATION_RENDERER')=='1','Explicit isolated renderer required')
class SourceAdjudicationRendererTests(unittest.TestCase):
 def test_authenticated_distinct_decision_approval_and_append(self):
  self.run_browser(lifecycle=False)
 def test_authenticated_cancellation_refresh_and_reevaluation(self):
  self.run_browser(lifecycle=True)
 def test_authenticated_consumed_compensation_and_refresh_recovery(self):
  self.run_browser(lifecycle=False,compensation=True)
 def run_browser(self,*,lifecycle,compensation=False):
  h=fixtures.SourceReviewTests();self.addCleanup(h.doCleanups);h.setUp();store=h.store;owner=h.admin;scope=h.scope;entry=h.h.get();lease=h.claim();h.report(lease,verdict='contradicts',quotes=['The host state is ready.']);before=h.business()
  scratch=ROOT/'artifacts/source-adjudication-renderer';scratch.mkdir(parents=True,exist_ok=True)
  with tempfile.TemporaryDirectory(dir=scratch) as directory:
   state=Path(directory);accounts=WebAccounts(state/'accounts.db');self.addCleanup(accounts.close);password=secrets.token_urlsafe(24)
   accounts.create('admin',password,principal_id=owner.principal_id,scope_ids=[scope])
   cert=state/'cert.pem';key=state/'key.pem'
   subprocess.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-days','1','-subj','/CN=127.0.0.1','-addext','subjectAltName=IP:127.0.0.1','-keyout',str(key),'-out',str(cert)],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,check=True)
   with socket.socket() as reservation:reservation.bind(('127.0.0.1',0));port=reservation.getsockname()[1]
   origin='https://127.0.0.1:'+str(port);server=website(ToolService(store,[]),accounts,origin=origin,port=port)
   context=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);context.load_cert_chain(cert,key);server.socket=context.wrap_socket(server.socket,server_side=True)
   thread=threading.Thread(target=server.serve_forever,kwargs={'poll_interval':.01},daemon=True);thread.start()
   try:
    environment=dict(os.environ,XDG_CONFIG_HOME=str(state/'config'),XDG_DATA_HOME=str(state/'data'),XDG_CACHE_HOME=str(state/'cache'),TMPDIR=str(state));environment.pop('ELECTRON_RUN_AS_NODE',None)
    config=state/'renderer.json';config.write_text(json.dumps(dict(state=str(state),origin=origin,password=password,certificate=str(cert),source_id=entry['source_id'],lifecycle=lifecycle,compensation=compensation)));config.chmod(0o600)
    result=subprocess.run(['electron45','--ozone-platform=headless','--ozone-override-screen-size=1440,1100',str(ROOT/'scripts/validate_source_adjudication_renderer.cjs'),str(config)],text=True,capture_output=True,env=environment,timeout=55)
    self.assertEqual(result.returncode,0,'Renderer acceptance failed: '+result.stderr[-1200:])
    screenshots=[('SERAPH_SOURCE_LIFECYCLE_REQUEST_SCREENSHOT','source-lifecycle-request.png'),('SERAPH_SOURCE_LIFECYCLE_HISTORY_SCREENSHOT','source-lifecycle-history.png')] if lifecycle else [('SERAPH_SOURCE_ADJUDICATION_SCREENSHOT','source-decision.png'),('SERAPH_SOURCE_ADJUDICATION_FORM_SCREENSHOT','source-decision-form.png')]
    if compensation:screenshots=[('SERAPH_SOURCE_COMPENSATION_PREVIEW_SCREENSHOT','source-compensation-preview.png'),('SERAPH_SOURCE_COMPENSATION_RECOVERED_SCREENSHOT','source-compensation-recovered.png')]
    for variable,filename in screenshots:
     target=os.environ.get(variable)
     if target:
      target=Path(target).resolve();self.assertTrue(target.is_relative_to(ROOT/'artifacts'))
      with target.open('xb') as output:output.write((state/filename).read_bytes())
   finally:server.shutdown();thread.join();server.server_close()
   after=h.business()
   if compensation:
    from seraph_platform.source_compensation_execution import SourceCompensationExecution
    from seraph_platform.source_review_adjudication import SourceAdjudication
    saved=SourceCompensationExecution(store).get(owner,scope,source_review_job_id=lease['job_id']);self.assertTrue(saved['receipt']['root_withdrawn']);self.assertFalse(saved['current_state_checked']);self.assertEqual(h.h.get()['state'],'held');self.assertFalse(SourceAdjudication(store).get(owner,scope,source_review_job_id=lease['job_id'])['eligible_for_preparation']);self.assertEqual(before['assertion_revisions'],after['assertion_revisions']);self.assertNotIn(entry['source_id'],[e['source_id'] for e in store.get_assertion(owner,scope,entry['assertion_id'],entry['assertion_revision'])['evidence']]);self.assertTrue(store.db.execute('SELECT 1 FROM assertion_evidence WHERE scope_id=? AND assertion_id=? AND assertion_revision=? AND source_id=?',(scope,entry['assertion_id'],entry['assertion_revision'],entry['source_id'])).fetchone())
   else:
    self.assertEqual(before['review_revisions'],after['review_revisions']);self.assertEqual(before['acceptances'],after['acceptances']);self.assertEqual(h.h.get()['state'],'pending_evidence' if lifecycle else 'active_support')
   if lifecycle:
    from seraph_platform.source_review_history import SourceReviewHistory
    from seraph_platform.source_review_adjudication import SourceAdjudication
    history=SourceReviewHistory(store).list(owner,scope,extension_id=h.key);self.assertFalse(history['has_more']);self.assertEqual(len(history['items']),2);self.assertEqual(history['items'][1]['state'],'queued');self.assertFalse(SourceAdjudication(store).get(owner,scope,source_review_job_id=history['items'][0]['job_id'])['eligible_for_preparation']);self.assertEqual(before,h.business())
