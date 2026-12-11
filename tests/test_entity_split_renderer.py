"""Explicit real browser acceptance of the production split UI, synthetic data."""
import json,os,secrets,socket,ssl,subprocess,tempfile,threading,unittest
from pathlib import Path
from seraph_platform.service import ToolService
from seraph_platform.web_auth import WebAccounts
from seraph_platform.web_server import website
from seraph_platform.trust import EvidenceTrust
import test_entity_split_core as fixtures

ROOT=Path(__file__).resolve().parents[1]


@unittest.skipUnless(os.environ.get('SERAPH_ENTITY_SPLIT_RENDERER')=='1','Explicit isolated split renderer required')
class EntitySplitRendererTests(unittest.TestCase):
 def run_flow(self,mode):
  reviewed=None;separated=None;mapped=None
  if mode in ('separated','same-literal'):
   from test_split_separated_endpoints import SeparatedSplitEndpointTests
   separated=SeparatedSplitEndpointTests();self.addCleanup(separated.doCleanups);separated.setUp()
   if mode=='same-literal': separated.same_literal()
   reviewed=separated.r;reviewed.prepare();h=reviewed.h.h
  elif mode in ('reviewed','reviewed-lost'):
   from test_split_reviewed_endpoints import ReviewedSplitEndpointTests
   reviewed=ReviewedSplitEndpointTests();self.addCleanup(reviewed.doCleanups);reviewed.setUp();reviewed.prepare();h=reviewed.h.h
  elif mode in ('mapped','mapped-lost','mapped-reviewed'):
   from test_split_mapped_notes import SplitMappedNoteTests
   from types import SimpleNamespace
   mapped=SplitMappedNoteTests();self.addCleanup(mapped.doCleanups);mapped.setUp();mapped.h.bind_sync_note(1);mapped_before=mapped.originals()
   if mode=='mapped-reviewed':mapped.prepare_fixed()
   h=SimpleNamespace(f=mapped.f,store=mapped.store,h=SimpleNamespace(ids=mapped.h.ids,claim={'assertion_id':mapped.routes[0]['assertion_id']}),reviews=mapped.reviews,drain=mapped.drain)
  else:
   h=fixtures.SplitCoreTests();h.setUp();self.addCleanup(h.doCleanups)
  f=h.f;store=h.store
  bad=store.record_source(f.admin,f.scope,system='manual.split',external_id='browser-inert',content='<img src="https://invalid.example/unsafe-split" onerror="window.__unsafeSplit=true">',operation_id='browser-inert')
  EvidenceTrust(store).source_attest(f.admin,f.scope,bad['source_id'],source_revision=1,expected_attestation_revision=0,status='verified',origin_family='manual',origin_ref='synthetic://inert',reason='Synthetic display only',operation_id='browser-inert-reviewed')
  store.create_entity(f.admin,f.scope,namespace='split-ui',external_key='inert',type_key='host',name='<img src=unsafe-split>',operation_id='browser-inert-entity')
  h.drain();acceptances=[tuple(r) for r in store.db.execute('SELECT * FROM acceptances')];keys=[tuple(r) for r in store.db.execute('SELECT * FROM entity_keys')]
  scratch=ROOT/'artifacts/entity-split-renderer';scratch.mkdir(parents=True,exist_ok=True)
  with tempfile.TemporaryDirectory(dir=scratch) as directory:
   state=Path(directory);accounts=WebAccounts(state/'accounts.db');self.addCleanup(accounts.close);password=secrets.token_urlsafe(24)
   accounts.create('admin',password,principal_id=f.admin.principal_id,scope_ids=[f.scope]);service=ToolService(store,[])
   original=service.call;calls=[];lost=[]
   def called(credential,name,arguments):
    calls.append(name);value=original(credential,name,arguments)
    if name=='entity_split_apply':
     if mode=='stale':
      row=store.get_assertion(f.admin,f.scope,h.h.claim['assertion_id']);body=dict(row['body']);body['text']='Later split correction must remain'
      evidence=row['evidence'][0];store.revise_assertion(f.admin,f.scope,row['assertion_id'],body=body,source_id=evidence['source_id'],source_revision=evidence['source_revision'],expected_revision=row['revision'],reason='Synthetic later correction',operation_id='browser-later-correction')
     if mode in ('lost','reviewed-lost','mapped-lost') and not lost:lost.append(True);raise RuntimeError('Synthetic committed response loss')
    return value
   service.call=called
   cert=state/'cert.pem';key=state/'key.pem'
   subprocess.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-days','1','-subj','/CN=127.0.0.1','-addext','subjectAltName=IP:127.0.0.1','-keyout',str(key),'-out',str(cert)],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,check=True)
   with socket.socket() as reservation:reservation.bind(('127.0.0.1',0));port=reservation.getsockname()[1]
   origin='https://127.0.0.1:'+str(port);server=website(service,accounts,origin=origin,port=port)
   context=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);context.load_cert_chain(cert,key);server.socket=context.wrap_socket(server.socket,server_side=True)
   thread=threading.Thread(target=server.serve_forever,kwargs={'poll_interval':.01},daemon=True);thread.start()
   try:
    config=state/'renderer.json';config.write_text(json.dumps(dict(state=str(state),origin=origin,password=password,certificate=str(cert),source=h.h.ids[0],target=h.h.ids[1],proof=h.reviews[0]['decision_source_id'],bad_proof=bad['source_id'],mode=mode,sourceName=store.get_entity(f.admin,f.scope,h.h.ids[0])['name'],**({} if reviewed is None else dict(routes=reviewed.h.routes,endpoint_reviews=reviewed.refs,support_reviews=reviewed.h.reviews,targets=reviewed.h.h.targets)),**({} if mapped is None else dict(routes=mapped.routes,support_reviews=mapped.reviews,targets=mapped.args()['targets'],preserve_notes=True,**({} if not getattr(mapped,'endpoint_reviews',None) else dict(endpoint_reviews=mapped.endpoint_reviews)))))));config.chmod(0o600)
    env=dict(os.environ,XDG_CONFIG_HOME=str(state/'config'),XDG_DATA_HOME=str(state/'data'),XDG_CACHE_HOME=str(state/'cache'),TMPDIR=str(state));env.pop('ELECTRON_RUN_AS_NODE',None)
    run=subprocess.run(['electron45','--ozone-platform=headless','--ozone-override-screen-size=1440,1100',str(ROOT/'scripts/validate_entity_split_renderer.cjs'),str(config)],env=env,text=True,capture_output=True,timeout=75)
    self.assertEqual(run.returncode,0,'Split UI failed: '+run.stderr[-1800:])
    report=json.loads((state/'report.json').read_text());self.assertTrue(report['real_authenticated_renderer']);self.assertTrue(report['history_restored_after_reload']);self.assertTrue(report['graph_and_entity_entrypoints'])
    self.assertEqual(calls.count('entity_split_apply'),1);self.assertEqual(calls.count('entity_split_compensate'),0 if mode=='stale' else 1)
    self.assertEqual(acceptances,[tuple(r) for r in store.db.execute('SELECT * FROM acceptances')]);self.assertEqual(keys,[tuple(r) for r in store.db.execute('SELECT * FROM entity_keys')]);self.assertFalse(store.db.execute('PRAGMA foreign_key_check').fetchall())
    current=store.get_assertion(f.admin,f.scope,h.h.claim['assertion_id']);self.assertEqual(current['revision'],3)
    self.assertEqual(current['body']['subject_id'],h.h.ids[1] if mode=='stale' else h.h.ids[0])
    if mode=='stale':self.assertEqual(current['body']['text'],'Later split correction must remain')
    if mode in ('lost','reviewed-lost','mapped-lost'):self.assertTrue(lost);self.assertTrue(report['read_only_recovery_without_resend'])
    if mapped is not None:
     self.assertEqual(mapped_before,mapped.originals())
     maps=store.db.execute('SELECT id FROM trilium_sync_maps WHERE scope_id=?',(f.scope,)).fetchall();self.assertEqual(len(maps),2)
     for row in maps:self.assertTrue(mapped.state(row['id'])['paused']);self.assertEqual(mapped.state(row['id'])['revision'],1)
     if mode=='mapped-reviewed':
      from seraph_platform.interpretation_decision import inspect
      self.assertTrue(inspect(store,f.admin,f.scope,mapped.routes[0]['assertion_id'],2)['native_binding_verified'])
     target=os.environ.get('SERAPH_MAPPED_SPLIT_SCREENSHOT')
     if target and mode=='mapped':
      path=Path(target).resolve();self.assertTrue(path.is_relative_to(ROOT/'artifacts'))
      with path.open('xb') as out:out.write((state/'plan.png').read_bytes())
    if reviewed is not None:
     from seraph_platform.interpretation_decision import inspect
     self.assertTrue(report['fixed_endpoint_review'])
     self.assertTrue(inspect(store,f.admin,f.scope,reviewed.h.aid,3)['native_binding_verified'])
     self.assertEqual(reviewed.h.meaning(4)['endpoints'],reviewed.h.meaning(2)['endpoints'])
     if separated is not None:
      self.assertTrue(inspect(store,f.admin,f.scope,separated.aid,2)['native_binding_verified'])
      self.assertEqual(separated.meaning(3)['endpoints'],separated.meaning(1)['endpoints'])
      if mode=='same-literal':
       first=store.get_assertion(f.admin,f.scope,separated.aid,1)['body'];second=store.get_assertion(f.admin,f.scope,separated.aid,2)['body'];self.assertEqual(first,second)
       self.assertFalse(separated.meaning(2)['endpoints']['subject_id']['pinned'])
     target=os.environ.get('SERAPH_REVIEWED_SPLIT_SCREENSHOT')
     if target and mode=='reviewed':
      path=Path(target).resolve();self.assertTrue(path.is_relative_to(ROOT/'artifacts'))
      with path.open('xb') as out:out.write((state/'fixed-review.png').read_bytes())
    for suffix in ('plan','history'):
     target=os.environ.get('SERAPH_ENTITY_SPLIT_'+suffix.upper()+'_SCREENSHOT')
     if target and mode=='normal':
      path=Path(target).resolve();self.assertTrue(path.is_relative_to(ROOT/'artifacts'))
      with path.open('xb') as out:out.write((state/(suffix+'.png')).read_bytes())
   finally:server.shutdown();thread.join(5);server.server_close()
 def test_split_history_reload_and_guarded_undo(self):self.run_flow('normal')
 def test_committed_response_loss_recovers_by_readback(self):self.run_flow('lost')
 def test_later_human_edit_blocks_undo(self):self.run_flow('stale')

 def test_fixed_endpoint_review_split_receipt_reload_and_compensation(self):self.run_flow('reviewed')
 def test_fixed_review_committed_loss_recovers_without_duplicate_write(self):self.run_flow('reviewed-lost')
 def test_separated_fixed_source_assignment_and_restore(self):self.run_flow('separated')
 def test_same_literal_fixed_source_reinterpretation_and_restore(self):self.run_flow('same-literal')
 def test_existing_notes_split_preserved_paused_and_compensated(self):self.run_flow('mapped')
 def test_existing_notes_commit_loss_recovers_without_duplicate_pauses(self):self.run_flow('mapped-lost')
 def test_existing_notes_with_fixed_endpoint_review_and_compensation(self):self.run_flow('mapped-reviewed')
