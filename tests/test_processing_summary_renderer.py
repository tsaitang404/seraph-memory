"""Explicit isolated browser proof of L1 summary success and fencing feedback."""
import json,os,secrets,socket,ssl,subprocess,tempfile,threading,time,unittest
from pathlib import Path
from seraph_platform.models import ModelConfiguration
from seraph_platform.service import ToolService
from seraph_platform.web_auth import WebAccounts
from seraph_platform.web_server import website
from test_model_transport import configuration
import test_retrieval as fixtures

ROOT=Path(__file__).resolve().parents[1]
@unittest.skipUnless(os.environ.get('SERAPH_PROCESSING_SUMMARY_RENDERER')=='1','Explicit isolated processing renderer required')
class ProcessingSummaryRendererTests(unittest.TestCase):
 def test_superseded_summary_stays_unsaved_then_successful_retry_is_visible(self):
  self.exercise(queued=False)
 def test_queued_summary_shows_waiting_and_keeps_original_visible(self):
  self.exercise(queued=True)
 def test_budget_deadline_is_visible_for_real_delayed_compression(self):
  self.exercise(queued=False,budget=True)
 def test_compression_policy_form_saves_and_reloads_without_editing_l1(self):
  self.exercise(queued=True,policy=True)
 def test_adjustment_skill_template_can_be_created_and_published_in_real_ui(self):
  self.exercise(queued=True,adjustment_skill=True)
 def exercise(self,*,queued,budget=False,policy=False,adjustment_skill=False):
  h=fixtures.RetrievalTests();h.setUp();self.addCleanup(h.doCleanups);store=h.store
  if budget:store.clock=time.time
  store.set_grants(h.admin,h.agent.principal_id,h.scope,['read','write','work'])
  ModelConfiguration(store).configure(h.admin,h.scope,values=configuration(),expected_revision=0,reason='Synthetic',operation_id='renderer-model')
  service=ToolService(store,[]);original='Keep this decision. '+('Transient detail. '*8)
  key=service.caches.create(h.agent,h.scope,name='memory/WORKING.md',content=original,capacity_chars=64,auto_compress=False,operation_id='renderer-cache')['cache_id']
  if not queued:
   from test_extraction import FixtureLanguage
   service.processing.enqueue(h.agent,h.scope,cache_id=key,action='extract',expected_revision=1,expected_processing_revision=1,expected_model_revision=1,operation_id='renderer-prepare-extraction')
   service.extraction.transport=FixtureLanguage();self.assertEqual(service.extraction.run_one(h.agent,h.scope)['state'],'succeeded')
  display_content=original;not_before=None
  if budget:
   service.processing.manual_summary(h.agent,h.scope,cache_id=key,content='Keep decision.',expected_revision=1,expected_processing_revision=1,expected_model_revision=1,reason='Synthetic baseline',operation_id='renderer-budget-baseline')
   from seraph_platform.compression_policy import CompressionPolicy,DEFAULTS
   CompressionPolicy(store).configure(h.agent,h.scope,cache_id=key,values=dict(DEFAULTS,cooldown_seconds=600),expected_revision=0,reason='Synthetic delayed budget',operation_id='renderer-budget-policy')
   display_content='Keep this decision. '+'x'*(55-len('Keep this decision. '))
   service.caches.write(h.agent,h.scope,key,content=display_content,expected_revision=2,reason='Synthetic growth',operation_id='renderer-budget-growth')
   pending=service.caches.configure(h.agent,h.scope,key,capacity_chars=64,auto_compress=True,compress_at=.8,compression_mode='abstractive',expected_revision=3,reason='Synthetic enable',operation_id='renderer-budget-enable')
   not_before=service.caches.queue.get(h.agent,h.scope,pending['compression']['job_id'])['run_after'];self.assertGreater(not_before,store.clock())
  attempts=[];base=service.call
  def called(credential,name,arguments):
   if name=='cache_manual_summary':attempts.append(arguments['operation_id'])
   return base(credential,name,arguments)
  service.call=called;queue=service.processing.queue;native_current=queue._input_current
  def current(scope,kind,payload,versions):
   if not queued and kind=='memory.manual_summary' and len(attempts)==1 and store.db.execute("SELECT 1 FROM jobs WHERE scope_id=? AND kind='memory.manual_summary' AND state='running'",(scope,)).fetchone():return False
   return native_current(scope,kind,payload,versions)
  queue._input_current=current
  scratch=ROOT/'artifacts/processing-summary-renderer';scratch.mkdir(parents=True,exist_ok=True)
  with tempfile.TemporaryDirectory(dir=scratch) as directory:
   state=Path(directory);accounts=WebAccounts(state/'accounts.db');self.addCleanup(accounts.close)
   password=secrets.token_urlsafe(24);accounts.create('admin',password,principal_id=(h.admin if adjustment_skill else h.agent).principal_id,scope_ids=[h.scope])
   cert=state/'cert.pem';keyfile=state/'key.pem'
   subprocess.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-days','1','-subj','/CN=127.0.0.1','-addext','subjectAltName=IP:127.0.0.1','-keyout',str(keyfile),'-out',str(cert)],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,check=True)
   with socket.socket() as reservation:reservation.bind(('127.0.0.1',0));port=reservation.getsockname()[1]
   origin='https://127.0.0.1:'+str(port);server=website(service,accounts,origin=origin,port=port)
   tls=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);tls.load_cert_chain(cert,keyfile);server.socket=tls.wrap_socket(server.socket,server_side=True)
   thread=threading.Thread(target=server.serve_forever,kwargs={'poll_interval':.01},daemon=True);thread.start()
   try:
    config=state/'renderer.json';config.write_text(json.dumps(dict(state=str(state),origin=origin,password=password,certificate=str(cert),original=display_content,queued=queued,budget=budget,policy=policy,not_before=not_before,adjustment_skill=adjustment_skill)));config.chmod(0o600)
    env=dict(os.environ,XDG_CONFIG_HOME=str(state/'config'),XDG_DATA_HOME=str(state/'data'),XDG_CACHE_HOME=str(state/'cache'),TMPDIR=str(state));env.pop('ELECTRON_RUN_AS_NODE',None)
    run=subprocess.run(['electron45','--ozone-platform=headless','--ozone-override-screen-size=1400,1100',str(ROOT/'scripts/validate_processing_summary_renderer.cjs'),str(config)],env=env,text=True,capture_output=True,timeout=75)
    self.assertEqual(run.returncode,0,'Processing renderer failed: '+run.stderr[-1800:])
    report=json.loads((state/'report.json').read_text());self.assertTrue(all(report.values()))
    if adjustment_skill:
     from seraph_platform.skills import SkillRegistry
     release=SkillRegistry(store).get(h.admin,h.scope,'synthetic.adjust')
     self.assertEqual((release['revision'],release['state'],release['manifest']['purpose']),(2,'published','adjust'))
     self.assertEqual(attempts,[]);self.assertEqual(service.caches.get(h.agent,h.scope,key)['content'],original)
     self.assertEqual(store.db.execute("SELECT COUNT(*) FROM jobs WHERE kind='knowledge.adjust-plan'").fetchone()[0],0)
     target=os.environ.get('SERAPH_PROCESSING_SUMMARY_SCREENSHOT')
     if target:
      path=Path(target).resolve().with_suffix('.adjustment-skill.png');self.assertTrue(path.is_relative_to(ROOT/'artifacts'))
      with path.open('xb') as output:output.write((state/'adjustment-skill.png').read_bytes())
     return
    self.assertEqual(len(attempts),0 if budget or policy else 1 if queued else 2)
    if not queued and not budget:self.assertNotEqual(attempts[0],attempts[1])
    cache=service.caches.get(h.agent,h.scope,key);self.assertEqual(cache['revision'],4 if budget else 1 if queued else 2);self.assertEqual(cache['content'],display_content if budget or queued else 'Keep decision.')
    self.assertEqual(service.caches.get(h.agent,h.scope,key,cache_revision=1)['content'],original)
    jobs=[tuple(r) for r in store.db.execute("SELECT state FROM jobs WHERE kind='memory.manual_summary' ORDER BY created_at,id")]
    self.assertCountEqual(jobs,[] if policy else [('succeeded',)] if budget else [('queued',)] if queued else [('superseded',),('succeeded',)])
    self.assertEqual(store.db.execute("SELECT count(*) FROM jobs WHERE kind='knowledge.extract'").fetchone()[0],0 if policy else 2 if budget else 1)
    self.assertEqual(store.db.execute('SELECT count(*) FROM assertions').fetchone()[0],0 if queued else 1)
    if policy:
     current=service.compression_policy.get(h.agent,h.scope,cache_id=key);self.assertEqual(current['revision'],1);self.assertEqual(current['values'],dict(target_ratio=.25,cooldown_seconds=120,min_growth_chars=64))
    target=os.environ.get('SERAPH_PROCESSING_SUMMARY_SCREENSHOT')
    if target:
     path=Path(target).resolve();self.assertTrue(path.is_relative_to(ROOT/'artifacts'))
     if policy:
      with path.with_suffix('.policy.png').open('xb') as output:output.write((state/'policy.png').read_bytes())
     elif budget:
      with path.with_suffix('.budget.png').open('xb') as output:output.write((state/'budget.png').read_bytes())
     elif queued:
      with path.with_suffix('.queued.png').open('xb') as output:output.write((state/'queued.png').read_bytes())
     else:
      with path.open('xb') as output:output.write((state/'superseded.png').read_bytes())
      with path.with_suffix('.saved.png').open('xb') as output:output.write((state/'saved.png').read_bytes())
   finally:server.shutdown();thread.join(5);server.server_close()
