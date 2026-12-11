"""Real authenticated local review, including explicit creation and lost response."""
import json,os,secrets,socket,ssl,subprocess,tempfile,threading,unittest
from pathlib import Path
from seraph_platform import PlatformStore,Session
from seraph_platform.importer import OfflineImporter
from seraph_platform.migration_quarantine import MigrationQuarantine
from seraph_platform.migration_decisions import fingerprint
from seraph_platform.legacy_access import LegacyAccess
from seraph_platform.review import KnowledgeReview
from seraph_platform.service import ToolService
from seraph_platform.web_auth import WebAccounts
from seraph_platform.web_server import website

ROOT=Path(__file__).resolve().parents[1]
@unittest.skipUnless(os.environ.get('SERAPH_QUARANTINE_RENDERER')=='1','Explicit isolated quarantine renderer required')
class QuarantineRendererTests(unittest.TestCase):
 def run_flow(self,mode):
  scratch=ROOT/'artifacts/quarantine-renderer';scratch.mkdir(parents=True,exist_ok=True)
  with tempfile.TemporaryDirectory(dir=scratch) as directory:
   state=Path(directory);store=PlatformStore(state/'knowledge.db');self.addCleanup(store.close)
   owner=Session(store.bootstrap('Synthetic','Owner')['principal_id']);scope=store.create_scope(owner,'Synthetic review')
   note={'noteId':'held-note','title':'DNS · A example.invalid' if mode=='independent' else 'Synthetic retained note','type':'text','content':'<p>Original evidence</p><img src="https://invalid.example/probe" onerror="window.__quarantineUnsafe=true">','attributes':[],'isProtected':False}
   data=dict(entities=[] if mode=='independent' else [{'entity_id':1,'name':'Existing service','entity_type':'service'}],facts=[],notes=[note],relations=[{'relation_id':7,'source_entity':1,'target_entity':999,'relation':'uses'}] if mode=='invalid' else [])
   batch=OfflineImporter(store).import_data(owner,scope,instance_id='fixture',data=data)['batch_id'];kind='relation' if mode=='invalid' else 'note';legacy='7' if mode=='invalid' else 'held-note';key='invalid:relation:7' if mode=='invalid' else 'note:held-note'
   ledger=store.db.execute('SELECT * FROM import_items WHERE batch_id=? AND kind=? AND legacy_id=?',(batch,kind,legacy)).fetchone()
   report=dict(audit={'instance':'fixture'},identity_candidates=[],invalid_references=[])
   if mode=='invalid':report['invalid_references']=[dict(review_id=key,kind=kind,legacy_id=legacy,ledger_ordinal=ledger['ordinal'],record_sha256=ledger['record_digest'],reason=ledger['reason_code'])]
   else:report['identity_candidates']=[dict(review_id=key,note_id=legacy,source=dict(ledger_ordinal=ledger['ordinal'],note_record_sha256=ledger['record_digest']))]
   q=MigrationQuarantine(store);q.apply(owner,batch,report,reviewer='Synthetic owner',reason='Retain for review',evidence_ref='synthetic://deferred',operation_id='hold')
   source=store.db.execute('SELECT source_id FROM trilium_notes WHERE batch_id=?',(batch,)).fetchone()[0];claim=None
   if mode!='invalid':claim=store.create_assertion(owner,scope,body={'text':'Synthetic quarantined knowledge'},source_id=source,source_revision=1,operation_id='held-claim')['assertion_id']
   tables=('import_batches','import_items','legacy_refs','trilium_notes','trilium_bindings');before={t:[tuple(r) for r in store.db.execute('SELECT * FROM '+t)] for t in tables}
   entities_before=store.db.execute('SELECT count(*) FROM entities').fetchone()[0]
   accounts=WebAccounts(state/'accounts.db');self.addCleanup(accounts.close);password=secrets.token_urlsafe(24);accounts.create('admin',password,principal_id=owner.principal_id,scope_ids=[scope])
   service=ToolService(store,[]);original=service.call;calls=[];lost=[]
   def called(credential,name,arguments):
    calls.append(name);value=original(credential,name,arguments)
    if name=='migration_quarantine_resolve' and mode=='lost' and not lost:lost.append(True);raise RuntimeError('Synthetic committed review response loss')
    return value
   service.call=called
   cert=state/'cert.pem';keyfile=state/'key.pem';subprocess.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-days','1','-subj','/CN=127.0.0.1','-addext','subjectAltName=IP:127.0.0.1','-keyout',str(keyfile),'-out',str(cert)],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
   with socket.socket() as reservation:reservation.bind(('127.0.0.1',0));port=reservation.getsockname()[1]
   origin='https://127.0.0.1:'+str(port);server=website(service,accounts,origin=origin,port=port);context=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);context.load_cert_chain(cert,keyfile);server.socket=context.wrap_socket(server.socket,server_side=True)
   thread=threading.Thread(target=server.serve_forever,kwargs={'poll_interval':.01},daemon=True);thread.start()
   try:
    config=state/'renderer.json';config.write_text(json.dumps(dict(state=str(state),origin=origin,password=password,certificate=str(cert),mode=mode)));config.chmod(0o600)
    env=dict(os.environ,XDG_CONFIG_HOME=str(state/'config'),XDG_DATA_HOME=str(state/'data'),XDG_CACHE_HOME=str(state/'cache'),TMPDIR=str(state));env.pop('ELECTRON_RUN_AS_NODE',None)
    run=subprocess.run(['electron45','--ozone-platform=headless','--ozone-override-screen-size=1440,1100',str(ROOT/'scripts/validate_quarantine_renderer.cjs'),str(config)],env=env,capture_output=True,text=True,timeout=70)
    self.assertEqual(run.returncode,0,'Quarantine UI failed: '+run.stderr[-1600:]);browser=json.loads((state/'report.json').read_text());self.assertTrue(browser['real_authenticated_renderer']);self.assertTrue(browser['history_restored_after_reload'])
    self.assertEqual(calls.count('migration_quarantine_resolve'),1);self.assertEqual(store.db.execute('SELECT count(*) FROM entities').fetchone()[0],entities_before+(1 if mode=='independent' else 0))
    self.assertEqual(before,{t:[tuple(r) for r in store.db.execute('SELECT * FROM '+t)] for t in tables});self.assertEqual(fingerprint(json.loads(store.get_source(owner,scope,source,1)['content'])),fingerprint(note));self.assertFalse(store.db.execute('PRAGMA foreign_key_check').fetchall())
    self.assertEqual(store.db.execute('SELECT count(*) FROM acceptances').fetchone()[0],0);self.assertEqual(store.db.execute('SELECT count(*) FROM trilium_sync_maps').fetchone()[0],0)
    if claim:self.assertEqual(KnowledgeReview(store).get(owner,scope,claim)['status'],'needs_review')
    if mode=='invalid':self.assertEqual(q.get(owner,scope,instance_id='fixture',review_id='invalid:relation:7')['resolution'],'historical');self.assertEqual(store.db.execute('SELECT count(*) FROM assertions').fetchone()[0],0)
    else:self.assertEqual(len(LegacyAccess(store).note_targets(owner,scope,instance_id='fixture',note_id='held-note')['entity_ids']),1)
    if mode=='lost':self.assertTrue(lost);self.assertTrue(browser['read_only_recovery_without_resend'])
    if mode=='bind':
     for suffix in ('plan','history'):
      target=os.environ.get('SERAPH_QUARANTINE_'+suffix.upper()+'_SCREENSHOT')
      if target:
       path=Path(target).resolve();self.assertTrue(path.is_relative_to(ROOT/'artifacts'))
       with path.open('xb') as out:out.write((state/(suffix+'.png')).read_bytes())
   finally:server.shutdown();thread.join(5);server.server_close()
 def test_existing_entity_binding_and_reload(self):self.run_flow('bind')
 def test_independent_entity_requires_explicit_creation(self):self.run_flow('independent')
 def test_invalid_reference_keeps_only_historical_evidence(self):self.run_flow('invalid')
 def test_committed_response_loss_uses_read_only_recovery(self):self.run_flow('lost')
