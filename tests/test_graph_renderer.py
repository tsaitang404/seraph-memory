"""Opt-in real production UI against synthetic authenticated loopback HTTPS."""
import json,os,socket,ssl,subprocess,tempfile,threading,unittest,secrets
from pathlib import Path
from seraph_platform import PlatformStore,Session
from seraph_platform.service import ToolService
from seraph_platform.web_auth import WebAccounts
from seraph_platform.web_server import website
from seraph_platform.knowledge_views import KnowledgeViews

ROOT=Path(__file__).resolve().parents[1]
@unittest.skipUnless(os.environ.get('SERAPH_GRAPH_RENDERER')=='1','Explicit isolated graph renderer required')
class GraphRendererTests(unittest.TestCase):
 def test_authenticated_graph_drag_and_region_reload(self):
  scratch=ROOT/'artifacts/graph-renderer';scratch.mkdir(parents=True,exist_ok=True)
  with tempfile.TemporaryDirectory(dir=scratch) as directory:
   state=Path(directory);store=PlatformStore(state/'knowledge.db');self.addCleanup(store.close)
   owner=Session(store.bootstrap('Synthetic','Owner')['principal_id']);scope=store.create_scope(owner,'Synthetic graph')
   accounts=WebAccounts(state/'accounts.db');self.addCleanup(accounts.close);password=secrets.token_urlsafe(24)
   accounts.create('admin',password,principal_id=owner.principal_id,scope_ids=[scope]);views=KnowledgeViews(store);ids=[]
   for n,name,tags in [(0,'Synthetic host A',['host','production']),(1,'Synthetic host B',['host']),(2,'Synthetic service',['production'])]:
    key=store.create_entity(owner,scope,namespace='renderer',external_key=str(n),type_key='host' if n<2 else 'service',name=name,operation_id='entity-'+str(n))['entity_id'];ids.append(key)
    views.tags_set(owner,scope,entity_id=key,tags=tags,expected_revision=0,reason='Synthetic tag',operation_id='tags-'+str(n))
   source=store.record_source(owner,scope,system='synthetic',external_id='graph',content='Synthetic relationships',operation_id='source')
   claims=[store.create_assertion(owner,scope,body={'text':'Synthetic host uses service','subject_id':ids[n],'predicate':'uses','object_entity_id':ids[2]},source_id=source['source_id'],source_revision=1,operation_id='edge-'+str(n)) for n in (0,1)]
   interpretation=os.environ.get('SERAPH_GRAPH_INTERPRETATION')=='1'
   if interpretation:
    from seraph_platform.assertion_interpretation import AssertionInterpretation
    from seraph_platform.core import digest
    from seraph_platform.entity_redirects import EntityRedirects
    with store.transaction():
     body=store.get_assertion(owner,scope,claims[0]['assertion_id'],1)['body']
     AssertionInterpretation(store)._capture_in_transaction(owner,scope,assertion_id=claims[0]['assertion_id'],assertion_revision=1,
      expected_body_fingerprint=digest(body),basis_digest='synthetic-graph',operation_id='capture-graph')
     EntityRedirects(store)._append_in_transaction(owner,scope,source_id=ids[0],target_id=ids[1],state='active',
      expected_redirect_revision=0,expected_source_revision=1,expected_target_revision=1,reason='Synthetic subsequent alias',operation_id='graph-alias')
   views.view_set(owner,scope,document={'version':1,'layout':'manual','positions':[{'id':key,'x':x,'y':y} for key,x,y in zip(ids,[600,380,830],[340,360,360])],
    'regions':[{'tag':tag,'x':x,'y':360,'radius':310,'visible':True} for tag,x in [('host',470),('production',730)]], 'viewport':{'zoom':1,'x':0,'y':0}},expected_revision=0,operation_id='layout')
   cert=state/'cert.pem';key=state/'key.pem'
   name_aliases=os.environ.get('SERAPH_GRAPH_NAME_ALIASES')=='1'
   adjustment_settings=os.environ.get('SERAPH_GRAPH_ADJUSTMENT_SETTINGS')=='1'
   knowledge_locks=os.environ.get('SERAPH_GRAPH_KNOWLEDGE_LOCKS')=='1'
   composite_history=os.environ.get('SERAPH_GRAPH_COMPOSITE_HISTORY')=='1'
   entity_history=os.environ.get('SERAPH_GRAPH_ENTITY_HISTORY')=='1' or composite_history
   entity_paging=entity_history and os.environ.get('SERAPH_GRAPH_ENTITY_PAGES')=='1'
   entity_held=entity_history and os.environ.get('SERAPH_GRAPH_ENTITY_HELD')=='1'
   adjustment_scans=os.environ.get('SERAPH_GRAPH_ADJUSTMENT_SCANS')=='1'
   adjustment_stages=os.environ.get('SERAPH_GRAPH_ADJUSTMENT_STAGES')=='1' or adjustment_scans or entity_history
   stage_applied=adjustment_stages and os.environ.get('SERAPH_GRAPH_STAGE_APPLIED')=='1'
   adjustment_tasks=os.environ.get('SERAPH_GRAPH_ADJUSTMENT_TASKS')=='1' or adjustment_stages
   if adjustment_tasks:
    from seraph_platform.models import ModelConfiguration
    from seraph_platform.adjustment_tasks import AdjustmentTasks
    from test_model_transport import configuration
    if stage_applied:
     from seraph_platform.trust import EvidenceTrust
     from seraph_platform.review import KnowledgeReview
     store.revise_entity(owner,scope,ids[0],name='Synthetic host A',description='Synthetic relationships',expected_revision=1,reason='Synthetic original human description',operation_id='observer-original')
     trust=EvidenceTrust(store)
     trust.source_attest(owner,scope,source['source_id'],source_revision=1,expected_attestation_revision=0,status='verified',origin_family='synthetic-observer',origin_ref='synthetic://graph',reason='Synthetic independent source review',operation_id='observer-source-proof')
     for n in (0,2):trust.identity_attest(owner,scope,ids[n],entity_revision=2 if n==0 else 1,expected_attestation_revision=0,status='verified',namespace='renderer',external_key=str(n),reason='Synthetic independent identity review',operation_id='observer-identity-'+str(n))
     KnowledgeReview(store).assess(owner,scope,claims[0]['assertion_id'],assertion_revision=1,expected_review_revision=0,status='verified',confidence=.9,evidence=[dict(source_id=source['source_id'],source_revision=1)],reason='Synthetic native fact review',operation_id='observer-fact-review')
    ModelConfiguration(store).configure(owner,scope,values=configuration(),expected_revision=0,reason='Synthetic task observer',operation_id='observer-model')
    class SyntheticTransport:
     calls=0
     def language(self,values,*,instructions,content):
      self.calls+=1;request=json.loads(content)
      if request['schema']=='seraph.adjustment-assessment-context/1':return json.dumps(dict(schema='seraph.adjustment-assessment-response/2',assessments=[dict(change_index=i,verdict='supported',meaning='equivalent' if stage_applied else 'changed',evidence_ids=[request['evidence'][0]['id']],reason='Synthetic independent observation') for i in range(len(request['changes']))]))
      target=next(t for t in request['targets'] if t['kind']=='entity' and t['id']==ids[0])
      return json.dumps(dict(schema='seraph.adjustment-proposal/1',changes=[dict(target={k:target[k] for k in ('kind','id','revision')},patch={'description':'Synthetic planning clarification'},evidence_ids=[request['evidence'][0]['id']],reason='Synthetic read-only observer proposal',confidence=.5)]))
    transport=SyntheticTransport();tasks=AdjustmentTasks(store,transport=transport)
    task=tasks.enqueue(owner,scope,entity_ids=[ids[0],ids[2]] if stage_applied else [ids[0]],assertion_ids=[claims[0]['assertion_id']] if stage_applied else [],evidence_spans=[dict(source_id=source['source_id'],source_revision=1,start=0,end=len('Synthetic relationships'))],model_revision=1)
    self.assertEqual(tasks.run_one(owner,scope)['state'],'succeeded');self.assertEqual(transport.calls,1)
    if adjustment_stages:
     from seraph_platform.adjustment_assessment_tasks import AdjustmentAssessmentTasks
     from seraph_platform.adjustment_execution_tasks import AdjustmentExecutionTasks
     assessments=AdjustmentAssessmentTasks(store,transport=transport);assessment_task=assessments.enqueue(owner,scope,plan_job_id=task['id']);self.assertEqual(assessments.run_one(owner,scope)['state'],'succeeded')
     executions=AdjustmentExecutionTasks(store);execution_task=executions.enqueue(owner,scope,assessment_job_id=assessment_task['id']);done=executions.run_one(owner,scope)
     self.assertEqual(done['state'],'succeeded');self.assertEqual(done['result']['knowledge_changed'],stage_applied);self.assertEqual(transport.calls,2)
    if adjustment_scans:
     from seraph_platform.adjustment_scheduler import AdjustmentScheduler
     from seraph_platform.adjustment_assessment_scheduler import AdjustmentAssessmentScheduler
     from seraph_platform.adjustment_execution_scheduler import AdjustmentExecutionScheduler,context as scan_context
     from seraph_platform.adjustment_policy import AdjustmentPolicy
     with store.transaction():
      policy=AdjustmentPolicy(store).binding(scope)
      planning_scan=AdjustmentScheduler(store)._scan_enqueue(scope,policy,1,1)
      assessment_scan=AdjustmentAssessmentScheduler(store)._scan_enqueue(scope,policy,1)
      execution_scan=AdjustmentExecutionScheduler(store)._scan_enqueue(scope,scan_context(store,scope),0)
     self.assertEqual(AdjustmentScheduler(store).scan_one(owner,scope)['state'],'succeeded')
     scan_ids=dict(planning=planning_scan['id'],assessment=assessment_scan['id'],execution=execution_scan['id'])
    if entity_history:
     from seraph_platform.adjustment_policy import AdjustmentPolicy,DEFAULTS,HIGH_IMPACT_DEFAULTS
     from seraph_platform.promotion import Promotion,DEFAULTS as PROMOTION_DEFAULTS
     from seraph_platform.trust import EvidenceTrust
     from seraph_platform.review import KnowledgeReview
     if composite_history:
      from seraph_platform.adjustment_composite_tasks import AdjustmentCompositeTasks as HistoryTasks
     else:
      from seraph_platform.adjustment_entity_tasks import EntityChangeTasks as HistoryTasks
     AdjustmentPolicy(store).configure(owner,scope,values=dict(DEFAULTS,high_impact=dict(HIGH_IMPACT_DEFAULTS,rename=True,retype=composite_history)),expected_revision=0,reason='Synthetic entity history intent',operation_id='entity-history-policy')
     Promotion(store).policy_configure(owner,scope,values=dict(PROMOTION_DEFAULTS,min_independent_sources=1),expected_revision=0,reason='Synthetic original evidence policy',operation_id='entity-history-evidence-policy')
     native_source=store.record_source(owner,scope,system='synthetic',external_id='name-original',content='The host name is Synthetic renamed host.'+(' The host type is server.' if composite_history else ''),operation_id='name-original')
     trust=EvidenceTrust(store);trust.source_attest(owner,scope,native_source['source_id'],source_revision=1,expected_attestation_revision=0,status='verified',origin_family='name-original',origin_ref='synthetic://name',reason='Synthetic original review',operation_id='name-source-proof')
     if composite_history:store.revise_entity(owner,scope,ids[1],name='Synthetic host B',description='Synthetic original host metadata',expected_revision=1,reason='Synthetic original description',operation_id='composite-original-description')
     trust.identity_attest(owner,scope,ids[1],entity_revision=2 if composite_history else 1,expected_attestation_revision=0,status='verified',namespace='renderer',external_key='1',reason='Synthetic identity proof',operation_id='name-identity-proof')
     fact=store.create_assertion(owner,scope,body=dict(text='The host name is Synthetic renamed host.',subject_id=ids[1],predicate='seraph.entity.name',object_value={'type':'string','value':'Synthetic renamed host'}),source_id=native_source['source_id'],source_revision=1,operation_id='name-fact')['assertion_id']
     KnowledgeReview(store).assess(owner,scope,fact,assertion_revision=1,expected_review_revision=0,status='verified',confidence=.2 if entity_held else .9,evidence=[dict(source_id=native_source['source_id'],source_revision=1)],reason='Synthetic independent fact review',operation_id='name-fact-review')
     history_assertions=[fact]
     if composite_history:
      type_fact=store.create_assertion(owner,scope,body=dict(text='The host type is server.',subject_id=ids[1],predicate='seraph.entity.type',object_value={'type':'string','value':'server'}),source_id=native_source['source_id'],source_revision=1,operation_id='type-fact')['assertion_id']
      KnowledgeReview(store).assess(owner,scope,type_fact,assertion_revision=1,expected_review_revision=0,status='verified',confidence=.2 if entity_held else .9,evidence=[dict(source_id=native_source['source_id'],source_revision=1)],reason='Synthetic original type review',operation_id='type-fact-review');history_assertions.append(type_fact)
     class EntityTransport:
      calls=0
      def language(self,values,*,instructions,content):
       self.calls+=1;c=json.loads(content);e=[v['id'] for v in c['evidence']]
       if c['schema']=='seraph.adjustment-assessment-context/1':return json.dumps(dict(schema='seraph.adjustment-assessment-response/2',assessments=[dict(change_index=0,verdict='supported',meaning='equivalent',evidence_ids=e,reason='Synthetic independent metadata comparison')]))
       target=next(t for t in c['targets'] if t['kind']=='entity')
       return json.dumps(dict(schema='seraph.adjustment-proposal/1',changes=[dict(target={k:target[k] for k in ('kind','id','revision')},patch=(dict(name='Synthetic renamed host',type_key='server',description='Synthetic host metadata',add_tags=['production'],add_aliases=['Synthetic display alias']) if composite_history else {'name':'Synthetic renamed host'}),evidence_ids=e,reason='Synthetic proposed metadata correction',confidence=.99)]))
     entity_transport=EntityTransport();plans=AdjustmentTasks(store,transport=entity_transport)
     entity_plan=plans.enqueue(owner,scope,entity_ids=[ids[1]],assertion_ids=history_assertions,evidence_spans=[dict(source_id=native_source['source_id'],source_revision=1,start=0,end=len(store.get_source(owner,scope,native_source['source_id'],1)['content']))],model_revision=1);self.assertEqual(plans.run_one(owner,scope)['state'],'succeeded')
     assessment_api=AdjustmentAssessmentTasks(store,transport=entity_transport);entity_assessment=assessment_api.enqueue(owner,scope,plan_job_id=entity_plan['id']);self.assertEqual(assessment_api.run_one(owner,scope)['state'],'succeeded')
     entity_tasks=HistoryTasks(store);entity_task=entity_tasks.enqueue(owner,scope,assessment_job_id=entity_assessment['id']);done=entity_tasks.run_one(owner,scope);self.assertEqual(done['state'],'succeeded');self.assertEqual(done['result']['knowledge_changed'],not entity_held);self.assertEqual(entity_transport.calls,2)
     if entity_paging:
      from seraph_platform.queue import JobQueue
      for n in range(26):
       child=JobQueue(store).enqueue(owner,scope,kind='knowledge.adjust-composite' if composite_history else 'knowledge.adjust-entity',dedupe_key='synthetic-history-'+str(n),payload={'schema':'unsupported','assessment_job_id':entity_assessment['id']},input_versions=[])
       store.db.execute('UPDATE jobs SET id=? WHERE id=?',('zz-entity-history-'+str(n).zfill(3),child['id']))
    saved_jobs=[tuple(r) for r in store.db.execute('SELECT * FROM jobs ORDER BY rowid')]
   identity_tables=('entities','entity_revisions','entity_keys','assertions','assertion_revisions','acceptances','entity_redirect_heads','entity_redirect_revisions')
   preserved={table:[tuple(r) for r in store.db.execute('SELECT * FROM '+table+' ORDER BY rowid')] for table in identity_tables} if name_aliases or adjustment_settings or knowledge_locks or adjustment_tasks else None
   subprocess.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-days','1','-subj','/CN=127.0.0.1','-addext','subjectAltName=IP:127.0.0.1','-keyout',str(key),'-out',str(cert)],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,check=True)
   with socket.socket() as reservation:reservation.bind(('127.0.0.1',0));port=reservation.getsockname()[1]
   origin='https://127.0.0.1:'+str(port);service=ToolService(store,[]);observed_calls=[];native_call=service.call_account_session
   scan_snapshot=[];entity_snapshot=[]
   def observed(resolve,name,arguments):
    if adjustment_scans and name=='adjustment_scan_list' and not scan_snapshot:scan_snapshot.append(list(store.db.iterdump()))
    if entity_history and name==('adjustment_composite_children_list' if composite_history else 'adjustment_entity_children_list') and not entity_snapshot:entity_snapshot.append(list(store.db.iterdump()))
    observed_calls.append(name);return native_call(resolve,name,arguments)
   if adjustment_stages:service.call_account_session=observed
   server=website(service,accounts,origin=origin,port=port)
   context=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);context.load_cert_chain(cert,key);server.socket=context.wrap_socket(server.socket,server_side=True)
   thread=threading.Thread(target=server.serve_forever,kwargs={'poll_interval':.01},daemon=True);thread.start()
   try:
    environment=dict(os.environ,XDG_CONFIG_HOME=str(state/'config'),XDG_DATA_HOME=str(state/'data'),XDG_CACHE_HOME=str(state/'cache'),TMPDIR=str(state));environment.pop('ELECTRON_RUN_AS_NODE',None)
    config=state/'renderer.json';config.write_text(json.dumps({'state':str(state),'origin':origin,'password':password,'certificate':str(cert),
     **({'retainedEntityId':ids[0],'retainedEdgeId':claims[0]['assertion_id']+':1'} if interpretation else {}),
     **({'nameAliasEntityId':ids[0]} if name_aliases else {}),
     **({'adjustmentSettings':True} if adjustment_settings else {}),
     **({'lockEditorEntityId':ids[0]} if knowledge_locks else {}),
     **({'adjustmentTaskId':task['id'],'adjustmentTaskEntityId':ids[0]} if adjustment_tasks else {}),
     **({'entityTaskId':entity_task['id'],'entityPlanId':entity_plan['id'],'entityAssessmentId':entity_assessment['id'],'entityHeld':entity_held,'entityPaging':entity_paging,'compositeHistory':composite_history} if entity_history else {}),
     **({'scanTaskIds':scan_ids} if adjustment_scans else {}),
     **({'assessmentTaskId':assessment_task['id'],'executionTaskId':execution_task['id'],'stageApplied':stage_applied} if adjustment_stages else {})}));config.chmod(0o600)
    result=subprocess.run(['electron45','--ozone-platform=headless','--ozone-override-screen-size=1440,1100',str(ROOT/'scripts/validate_graph_renderer.cjs'),str(config)],text=True,capture_output=True,env=environment,timeout=55)
    self.assertEqual(result.returncode,0,'Graph renderer acceptance failed: '+result.stderr[-1200:])
    report=json.loads((state/'report.json').read_text());self.assertTrue(report['node_drag_persisted']);self.assertTrue(report['region_visibility_restored'])
    if interpretation:self.assertTrue(report['revision_bound_identity_verified'])
    if adjustment_tasks:
     self.assertTrue(report['adjustment_tasks_read_only']);self.assertEqual(transport.calls,2 if adjustment_stages else 1)
     if adjustment_stages:
      self.assertTrue(report['adjustment_stages_read_only'])
      start=observed_calls.index('adjustment_task_get');contracts={v['name']:v for v in service.descriptors()}
      self.assertTrue(all(contracts[name]['annotations']['readOnlyHint'] for name in observed_calls[start:]));self.assertIn('adjustment_execution_get',observed_calls[start:])
      target=os.environ.get('SERAPH_STAGE_SCREENSHOT')
      if target:
       target=Path(target).resolve();self.assertTrue(target.is_relative_to(ROOT/'artifacts'))
       with target.open('xb') as output:output.write((state/'adjustment-stages.png').read_bytes())
     if adjustment_scans:
      self.assertTrue(report['adjustment_scans_read_only']);self.assertIn('adjustment_scan_list',observed_calls);self.assertIn('adjustment_scan_get',observed_calls);self.assertIn('adjustment_scan_report_get',observed_calls)
      self.assertEqual(list(store.db.iterdump()),scan_snapshot[0])
      target=os.environ.get('SERAPH_SCAN_SCREENSHOT')
      if target:
       target=Path(target).resolve();self.assertTrue(target.is_relative_to(ROOT/'artifacts'))
       with target.open('xb') as output:output.write((state/'adjustment-scans.png').read_bytes())
     if entity_history:
      self.assertTrue(report['entity_history_read_only']);self.assertEqual(list(store.db.iterdump()),entity_snapshot[0]);self.assertEqual(entity_transport.calls,2);self.assertIn('adjustment_composite_get' if composite_history else 'adjustment_entity_get',observed_calls)
      target=os.environ.get('SERAPH_ENTITY_HISTORY_SCREENSHOT')
      if target:
       target=Path(target).resolve();self.assertTrue(target.is_relative_to(ROOT/'artifacts'))
       with target.open('xb') as output:output.write((state/'entity-history.png').read_bytes())
     self.assertEqual([tuple(r) for r in store.db.execute('SELECT * FROM jobs ORDER BY rowid')],saved_jobs)
     self.assertEqual({table:[tuple(r) for r in store.db.execute('SELECT * FROM '+table+' ORDER BY rowid')] for table in identity_tables},preserved)
     target=os.environ.get('SERAPH_TASK_SCREENSHOT')
     if target:
      target=Path(target).resolve();self.assertTrue(target.is_relative_to(ROOT/'artifacts'))
      with target.open('xb') as output:output.write((state/'adjustment-tasks.png').read_bytes())
    if knowledge_locks:
     from seraph_platform.knowledge_locks import KnowledgeLocks
     locks=KnowledgeLocks(store);self.assertTrue(report['knowledge_locks_saved_and_reloaded'])
     value=locks.get(owner,scope,target_kind='entity',target_id=ids[0])
     self.assertEqual((value['revision'],value['locked'],value['reason']),(2,False,'Synthetic entity release'))
     values=[locks.get(owner,scope,target_kind='assertion',target_id=c['assertion_id']) for c in claims]
     held=[v for v in values if v['locked']];self.assertEqual(len(held),1);self.assertEqual((held[0]['revision'],held[0]['reason']),(1,'Synthetic assertion hold'))
     self.assertEqual(store.db.execute('SELECT count(*) FROM jobs').fetchone()[0],0)
     self.assertEqual({table:[tuple(r) for r in store.db.execute('SELECT * FROM '+table+' ORDER BY rowid')] for table in identity_tables},preserved)
     target=os.environ.get('SERAPH_LOCK_SCREENSHOT')
     if target:
      target=Path(target).resolve();self.assertTrue(target.is_relative_to(ROOT/'artifacts'))
      with target.open('xb') as output:output.write((state/'knowledge-lock.png').read_bytes())
    if adjustment_settings:
     from seraph_platform.adjustment_policy import AdjustmentPolicy
     policy=AdjustmentPolicy(store).get(owner,scope)
     self.assertTrue(report['adjustment_settings_saved_and_reloaded']);self.assertEqual(policy['revision'],1)
     self.assertEqual(policy['values']['execution'],dict(adjust_at=.9,auto_aliases=False,auto_tags=True,auto_description=True))
     self.assertEqual(policy['values']['high_impact'],dict(rename=True,retype=True,knowledge_revision=False,merge=False,split=False))
     self.assertEqual(store.db.execute('SELECT count(*) FROM jobs').fetchone()[0],0)
     self.assertEqual({table:[tuple(r) for r in store.db.execute('SELECT * FROM '+table+' ORDER BY rowid')] for table in identity_tables},preserved)
     target=os.environ.get('SERAPH_SETTINGS_SCREENSHOT')
     if target:
      target=Path(target).resolve();self.assertTrue(target.is_relative_to(ROOT/'artifacts'))
      with target.open('xb') as output:output.write((state/'adjustment-settings.png').read_bytes())
    if name_aliases:
     from seraph_platform.entity_aliases import EntityAliases
     self.assertTrue(report['name_aliases_saved_and_reloaded'])
     aliases=EntityAliases(store).get(owner,scope,entity_id=ids[0])
     self.assertEqual(aliases['revision'],1);self.assertEqual([r['display_alias'] for r in aliases['aliases']],['Synthetic alias, with comma','合成名称'])
     self.assertEqual({table:[tuple(r) for r in store.db.execute('SELECT * FROM '+table+' ORDER BY rowid')] for table in identity_tables},preserved)
     target=os.environ.get('SERAPH_ALIAS_SCREENSHOT')
     if target:
      target=Path(target).resolve();self.assertTrue(target.is_relative_to(ROOT/'artifacts'))
      with target.open('xb') as output:output.write((state/'name-alias.png').read_bytes())
    target=os.environ.get('SERAPH_GRAPH_SCREENSHOT')
    if target:
     target=Path(target).resolve();self.assertTrue(target.is_relative_to(ROOT/'artifacts'))
     with target.open('xb') as output:output.write((state/'graph.png').read_bytes())
   finally:server.shutdown();thread.join();server.server_close()
