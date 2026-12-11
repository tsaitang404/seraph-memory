"""Cross-assertion native lineage is sealed, bounded and never an extra vote."""
import copy,sqlite3,unittest
from contextlib import closing
from unittest.mock import patch
from seraph_platform import PlatformStore,PlatformError
from seraph_platform.core import digest,encode
from seraph_platform.evidence_coalescence import KIND,SCHEMA
from seraph_platform.evidence_inheritance import EvidenceInheritance
from seraph_platform.evidence_contributions import EvidenceContributions
from seraph_platform.evidence_propagation import EvidencePropagation
from seraph_platform.read_evidence_index import ReadEvidenceIndex
import test_retrieval as fixtures

class EvidenceCoalescenceTests(unittest.TestCase):
 def setUp(self):
  self.f=fixtures.RetrievalTests();self.addCleanup(self.f.doCleanups);self.f.setUp();f=self.f;self.store=f.store
  self.ids=[f.store.create_entity(f.admin,f.scope,namespace='cross-evidence',external_key=str(i),type_key='host',name='Synthetic entity',operation_id='cross-entity-'+str(i))['entity_id'] for i in range(2)]
  self.source=f.store.record_source(f.admin,f.scope,system='synthetic.cross-support',external_id='same-source',content='Synthetic retained original source',operation_id='cross-source')['source_id'];self.aids=[]
  for i,entity in enumerate(self.ids):self.aids.append(f.store.create_assertion(f.admin,f.scope,body=dict(text='Synthetic original assertion',kind='fact',subject_id=entity,predicate='state',object_value={'type':'string','value':'ready'}),source_id=self.source,source_revision=1,operation_id='cross-original-'+str(i))['assertion_id'])
  self.target=self.aids[1];self.body=f.store.get_assertion(f.admin,f.scope,self.target)['body'];f.store.accept(f.admin,f.scope,self.target,assertion_revision=1,expected_assertion_revision=1,expected_acceptance_revision=0,reason='Synthetic old L3 history',operation_id='cross-old-l3');self.roots=sorted(r[0] for r in f.store.db.execute('SELECT id FROM evidence_contributions'))
  f.store.revise_assertion(f.admin,f.scope,self.target,body=self.body,source_id=self.source,source_revision=1,expected_revision=1,reason='Synthetic native candidate fixture',operation_id='cross-child');self.child=f.store.db.execute("SELECT id FROM evidence_contributions WHERE operation_id='cross-child'").fetchone()[0];self.workspace=f.store._admin(f.admin)['workspace_id']
 def request(self):
  members=[dict(assertion_id=aid,assertion_revision=1,body_digest=digest(self.store.get_assertion(self.f.admin,self.f.scope,aid,1)['body'])) for aid in self.aids]
  return dict(scope_id=self.f.scope,target_assertion_id=self.target,from_revision=1,to_revision=2,child_body_digest=digest(self.body),members=members,preparation_digest='0'*64,decision_digest='1'*64,assessment_digest='2'*64,registrations=[dict(contribution_id=self.child,source_id=self.source,source_revision=1,parent_ids=self.roots,root_ids=self.roots,root_count=2,roots_digest=digest(self.roots),attribution_known=True)],reason='Synthetic native cross-assertion lineage registration')
 def register(self,*,seal=True,mutate=None,kind=KIND):
  request=self.request()
  if mutate:mutate(request)
  def effect():
   self.store.db.execute('INSERT INTO evidence_coalescence_derivations VALUES (?,?,?,?,?,?,?,?)',(self.child,self.f.scope,self.workspace,self.f.admin.principal_id,'cross-register',1,request['reason'],float(self.store.clock())))
   for root in self.roots:self.store.db.execute('INSERT INTO evidence_coalescence_roots VALUES (?,?,?)',(self.child,self.f.scope,root))
   if seal:self.store.db.execute('INSERT INTO evidence_coalescence_seals VALUES (?,?,?,?,?,?,?)',(self.child,self.f.scope,2,digest(self.roots),self.f.admin.principal_id,'cross-register',float(self.store.clock())))
   return dict(schema=SCHEMA,scope_id=self.f.scope,request=request,history_retained=True,knowledge_accepted=False,independent_support_created=False)
  return self.store._command(self.f.admin,self.f.scope,'accept','cross-register',kind,request,effect)
 def state(self):return EvidenceInheritance(self.store).inspect(self.f.admin,self.f.scope,contribution_id=self.child)
 def evidence(self):return self.store.get_assertion(self.f.admin,self.f.scope,self.target,2)['evidence']
 def snapshot(self):return list(self.store.db.iterdump())
 def withdraw_fixture(self,root):
  operation='cross-root-stop-'+root
  def effect():
   self.store.db.execute('INSERT INTO evidence_contribution_withdrawals VALUES (?,?,?,?,?,?,?,?)',(root,self.workspace,self.f.scope,self.f.admin.principal_id,operation,'0'*64,'Synthetic root withdrawal marker',float(self.store.clock())))
   return dict(root_id=root,fixture_only=True)
  return self.store._command(self.f.admin,self.f.scope,'accept',operation,'synthetic.cross-root-stop',{},effect)
 def test_verified_cross_roots_are_retained_without_new_independent_support(self):
  before={t:[tuple(r) for r in self.store.db.execute('SELECT * FROM '+t)] for t in ('assertion_revisions','assertion_evidence','evidence_contributions','acceptances','acceptance_history')};self.register();state=self.state();self.assertEqual(state['roots'],self.roots);self.assertEqual(state['active_roots'],self.roots);self.assertEqual(set(state['original_assertion_ids']),set(self.aids));self.assertEqual(state['derivation_kind'],'coalescence');self.assertEqual(len(self.evidence()),1)
  for table,rows in before.items():self.assertEqual(rows,[tuple(r) for r in self.store.db.execute('SELECT * FROM '+table)])
  with closing(PlatformStore(self.store.path,clock=self.store.clock)) as other:self.assertEqual(EvidenceInheritance(other).inspect(self.f.admin,self.f.scope,contribution_id=self.child),state)
 def test_withdrawn_original_root_is_not_replaced_by_derived_child_as_new_vote(self):
  self.register();self.withdraw_fixture(self.roots[0]);self.assertEqual(self.state()['active_roots'],self.roots[1:]);self.assertEqual(len(self.evidence()),1);self.withdraw_fixture(self.roots[1]);self.assertEqual(self.state()['active_roots'],[]);self.assertEqual(self.evidence(),[]);self.assertEqual(self.store.db.execute('SELECT count(*) FROM assertion_evidence WHERE assertion_id=? AND assertion_revision=2',(self.target,)).fetchone()[0],1)
 def test_missing_seal_or_wrong_receipt_is_unproven_not_ordinary_support(self):
  self.register(seal=False);self.assertEqual(self.evidence(),[])
  with self.assertRaises(PlatformError):self.state()
  value=EvidenceContributions(self.store).get(self.f.admin,self.f.scope,self.target,assertion_revision=2)['items'][0];self.assertEqual(value['inheritance']['status'],'unproven');self.assertIsNone(value['inheritance']['effective_root_count'])
 def test_wrong_native_kind_cannot_authenticate_registration(self):
  self.register(kind='synthetic.foreign-registration');self.assertEqual(self.evidence(),[])
  with self.assertRaises(PlatformError):self.state()
 def test_request_root_or_member_tampering_does_not_enable_evidence(self):
  self.register(mutate=lambda r:r['registrations'][0].update(root_ids=[self.roots[0]]));self.assertEqual(self.evidence(),[])
  with self.assertRaises(PlatformError):self.state()
 def test_all_ledger_rows_reject_update_delete_and_replace(self):
  self.register()
  for table in ('evidence_coalescence_derivations','evidence_coalescence_roots','evidence_coalescence_seals'):
   for sql in ('UPDATE '+table+' SET scope_id=scope_id','DELETE FROM '+table,'INSERT OR REPLACE INTO '+table+' SELECT * FROM '+table):
    before=self.snapshot()
    with self.assertRaises(sqlite3.IntegrityError),self.store.transaction():self.store.db.execute(sql)
    self.assertEqual(before,self.snapshot())
 def test_derived_child_cannot_be_reclassified_as_original_withdrawal_authority(self):
  self.register()
  from seraph_platform.evidence_root_authority import native_original
  with self.store.transaction(read_only=True):proof=native_original(self.store,self.f.scope,self.child)
  self.assertFalse(proof['supported']);self.assertIn('DERIVED_CONTRIBUTION_IS_NOT_ORIGINAL',proof['reason_codes'])
 def test_old_composition_and_propagation_require_explicit_cross_assertion_handler(self):
  self.register()
  with self.assertRaises(PlatformError) as caught:EvidenceInheritance(self.store).plan(self.f.admin,self.f.scope,assertion_id=self.target,from_revision=2)
  self.assertEqual(caught.exception.code,'EVIDENCE_COALESCENCE_REVIEW_REQUIRED');api=EvidencePropagation(self.store);plan=api.preview(self.f.admin,self.f.scope,contribution_id=self.roots[0]);self.assertIn('CROSS_ASSERTION_PROPAGATION_REQUIRED',plan['blockers']);before=self.snapshot()
  with self.assertRaises(PlatformError):api.apply(self.f.admin,self.f.scope,contribution_id=self.roots[0],preview_digest=plan['preview_digest'],reason='Synthetic guarded propagation',operation_id='cross-propagate-not-ready',confirm_withdraw=True)
  self.assertEqual(before,self.snapshot())
 def test_schema_guard_loss_and_reader_budget_never_fall_back_to_direct_support(self):
  self.register()
  with patch('seraph_platform.evidence_inheritance.MAX_ROWS',2):self.assertEqual(self.evidence(),[])
  index=ReadEvidenceIndex(self.store);self.assertTrue(index.rebuild()['certified']);self.store.db.execute('DROP TRIGGER evidence_coalescence_roots_no_delete');self.assertEqual(self.evidence(),[]);self.assertFalse(index.audit()['tracking_intact']);self.assertFalse(index.audit()['certified'])
  with self.assertRaises(PlatformError):PlatformStore(self.store.path,clock=self.store.clock)
 def test_read_metadata_invalidation_tracks_seals_receipts_and_original_withdrawals(self):
  index=ReadEvidenceIndex(self.store);self.assertTrue(index.rebuild()['certified']);self.register();self.assertFalse(index.audit()['checkpoint_current']);self.assertTrue(index.rebuild()['certified']);self.withdraw_fixture(self.roots[0]);self.assertFalse(index.audit()['checkpoint_current']);self.assertTrue(index.rebuild()['certified'])
 def test_public_contribution_metadata_names_cross_assertion_origins(self):
  self.register();value=EvidenceContributions(self.store).get(self.f.admin,self.f.scope,self.target,assertion_revision=2)['items'][0]['inheritance'];self.assertEqual(value['status'],'verified');self.assertTrue(value['cross_assertion']);self.assertEqual(set(value['original_assertion_ids']),set(self.aids));self.assertFalse(value['independent_support_proven'])

 def test_multigeneration_cross_lineage_flattens_original_roots_and_is_depth_bounded(self):
  self.register();f=self.f;entity=self.store.create_entity(f.admin,f.scope,namespace='cross-evidence',external_key='third',type_key='host',name='Synthetic third entity',operation_id='cross-third-entity')['entity_id'];third=self.store.create_assertion(f.admin,f.scope,body=dict(self.body,subject_id=entity),source_id=self.source,source_revision=1,operation_id='cross-third-original')['assertion_id'];root=self.store.db.execute("SELECT id FROM evidence_contributions WHERE operation_id='cross-third-original'").fetchone()[0]
  self.store.revise_assertion(f.admin,f.scope,self.target,body=self.body,source_id=self.source,source_revision=1,expected_revision=2,reason='Synthetic next native candidate fixture',operation_id='cross-next-child');child=self.store.db.execute("SELECT id FROM evidence_contributions WHERE operation_id='cross-next-child'").fetchone()[0];roots=sorted(self.roots+[root]);request=self.request();request.update(from_revision=2,to_revision=3,members=[dict(assertion_id=self.target,assertion_revision=2,body_digest=digest(self.body)),dict(assertion_id=third,assertion_revision=1,body_digest=digest(dict(self.body,subject_id=entity)))],registrations=[dict(contribution_id=child,source_id=self.source,source_revision=1,parent_ids=[self.child,root],root_ids=roots,root_count=3,roots_digest=digest(roots),attribution_known=True)])
  def effect():
   self.store.db.execute('INSERT INTO evidence_coalescence_derivations VALUES (?,?,?,?,?,?,?,?)',(child,f.scope,self.workspace,f.admin.principal_id,'cross-register-next',2,request['reason'],float(self.store.clock())))
   for key in roots:self.store.db.execute('INSERT INTO evidence_coalescence_roots VALUES (?,?,?)',(child,f.scope,key))
   self.store.db.execute('INSERT INTO evidence_coalescence_seals VALUES (?,?,?,?,?,?,?)',(child,f.scope,3,digest(roots),f.admin.principal_id,'cross-register-next',float(self.store.clock())))
   return dict(schema=SCHEMA,scope_id=f.scope,request=request,history_retained=True,knowledge_accepted=False,independent_support_created=False)
  self.store._command(f.admin,f.scope,'accept','cross-register-next',KIND,request,effect);state=EvidenceInheritance(self.store).inspect(f.admin,f.scope,contribution_id=child);self.assertEqual(state['roots'],roots);self.assertEqual(len(state['original_assertion_ids']),3)
  with patch('seraph_platform.evidence_coalescence.MAX_DEPTH',1):self.assertEqual(self.store.get_assertion(f.admin,f.scope,self.target,3)['evidence'],[])
  self.withdraw_fixture(self.roots[0]);self.assertNotIn(self.roots[0],EvidenceInheritance(self.store).inspect(f.admin,f.scope,contribution_id=child)['active_roots'])
 def test_derived_contribution_cannot_gain_a_second_classic_derivation_kind(self):
  self.register();before=self.snapshot()
  with self.assertRaises(sqlite3.IntegrityError),self.store.transaction():self.store.db.execute('INSERT INTO evidence_identity_derivations VALUES (?,?,?,?,?,?,?)',(self.child,self.f.scope,1,self.f.admin.principal_id,'cross-register','Synthetic forbidden dual interpretation',float(self.store.clock())))
  self.assertEqual(before,self.snapshot())
 def test_malformed_native_request_fails_closed_without_raw_python_errors(self):
  self.register(mutate=lambda request:request.update(target_assertion_id={'invalid':'shape'}));self.assertEqual(self.evidence(),[])
  with self.assertRaises(PlatformError) as caught:self.state()
  self.assertEqual(caught.exception.code,'EVIDENCE_COALESCENCE_UNPROVEN')

 def test_three_authenticated_mcp_versions_return_cross_provenance_without_writes(self):
  import hashlib,secrets,threading,http.client,json
  from seraph_platform.service import Credential,ToolService,local_server
  from seraph_platform.mcp import VERSIONS
  self.register();token=secrets.token_urlsafe(32);credential=Credential(hashlib.sha256(token.encode()).hexdigest(),self.f.agent.principal_id,frozenset({self.f.scope}),self.store.clock()+60,permissions=frozenset({'read'}));server=local_server(ToolService(self.store,[credential]));thread=threading.Thread(target=server.serve_forever,kwargs={'poll_interval':.01},daemon=True);thread.start();before=self.snapshot();values=[]
  try:
   for version in VERSIONS:
    connection=http.client.HTTPConnection('127.0.0.1',server.server_port,timeout=5)
    try:
     connection.request('POST','/mcp',json.dumps({'jsonrpc':'2.0','id':'cross-lineage','method':'tools/call','params':{'name':'evidence_contributions_get','arguments':{'scope_id':self.f.scope,'assertion_id':self.target,'assertion_revision':2}}}),{'Authorization':'Bearer '+token,'Content-Type':'application/json','Accept':'application/json, text/event-stream','MCP-Protocol-Version':version});response=connection.getresponse();value=json.loads(response.read());self.assertEqual(response.status,200);self.assertFalse(value['result']['isError']);metadata=json.loads(value['result']['content'][0]['text'])['items'][0]['inheritance'];self.assertTrue(metadata['cross_assertion']);self.assertEqual(set(metadata['original_assertion_ids']),set(self.aids));self.assertFalse(metadata['independent_support_proven']);values.append(metadata)
    finally:connection.close()
  finally:server.shutdown();server.server_close();thread.join(2)
  self.assertTrue(all(v==values[0] for v in values));self.assertEqual(before,self.snapshot())
