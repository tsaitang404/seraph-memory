"""Opt-in real authenticated renderer against isolated synthetic candidate history."""
import json,os,secrets,ssl,subprocess,tempfile,threading,unittest
from pathlib import Path
import test_adjustment_knowledge_preparation as fixtures
from seraph_platform.adjustment_knowledge_tasks import AdjustmentKnowledgeTasks
from types import SimpleNamespace
from seraph_platform.queue import JobQueue
from seraph_platform.service import ToolService
from seraph_platform.web_auth import WebAccounts
from seraph_platform.web_server import website
ROOT=Path(__file__).resolve().parents[1]

@unittest.skipUnless(os.environ.get('SERAPH_KNOWLEDGE_HISTORY_RENDERER')=='1','Explicit isolated renderer required')
class KnowledgeHistoryRendererTests(unittest.TestCase):
 def test_real_authenticated_candidate_history_paging_and_read_only(self):
  held=os.environ.get('SERAPH_KNOWLEDGE_HISTORY_HELD')=='1'
  acceptance_mode=os.environ.get('SERAPH_KNOWLEDGE_HISTORY_ACCEPTANCE','')
  self.assertIn(acceptance_mode,('','old','current','retracted'))
  cause_replaced=os.environ.get('SERAPH_KNOWLEDGE_HISTORY_CAUSE_REPLACED')=='1'
  self.assertFalse(cause_replaced and acceptance_mode!='current')
  review_changed=os.environ.get('SERAPH_KNOWLEDGE_HISTORY_REVIEW_CHANGED')=='1'
  adjudicated=os.environ.get('SERAPH_KNOWLEDGE_HISTORY_ADJUDICATED')=='1' or review_changed or acceptance_mode=='current'
  reported=os.environ.get('SERAPH_KNOWLEDGE_HISTORY_REPORTED')=='1' or adjudicated
  self.assertFalse(held and reported)
  mixed=os.environ.get('SERAPH_KNOWLEDGE_HISTORY_MIXED')=='1'
  self.assertFalse(mixed and (reported or bool(acceptance_mode)))
  shape=os.environ.get('SERAPH_KNOWLEDGE_HISTORY_SHAPE','')
  self.assertFalse(mixed and bool(shape))
  self.assertIn(shape,('','entity','value'));self.assertFalse(bool(shape) and (held or reported or bool(acceptance_mode)))
  manual_shape=os.environ.get('SERAPH_KNOWLEDGE_HISTORY_MANUAL_SHAPE')=='1'
  self.assertFalse(manual_shape and not shape)
  shape_options=(dict(count=2,pin_original=True,change=lambda ids:dict(object_entity_id=ids[-1],text='Synthetic shape relation candidate.')) if shape=='entity' else dict(relation=True,pin_original=True,change=dict(object_value={'type':'string','value':'shape-property-value'},text='Synthetic shape property candidate.')) if shape=='value' else {})
  prep=fixtures.KnowledgePreparationTests();prep.setUp();self.addCleanup(prep.doCleanups);prep.build(enabled=not held,**(dict(entity_patch=dict(description='This host runs a service.',add_tags=['production'],add_aliases=['Display host']),entity_meaning='equivalent') if mixed else {}),**({'accepted':True,'extra_source':'verified'} if acceptance_mode else {}),**shape_options);f=prep.f
  h=SimpleNamespace(h=prep,api=AdjustmentKnowledgeTasks(f.store));job=h.api.enqueue(f.agent,f.scope,assessment_job_id=prep.key);h.api.run_one(f.worker,f.scope)
  if reported:
   from seraph_platform.verification import Verification
   verification=Verification(f.store);task=verification.claim(f.worker,f.scope)
   self.assertIsNotNone(task)
   candidate=h.api.get(f.admin,f.scope,job['id'])['result']['items'][0];self.assertEqual(task['id'],candidate['verification_job_id'])
   record=f.store.get_assertion(f.worker,f.scope,candidate['target']['id'])
   verification.report(f.worker,f.scope,task['id'],task['fencing_token'],outcome='verified',confidence=.99,evidence=record['evidence'],reason='Synthetic browser report inspection')
   if adjudicated:
    followup=verification.claim(f.admin,f.scope,stage='adjudicate');self.assertIsNotNone(followup)
    verification.report(f.admin,f.scope,followup['id'],followup['fencing_token'],outcome='verified',confidence=.99,evidence=record['evidence'],reason='Synthetic independent browser adjudication',apply_assessment=True)
    if review_changed:
     from seraph_platform.review import KnowledgeReview
     reviews=KnowledgeReview(f.store);current=reviews.get(f.admin,f.scope,record['assertion_id'])
     reviews.assess(f.admin,f.scope,record['assertion_id'],assertion_revision=record['revision'],expected_review_revision=current['review_revision'],status='rejected',confidence=.8,evidence=record['evidence'],reason='Synthetic subsequent manual correction',operation_id='browser-later-review')
  if cause_replaced:
   candidate=h.api.get(f.admin,f.scope,job['id'])['result']['items'][0];aid=candidate['target']['id']
   acceptance=f.store.db.execute('SELECT revision FROM acceptances WHERE scope_id=? AND assertion_id=?',(f.scope,aid)).fetchone()
   f.store.accept(f.admin,f.scope,aid,assertion_revision=2,expected_assertion_revision=2,expected_acceptance_revision=acceptance[0],reason='Synthetic later manual acceptance replaces automatic cause',operation_id='browser-later-manual-acceptance')
  if acceptance_mode=='retracted':
   candidate=h.api.get(f.admin,f.scope,job['id'])['result']['items'][0];aid=candidate['target']['id']
   acceptance=f.store.db.execute('SELECT revision FROM acceptances WHERE scope_id=? AND assertion_id=?',(f.scope,aid)).fetchone()
   f.store.accept(f.admin,f.scope,aid,assertion_revision=1,expected_assertion_revision=2,expected_acceptance_revision=acceptance[0],status='retracted',reason='Synthetic browser L3 withdrawal',operation_id='browser-l3-withdrawal')
  shape_record=None
  if shape:
   item=h.api.get(f.admin,f.scope,job['id'])['result']['items'][0];shape_record=f.store.get_assertion(f.admin,f.scope,item['target']['id'])
  parent=h.api.queue.get(f.admin,f.scope,h.h.key)['payload']['binding']['job_id']
  for n in range(26):
   child=JobQueue(f.store).enqueue(f.admin,f.scope,kind='knowledge.adjust-revision',dedupe_key='renderer-history-'+str(n),payload={'schema':'unsupported','assessment_job_id':h.h.key})
   f.store.db.execute('UPDATE jobs SET id=? WHERE id=?',('zz-candidate-history-'+str(n).zfill(3),child['id']))
  scratch=ROOT/'artifacts/graph-renderer';scratch.mkdir(exist_ok=True)
  with tempfile.TemporaryDirectory(dir=scratch) as directory:
   state=Path(directory);accounts=WebAccounts(state/'accounts.db');self.addCleanup(accounts.close);password=secrets.token_urlsafe(24)
   accounts.create('admin',password,principal_id=f.admin.principal_id,scope_ids=[f.scope])
   cert=state/'cert.pem';key=state/'key.pem'
   subprocess.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-days','1','-subj','/CN=127.0.0.1','-addext','subjectAltName=IP:127.0.0.1','-keyout',str(key),'-out',str(cert)],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,check=True)
   service=ToolService(f.store,[]);seen=[];native=service.call_account_session
   def observe(resolve,name,args):seen.append(name);return native(resolve,name,args)
   service.call_account_session=observe
   # Bind an ephemeral port first; the actual origin is then fixed before requests.
   server=website(service,accounts,origin='https://127.0.0.1',port=0)
   origin='https://127.0.0.1:'+str(server.server_port)
   server.server_close()
   server=website(service,accounts,origin=origin,port=int(origin.rsplit(':',1)[1]))
   context=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);context.load_cert_chain(cert,key);server.socket=context.wrap_socket(server.socket,server_side=True)
   thread=threading.Thread(target=server.serve_forever,kwargs={'poll_interval':.01},daemon=True);thread.start()
   try:
    before=list(f.store.db.iterdump());calls=h.h.transport.calls
    entities_before=list(f.store.db.execute('SELECT * FROM entities'))
    acceptances_before=list(f.store.db.execute('SELECT * FROM acceptances'))
    config=state/'renderer.json';config.write_text(json.dumps(dict(state=str(state),origin=origin,password=password,certificate=str(cert),taskId=job['id'],planId=parent,assessmentId=h.h.key,held=held,reported=reported,adjudicated=adjudicated,reviewChanged=review_changed,acceptanceMode=acceptance_mode,causeReplaced=cause_replaced,mixed=mixed,manualShape=manual_shape,manualObjectId=prep.h.entities[-1],shape=shape,shapeText=shape_record['body']['text'] if shape else None,shapeObjectId=shape_record['body'].get('object_entity_id') if shape else None)));config.chmod(0o600)
    env=dict(os.environ,XDG_CONFIG_HOME=str(state/'config'),XDG_DATA_HOME=str(state/'data'),XDG_CACHE_HOME=str(state/'cache'),TMPDIR=str(state));env.pop('ELECTRON_RUN_AS_NODE',None)
    result=subprocess.run(['electron45','--ozone-platform=headless','--ozone-override-screen-size=1440,1100',str(ROOT/'scripts/validate_knowledge_history.cjs'),str(config)],text=True,capture_output=True,env=env,timeout=55)
    self.assertEqual(result.returncode,0,result.stderr[-1800:])
    browser_report=json.loads((state/'report.json').read_text());self.assertEqual(browser_report['paged'],27)
    self.assertEqual(browser_report['read_only'],not manual_shape);self.assertEqual(browser_report['manual_shape_saved'],manual_shape)
    self.assertEqual(calls,h.h.transport.calls)
    if manual_shape:
     from seraph_platform.knowledge_views import KnowledgeViews
     current=f.store.get_assertion(f.admin,f.scope,shape_record['assertion_id'])
     self.assertEqual(current['revision'],3)
     self.assertEqual(current['body']['text'],'Synthetic manual shape correction.')
     if shape=='entity':
      self.assertEqual(current['body']['object_value'],{'type':'boolean','value':False})
      self.assertNotIn('object_entity_id',current['body'])
     else:
      self.assertEqual(current['body']['object_entity_id'],prep.h.entities[-1])
      self.assertNotIn('object_value',current['body'])
     self.assertEqual(f.store.get_assertion(f.admin,f.scope,shape_record['assertion_id'],2)['body'],shape_record['body'])
     detail=KnowledgeViews(f.store).detail(f.admin,f.scope,assertion_id=shape_record['assertion_id'])
     self.assertEqual(detail['review']['status'],'unassessed');self.assertIsNone(detail['review']['confidence'])
     self.assertEqual(entities_before,list(f.store.db.execute('SELECT * FROM entities')))
     self.assertEqual(acceptances_before,list(f.store.db.execute('SELECT * FROM acceptances')))
     self.assertEqual(seen.count('knowledge_edit'),1)
    else:self.assertEqual(before,list(f.store.db.iterdump()))
    self.assertIn('adjustment_knowledge_get',seen);self.assertIn('adjustment_knowledge_children_list',seen)
    target=ROOT/('artifacts/retrieval-capacity/candidate-mixed-history'+('-held' if held else '')+'-browser.png' if mixed else 'artifacts/retrieval-capacity/manual-shape-'+shape+'-browser.png' if manual_shape else 'artifacts/retrieval-capacity/candidate-shape-'+shape+'-browser.png' if shape else 'artifacts/retrieval-capacity/candidate-cause-replaced-browser.png' if cause_replaced else 'artifacts/retrieval-capacity/candidate-cause-current-browser.png' if acceptance_mode=='current' else 'artifacts/retrieval-capacity/candidate-eligibility-'+acceptance_mode+'-browser.png' if acceptance_mode else 'artifacts/retrieval-capacity/candidate-assessment-changed-browser.png' if review_changed else 'artifacts/retrieval-capacity/candidate-assessment-browser.png' if adjudicated else 'artifacts/retrieval-capacity/candidate-report-browser.png' if reported else 'artifacts/retrieval-capacity/knowledge-history-browser-held.png' if held else 'artifacts/retrieval-capacity/knowledge-history-browser.png');target.write_bytes((state/'knowledge-history.png').read_bytes())
   finally:server.shutdown();thread.join(5);server.server_close()
