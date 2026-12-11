"""Opt-in authenticated real UI for merge, paused notes, recovery and undo."""
import json,os,secrets,socket,ssl,subprocess,tempfile,threading,unittest
from pathlib import Path
from seraph_platform.service import ToolService
from seraph_platform.web_auth import WebAccounts
from seraph_platform.web_server import website
from seraph_platform.trust import EvidenceTrust
from seraph_platform.promotion import Promotion
from seraph_platform.entity_redirects import EntityRedirects
import test_entity_merge_imports as fixtures

ROOT=Path(__file__).resolve().parents[1]
@unittest.skipUnless(os.environ.get('SERAPH_ENTITY_MERGE_RENDERER')=='1','Explicit isolated identity merge renderer required')
class EntityMergeRendererTests(unittest.TestCase):
 def run_flow(self,mode):
  h=fixtures.ImportedMergeTests();h.setUp();self.addCleanup(h.doCleanups);f=h.f;store=h.store
  mappings=[h.bind_sync_note(i) for i in (0,1)]
  proof=store.record_source(f.admin,f.scope,system='manual.identity',external_id='browser-proof',content='Synthetic decision: both hosts are the same real object.\n<img src="https://invalid.example/probe" onerror="window.__unsafeMerge=true">',operation_id='browser-proof')
  EvidenceTrust(store).source_attest(f.admin,f.scope,proof['source_id'],source_revision=1,expected_attestation_revision=0,status='verified',origin_family='manual-review',origin_ref='synthetic://browser-proof',reason='Synthetic browser proof',operation_id='browser-proof-reviewed')
  def drain():
   worker=Promotion(store)
   for _ in range(50):
    if worker.run_one(f.admin,f.scope)['state']=='idle':return
   self.fail('Synthetic jobs did not drain')
  identity_fact=None;identity_before=None
  if os.environ.get('SERAPH_ENTITY_MERGE_IDENTITY_FACTS')=='1':
   from seraph_platform.identity_fact_retention import PREDICATE,checkpoint
   identity_fact=store.create_assertion(f.admin,f.scope,body=dict(kind='fact',text='Synthetic original registration equivalence',subject_id=h.ids[0],predicate=PREDICATE,object_entity_id=h.ids[1]),source_id=proof['source_id'],source_revision=1,operation_id='browser-registration-equivalence')['assertion_id']
   with store.transaction(read_only=True):identity_before=checkpoint(store,f.scope,[identity_fact])
  drain();before=h.snapshot();scratch=ROOT/'artifacts/entity-merge-renderer';scratch.mkdir(parents=True,exist_ok=True)
  with tempfile.TemporaryDirectory(dir=scratch) as directory:
   state=Path(directory);accounts=WebAccounts(state/'accounts.db');self.addCleanup(accounts.close);password=secrets.token_urlsafe(24)
   accounts.create('admin',password,principal_id=f.admin.principal_id,scope_ids=[f.scope]);service=ToolService(store,[])
   original=service.call;calls=[];lost=[]
   def called(credential,name,arguments):
    calls.append(name);value=original(credential,name,arguments)
    if name=='entity_merge_apply':
     if mode=='stale':
      row=store.get_assertion(f.admin,f.scope,h.resolve('relation',8)['targets'][0]['id']);body=dict(row['body']);body['text']='Later independent human correction'
      evidence=row['evidence'][0];store.revise_assertion(f.admin,f.scope,row['assertion_id'],body=body,source_id=evidence['source_id'],source_revision=evidence['source_revision'],expected_revision=row['revision'],reason='Synthetic later correction',operation_id='browser-later-correction')
     drain()
     if mode=='lost' and not lost:lost.append(True);raise RuntimeError('Synthetic committed response loss')
    if name=='entity_merge_compensate':drain()
    return value
   service.call=called
   cert=state/'cert.pem';key=state/'key.pem'
   subprocess.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-days','1','-subj','/CN=127.0.0.1','-addext','subjectAltName=IP:127.0.0.1','-keyout',str(key),'-out',str(cert)],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,check=True)
   with socket.socket() as reservation:reservation.bind(('127.0.0.1',0));port=reservation.getsockname()[1]
   origin='https://127.0.0.1:'+str(port);server=website(service,accounts,origin=origin,port=port)
   context=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);context.load_cert_chain(cert,key);server.socket=context.wrap_socket(server.socket,server_side=True)
   thread=threading.Thread(target=server.serve_forever,kwargs={'poll_interval':.01},daemon=True);thread.start()
   try:
    config=state/'renderer.json';config.write_text(json.dumps(dict(state=str(state),origin=origin,password=password,certificate=str(cert),proof=proof['source_id'],source=h.ids[0],target=h.ids[1],mode=mode,identityFacts=identity_fact is not None)));config.chmod(0o600)
    env=dict(os.environ,XDG_CONFIG_HOME=str(state/'config'),XDG_DATA_HOME=str(state/'data'),XDG_CACHE_HOME=str(state/'cache'),TMPDIR=str(state));env.pop('ELECTRON_RUN_AS_NODE',None)
    run=subprocess.run(['electron45','--ozone-platform=headless','--ozone-override-screen-size=1440,1100',str(ROOT/'scripts/validate_entity_merge_renderer.cjs'),str(config)],env=env,text=True,capture_output=True,timeout=70)
    self.assertEqual(run.returncode,0,'Identity merge UI failed: '+run.stderr[-1500:])
    report=json.loads((state/'report.json').read_text());self.assertTrue(report['real_authenticated_renderer']);self.assertTrue(report['history_restored_after_reload'])
    self.assertEqual(calls.count('entity_merge_apply'),1);self.assertEqual(calls.count('entity_merge_compensate'),0 if mode=='stale' else 1)
    if identity_fact:
     self.assertTrue(report['registration_equivalence_visible'])
     with store.transaction(read_only=True):self.assertEqual(identity_before,checkpoint(store,f.scope,[identity_fact]))
    self.assertEqual(before,h.snapshot());self.assertFalse(store.db.execute('PRAGMA foreign_key_check').fetchall())
    canonical=EntityRedirects(store).resolve(f.admin,f.scope,entity_id=h.ids[0])['canonical_id'];self.assertEqual(canonical,h.ids[1] if mode=='stale' else h.ids[0])
    if mode=='stale':
     self.assertTrue(report['later_correction_blocks_undo'])
     self.assertTrue(store.db.execute("SELECT 1 FROM assertion_revisions WHERE body_json LIKE '%Later independent human correction%'").fetchone())
     for sync,_,mapping in mappings:self.assertTrue(sync.get(f.admin,f.scope,mapping_id=mapping)['sync_write_blocked'])
    if mode=='lost':self.assertTrue(lost);self.assertTrue(report['read_only_recovery_without_resend'])
    for suffix in ('plan','history'):
     target=os.environ.get('SERAPH_ENTITY_MERGE_'+suffix.upper()+'_SCREENSHOT')
     if target and mode=='normal':
      path=Path(target).resolve();self.assertTrue(path.is_relative_to(ROOT/'artifacts'))
      with path.open('xb') as out:out.write((state/(suffix+'.png')).read_bytes())
   finally:server.shutdown();thread.join(5);server.server_close()
 def test_merge_paused_notes_reload_history_and_guarded_undo(self):self.run_flow('normal')
 def test_committed_response_loss_recovers_without_resend(self):self.run_flow('lost')
 def test_later_human_correction_blocks_undo(self):self.run_flow('stale')
