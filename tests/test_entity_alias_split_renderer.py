"""Opt-in production alias UI acceptance with authenticated synthetic data."""
import json,os,secrets,socket,ssl,subprocess,tempfile,threading,unittest
from pathlib import Path
from seraph_platform.service import ToolService
from seraph_platform.web_auth import WebAccounts
from seraph_platform.web_server import website
from seraph_platform.core import encode
from seraph_platform.trust import EvidenceTrust
from seraph_platform.entity_split_alias_commands import EntitySplitAliasCommands
from seraph_platform.entity_redirects import EntityRedirects
import test_alias_partition_release as fixtures

ROOT=Path(__file__).resolve().parents[1]

@unittest.skipUnless(os.environ.get('SERAPH_ENTITY_ALIAS_RENDERER')=='1','Explicit isolated alias renderer required')
class EntityAliasSplitRendererTests(unittest.TestCase):
 def run_flow(self,mode):
  mapped=None
  if mode.startswith('mapped'):
   from test_alias_partition_mapped_execution import MappedAliasExecutionTests
   from types import SimpleNamespace
   mapped=MappedAliasExecutionTests();self.addCleanup(mapped.doCleanups);mapped.setUp()
   h=SimpleNamespace(f=mapped.f,h=SimpleNamespace(ids={'root':mapped.args['source_entity_id'],'b':mapped.args['targets'][0]['entity_id']}),fail=self.fail)
   h.drain=lambda:fixtures.AliasPartitionReleaseTests.drain(h)
  elif mode.startswith('empty'):
   from test_empty_alias_partition import EmptyAliasPartitionTests
   from types import SimpleNamespace
   empty=EmptyAliasPartitionTests();self.addCleanup(empty.doCleanups);empty.setUp()
   h=SimpleNamespace(f=empty.f,h=SimpleNamespace(ids=empty.ids),drain=empty.drain)
  else:
   h=fixtures.AliasPartitionReleaseTests();self.addCleanup(h.doCleanups);h.setUp()
  f=h.f;store=f.store;api=EntitySplitAliasCommands(store)
  base=dict(source_entity_id=h.h.ids['root'],expected_source_revision=1);initial=api.preview(f.admin,f.scope,**base)
  base['targets']=initial['normalized_targets'];base['decisions']=[dict(entity_id=m['entity_id'],expected_entity_revision=m['entity_revision'],expected_redirect_revision=m['redirect_revision'],expected_keys_fingerprint=m['key_inventory_fingerprint'],action='release_alias' if m['entity_id']==h.h.ids['b'] else 'retain_redirect_edge') for m in initial['members']]
  if mapped:base['preserve_notes']=True
  projected=api.preview(f.admin,f.scope,**base)
  source=store.record_source(f.admin,f.scope,system='synthetic.alias-browser',external_id='decision',content=encode(projected['identity_review']['review_template']),operation_id='browser-decision')
  EvidenceTrust(store).source_attest(f.admin,f.scope,source['source_id'],source_revision=1,expected_attestation_revision=0,status='verified',origin_family='synthetic-independent',origin_ref='synthetic://alias-browser',reason='Synthetic independently reviewed full partition',operation_id='browser-review');h.drain()
  original={name:[tuple(r) for r in store.db.execute('SELECT * FROM '+name+' ORDER BY rowid')] for name in ('entity_keys','assertion_revisions','acceptances','review_revisions')}
  if mapped:
   for name in ('trilium_notes','trilium_sync_maps','trilium_sync_baselines'):original[name]=[tuple(r) for r in store.db.execute('SELECT * FROM '+name+' ORDER BY rowid')]
  scratch=ROOT/'artifacts/entity-alias-renderer';scratch.mkdir(parents=True,exist_ok=True)
  with tempfile.TemporaryDirectory(dir=scratch) as directory:
   state=Path(directory);accounts=WebAccounts(state/'accounts.db');self.addCleanup(accounts.close);password=secrets.token_urlsafe(24);accounts.create('admin',password,principal_id=f.admin.principal_id,scope_ids=[f.scope])
   service=ToolService(store,[]);native=service.call;calls=[];lost=[]
   def called(credential,name,arguments):
    calls.append(name);value=native(credential,name,arguments)
    if name=='entity_split_alias_apply':
     if mode=='other-scope':
      other=store.create_scope(f.admin,'Synthetic unrelated browser activity')
      store.record_source(f.admin,other,system='synthetic.other',external_id='other',content='Other scope activity preserves original undo',operation_id='browser-other-source')
     if mode=='stale':store.record_source(f.admin,f.scope,system='synthetic.later-change',external_id='later',content='Synthetic later work must prevent old compensation',operation_id='browser-later-change')
     if mode in ('lost','empty-lost','mapped-lost') and not lost:lost.append(True);raise RuntimeError('Synthetic committed response loss')
     if mode=='mapped-resumed':
      from seraph_platform.trilium_sync_pause import TriliumSyncPause
      note=store.db.execute('SELECT id,revision FROM trilium_sync_maps WHERE scope_id=? ORDER BY id LIMIT 1',(f.scope,)).fetchone()
      TriliumSyncPause(store).set(f.admin,f.scope,mapping_id=note['id'],expected_mapping_revision=note['revision'],expected_pause_revision=1,
       paused=False,reason='Synthetic manual resume after alias partition',operation_id='browser-manual-resume',confirm_change=True)
    return value
   service.call=called;cert=state/'cert.pem';key=state/'key.pem'
   subprocess.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-days','1','-subj','/CN=127.0.0.1','-addext','subjectAltName=IP:127.0.0.1','-keyout',str(key),'-out',str(cert)],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,check=True)
   with socket.socket() as reservation:reservation.bind(('127.0.0.1',0));port=reservation.getsockname()[1]
   origin='https://127.0.0.1:'+str(port);server=website(service,accounts,origin=origin,port=port);context=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);context.load_cert_chain(cert,key);server.socket=context.wrap_socket(server.socket,server_side=True)
   thread=threading.Thread(target=server.serve_forever,kwargs={'poll_interval':.01},daemon=True);thread.start()
   try:
    config=state/'renderer.json';config.write_text(json.dumps(dict(state=str(state),origin=origin,password=password,certificate=str(cert),rootLabel=store.get_entity(f.admin,f.scope,h.h.ids['root'])['name'],alias=h.h.ids['b'],proof=source['source_id'],mode=mode)))
    env=dict(os.environ,XDG_CONFIG_HOME=str(state/'config'),XDG_DATA_HOME=str(state/'data'),XDG_CACHE_HOME=str(state/'cache'),TMPDIR=str(state));env.pop('ELECTRON_RUN_AS_NODE',None)
    run=subprocess.run(['electron45','--ozone-platform=headless','--ozone-override-screen-size=1440,1100',str(ROOT/'scripts/validate_entity_alias_split_renderer.cjs'),str(config)],env=env,text=True,capture_output=True,timeout=75)
    self.assertEqual(run.returncode,0,'Alias UI failed: '+run.stderr[-2200:]);report=json.loads((state/'report.json').read_text());self.assertTrue(report['real_authenticated_renderer']);self.assertTrue(report['history_restored_after_reload']);self.assertTrue(report['entity_entrypoint'])
    self.assertEqual(calls.count('entity_split_alias_apply'),1);self.assertEqual(calls.count('entity_split_alias_compensate'),0 if mode in ('stale','mapped-resumed') else 1)
    for name,rows in original.items():self.assertEqual(rows,[tuple(r) for r in store.db.execute('SELECT * FROM '+name+' ORDER BY rowid')])
    self.assertEqual(EntityRedirects(store).resolve(f.admin,f.scope,entity_id=h.h.ids['b'])['canonical_id'],h.h.ids['b'] if mode in ('stale','mapped-resumed') else h.h.ids['root'])
    if mapped:
     self.assertTrue(report['mapped_notes_disclosed']);self.assertEqual(store.db.execute("SELECT count(*) FROM outbox WHERE aggregate_type='trilium_sync_pause' AND event_type='trilium.sync_pause_changed'").fetchone()[0],3 if mode=='mapped-resumed' else 2)
    self.assertFalse(store.db.execute('PRAGMA foreign_key_check').fetchall())
    if mode in ('lost','empty-lost','mapped-lost'):self.assertTrue(report['read_only_recovery_without_resend']);self.assertTrue(lost)
    target=os.environ.get('SERAPH_EMPTY_ALIAS_SCREENSHOT') if mode=='empty' else os.environ.get('SERAPH_ALIAS_SCREENSHOT') if mode=='normal' else None
    if target:
     path=Path(target).resolve();self.assertTrue(path.is_relative_to(ROOT/'artifacts'))
     with path.open('xb') as out:out.write((state/'plan.png').read_bytes())
    if mode=='mapped' and os.environ.get('SERAPH_MAPPED_ALIAS_SCREENSHOT'):
     path=Path(os.environ['SERAPH_MAPPED_ALIAS_SCREENSHOT']).resolve();self.assertTrue(path.is_relative_to(ROOT/'artifacts'))
     with path.open('xb') as out:out.write((state/'plan.png').read_bytes())
   finally:server.shutdown();thread.join(5);server.server_close()
 def test_complete_alias_flow(self):self.run_flow('normal')
 def test_committed_loss_recovered_without_resend(self):self.run_flow('lost')
 def test_later_change_blocks_compensation(self):self.run_flow('stale')
 def test_other_scope_activity_preserves_compensation(self):self.run_flow('other-scope')
 def test_empty_partition_reloads_and_restores_original_topology(self):self.run_flow('empty')
 def test_empty_partition_committed_loss_is_recovered_readonly(self):self.run_flow('empty-lost')
 def test_mapped_notes_explicit_choice_reload_and_undo_preserve_pauses(self):self.run_flow('mapped')
 def test_mapped_notes_committed_loss_recovers_without_duplicate_pauses(self):self.run_flow('mapped-lost')
 def test_manually_resumed_notes_block_old_undo_in_browser(self):self.run_flow('mapped-resumed')
