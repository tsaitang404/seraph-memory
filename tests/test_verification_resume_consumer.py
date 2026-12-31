"""Unsent exhausted-generation reports must not block explicitly resumed work."""
from test_schema_fixture import assert_current_schema,without_alias_schema,pre_v101_extraction_fixture
from contextlib import nullcontext
import json,unittest
from pathlib import Path
import test_initial_verification_consumer as fixtures
from seraph_platform.verification_consumer import VerificationConsumer
from seraph_platform.verification_delivery import VerificationDelivery
from seraph_platform.verification_resume import VerificationResume
from seraph_platform.worker import PipelineWorker
from seraph_platform.client import ClientError

class ResumedGenerationConsumerTests(unittest.TestCase):
 def setUp(self):
  self.h=fixtures.InitialVerificationConsumerTests();self.addCleanup(self.h.doCleanups)
  historical=self._testMethodName=='test_schema77_upgrade_preserves_native_receipts_and_reopen_is_read_only'
  with pre_v101_extraction_fixture() if historical else nullcontext():self.h.setUp()
  self.f=self.h.f;self.real=self.h.client
  for _ in range(2):
   task=self.real.call('verification_claim',{});self.real.call('verification_retry',dict(job_id=task['id'],fencing_token=task['fencing_token'],error_code='SYNTHETIC_RETRY'));self.f.now+=100
  real=self.real;outer=self
  class Unsent:
   binding_id=real.binding_id
   scope_id=real.scope_id
   def call(self,name,args):
    if name=='verification_report':outer.sent.append(dict(args));raise ClientError('CLIENT_TRANSPORT_ERROR')
    return real.call(name,args)
  self.sent=[];self.client=Unsent();self.path=Path(self.f.temp.name)/'resumed-generation.db';self.journal=VerificationDelivery(self.path,self.client);self.addCleanup(self.journal.close)
  self.consumer=VerificationConsumer(self.client,self.h.evaluator,delivery=self.journal)
  with self.assertRaises(ClientError):self.consumer.run_once()
  self.pending=self.journal.pending_report();self.assertIsNotNone(self.pending);self.f.now+=61
  self.assertIsNone(self.real.call('verification_claim',{}));self.failed=self.real.call('verification_get',dict(job_id=self.pending['job_id']));self.assertEqual(self.failed['state'],'failed')
 def resume(self,job=None,operation='consumer-resume'):
  job=job or self.failed
  return VerificationResume(self.f.store).apply(self.f.owner,self.f.scope,job['id'],expected_fencing_token=job['fencing_token'],expected_input_digest=job['input_digest'],reason='Operator-only synthetic resumption reason',operation_id=operation,confirm_resume=True)
 def test_resume_retires_old_pending_without_resend_or_remote_changes_then_runs_new_generation(self):
  self.resume();self.journal.close();self.journal=VerificationDelivery(self.path,self.client);self.addCleanup(self.journal.close)
  self.consumer=VerificationConsumer(self.client,self.h.evaluator,delivery=self.journal)
  before=list(self.f.store.db.iterdump());result=PipelineWorker(self.f.store,verification_consumer=self.consumer).step(self.f.owner,self.f.scope)
  self.assertEqual(result['verification']['state'],'retired');self.assertFalse(result['model_called']);self.assertFalse(result['pipeline_work_performed'])
  self.assertEqual(list(self.f.store.db.iterdump()),before);self.assertIsNone(self.journal.pending_report());self.assertEqual(self.h.calls,1);self.assertEqual(len(self.sent),1)
  saved=json.loads(self.journal._db.execute('SELECT receipt FROM deliveries').fetchone()[0]);self.assertEqual(saved,dict(state='retired',job_id=self.pending['job_id'],job_state='resumed',assessment_applied=False))
  replacement=VerificationConsumer(self.real,self.h.evaluator,delivery=self.journal);outcome=replacement.run_once();self.assertEqual(outcome['state'],'reported');self.assertEqual(outcome['job_id'],self.pending['job_id']);self.assertEqual(self.h.calls,2)
  current=self.real.call('verification_get',dict(job_id=outcome['job_id']));self.assertEqual(current['attempts'],4);self.assertGreater(current['fencing_token'],self.pending['fencing_token'])
 def test_actual_receipt_queries_seek_dedicated_indexes_without_sort_or_scan(self):
  self.resume();queries=[];db=self.f.store.db;before=list(db.iterdump());db.set_trace_callback(queries.append)
  try:self.real.call('verification_evidence_status',dict(job_id=self.failed['id']))
  finally:db.set_trace_callback(None)
  for name in ('verification_resumption_events','verification_resumption_receipts'):
   found=[sql for sql in queries if 'INDEXED BY '+name in sql]
   self.assertTrue(found,name)
   for sql in found:
    plan=' '.join(row['detail'] for row in db.execute('EXPLAIN QUERY PLAN '+sql))
    self.assertIn('SEARCH',plan);self.assertIn(name,plan);self.assertNotIn('SCAN',plan);self.assertNotIn('TEMP B-TREE',plan)
  self.assertEqual(list(db.iterdump()),before)
 def test_schema77_upgrade_preserves_native_receipts_and_reopen_is_read_only(self):
  import sqlite3
  from seraph_platform import PlatformStore
  self.resume();path=self.f.store.path.parent/'resume-schema77.db';copy=sqlite3.connect(path);self.f.store.db.backup(copy);without_alias_schema(copy)
  for name in ('verification_resumption_events','verification_resumption_receipts'):copy.execute('DROP INDEX '+name)
  copy.execute("DELETE FROM platform_meta WHERE key='migration_78_digest'");copy.execute("UPDATE platform_meta SET value='77' WHERE key='schema_version'");copy.commit()
  receipts=copy.execute('SELECT * FROM operations ORDER BY workspace_id,principal_id,operation_id').fetchall();copy.close()
  upgraded=PlatformStore(path,clock=self.f.store.clock)
  try:
   assert_current_schema(self,upgraded);self.assertEqual([tuple(r) for r in upgraded.db.execute('SELECT * FROM operations ORDER BY workspace_id,principal_id,operation_id')],receipts)
   before=list(upgraded.db.iterdump());reader=upgraded.open_reader()
   try:
    from seraph_platform.verification_resume_proof import verify_schema
    verify_schema(reader)
   finally:reader.close()
   self.assertEqual(list(upgraded.db.iterdump()),before)
  finally:upgraded.close()
 def test_incomplete78_migration_rolls_back_to77_without_partial_index(self):
  import sqlite3
  from unittest.mock import patch
  from seraph_platform import PlatformStore,PlatformError
  path=self.f.store.path.parent/'resume-rollback77.db';copy=sqlite3.connect(path);self.f.store.db.backup(copy)
  for name in ('verification_resumption_events','verification_resumption_receipts'):copy.execute('DROP INDEX '+name)
  copy.execute("DELETE FROM platform_meta WHERE key='migration_78_digest'");copy.execute("UPDATE platform_meta SET value='77' WHERE key='schema_version'");copy.commit();before=list(copy.iterdump());copy.close()
  read=Path.read_text
  def broken(file,*args,**kwargs):return read(file,*args,**kwargs)+('\nCREATE INDEX incomplete(' if file.name=='migration_v78.sql' else '')
  with patch.object(Path,'read_text',broken),self.assertRaises(PlatformError):PlatformStore(path,clock=self.f.store.clock)
  copy=sqlite3.connect(path)
  try:self.assertEqual(list(copy.iterdump()),before)
  finally:copy.close()
 def test_missing_index_is_rejected_on_store_open(self):
  import sqlite3
  from seraph_platform import PlatformStore,PlatformError
  path=self.f.store.path.parent/'resume-missing-index.db';copy=sqlite3.connect(path);self.f.store.db.backup(copy);copy.execute('DROP INDEX verification_resumption_receipts');copy.commit();copy.close()
  with self.assertRaises(PlatformError) as error:PlatformStore(path,clock=self.f.store.clock)
  self.assertEqual(error.exception.code,'SCHEMA_VERSION')
 def test_status_proof_is_read_only_and_does_not_disclose_operator_reason(self):
  from seraph_platform.tool_outputs import validate
  self.assertNotIn('resumption_proofs',self.real.call('verification_evidence_status',dict(job_id=self.failed['id'])))
  self.resume();before=list(self.f.store.db.iterdump());snapshot=self.real.call('verification_evidence_status',dict(job_id=self.failed['id']))
  validate('verification_evidence_status',snapshot,arguments=dict(scope_id=self.f.scope,job_id=self.failed['id']))
  self.assertEqual(len(snapshot['resumption_proofs']),1);proof=snapshot['resumption_proofs'][0]
  self.assertEqual(proof['previous_fencing_token'],self.pending['fencing_token']);self.assertFalse(proof['previous_generation_applied']);self.assertTrue(proof['native_receipt_checked'])
  self.assertNotIn('Operator-only synthetic resumption reason',json.dumps(snapshot));self.assertEqual(list(self.f.store.db.iterdump()),before)
 def test_new_generation_success_cannot_be_mistaken_for_old_report_application(self):
  self.resume();current=VerificationConsumer(self.real,self.h.evaluator).run_once();self.assertEqual(current['state'],'reported')
  saved=self.real.call('verification_get',dict(job_id=current['job_id']));before=list(self.f.store.db.iterdump())
  result=self.consumer.reconcile_input_change();self.assertEqual(result['state'],'retired');self.assertFalse(result['assessment_applied'])
  self.assertEqual(self.real.call('verification_get',dict(job_id=current['job_id'])),saved);self.assertEqual(list(self.f.store.db.iterdump()),before)
 def test_exact_older_resumption_can_retire_report_after_another_budget_cycle(self):
  self.resume(operation='consumer-resume-first');task=self.real.call('verification_claim',{})
  failed=self.real.call('verification_retry',dict(job_id=task['id'],fencing_token=task['fencing_token'],error_code='SYNTHETIC_STOP',retryable=False))
  self.resume(failed,operation='consumer-resume-second');snapshot=self.real.call('verification_evidence_status',dict(job_id=task['id']))
  self.assertEqual(len(snapshot['resumption_proofs']),2);self.assertEqual(self.consumer.reconcile_input_change()['state'],'retired');self.assertEqual(self.h.calls,1)
 def test_missing_or_malformed_proof_never_discards_local_report(self):
  import copy
  self.resume();real=self.real
  changes=[lambda s:s.pop('resumption_proofs'),lambda s:s['resumption_proofs'][0].update(scope_id='other'),lambda s:s['resumption_proofs'][0].update(input_digest='0'*64),lambda s:s['resumption_proofs'][0].update(previous_generation_applied=True),lambda s:s['resumption_proofs'][0].update(native_receipt_checked=False),lambda s:s['resumption_proofs'][0].update(receipt_sha256='bad'),lambda s:s['resumption_proofs'][0].update(previous_fencing_token=1),lambda s:s['resumption_proofs'][0].update(max_attempts=9)]
  for change in changes:
   class Altered:
    scope_id=real.scope_id
    binding_id=real.binding_id
    def call(self,name,args):
     value=copy.deepcopy(real.call(name,args))
     if name=='verification_evidence_status':change(value)
     return value
   self.consumer.client=Altered();before=list(self.f.store.db.iterdump());result=self.consumer.reconcile_input_change()
   self.assertEqual(result['state'],'unconfirmed');self.assertEqual(self.journal.pending_report(),self.pending);self.assertEqual(list(self.f.store.db.iterdump()),before)
  self.consumer.client=real;self.assertEqual(self.consumer.reconcile_input_change()['state'],'retired')
 def test_corrupt_native_receipt_read_fails_closed_without_modifying_tables(self):
  from unittest.mock import patch
  from seraph_platform import PlatformError
  from seraph_platform.verification import Verification
  self.resume();connection=self.f.store.db;before=list(connection.iterdump())
  class Rows:
   def __init__(self,rows):self.rows=rows
   def fetchall(self):return self.rows
  class Reader:
   def __getattr__(self,key):return getattr(connection,key)
   def execute(self,sql,args=()):
    cursor=connection.execute(sql,args)
    if sql.startswith('SELECT input_digest,result_json FROM operations'):return Rows([dict(r,input_digest='0'*64) for r in cursor.fetchall()])
    return cursor
  with patch.object(self.f.store,'db',Reader()):
   with self.assertRaises(PlatformError) as caught:Verification(self.f.store).evidence_status(self.f.owner,self.f.scope,self.failed['id'])
   self.assertEqual(caught.exception.code,'MAPPING_INTEGRITY')
  self.assertEqual(list(connection.iterdump()),before);self.assertEqual(self.journal.pending_report(),self.pending)
 def test_old_and_new_mcp_protocols_keep_resumption_proof_without_writes(self):
  import http.client
  self.resume();values=[];before=list(self.f.store.db.iterdump())
  for version in ('2025-11-25','2025-03-26'):
   conn=http.client.HTTPConnection('127.0.0.1',self.f.server.server_port,timeout=10)
   try:
    body=dict(jsonrpc='2.0',id='resumption-proof',method='tools/call',params=dict(name='verification_evidence_status',arguments=dict(scope_id=self.f.scope,job_id=self.failed['id'])))
    conn.request('POST','/mcp',json.dumps(body),{'Authorization':'Bearer '+self.f.token,'Content-Type':'application/json','Accept':'application/json, text/event-stream','MCP-Protocol-Version':version})
    response=conn.getresponse();self.assertEqual(response.status,200);result=json.loads(response.read())['result'];self.assertFalse(result['isError'])
    value=json.loads(result['content'][0]['text']);values.append(value)
    if version=='2025-11-25':self.assertEqual(value,result['structuredContent'])
    else:self.assertNotIn('structuredContent',result)
   finally:conn.close()
  self.assertEqual(values[0],values[1]);self.assertEqual(list(self.f.store.db.iterdump()),before)
 def test_actual_host_command_retires_old_report_without_model_preflight_or_resend(self):
  import os,subprocess,sys
  self.resume();self.journal.close()
  root=Path(self.f.temp.name);secret=root/'resumed-api.json';secret.write_text(json.dumps({'secret://agent':self.f.token}));secret.chmod(0o600)
  config=root/'resumed-host.json';config.write_text(json.dumps(dict(endpoint=f'http://127.0.0.1:{self.f.server.server_port}',scope_id=self.f.scope,credential_ref='secret://agent',credential_file=str(secret),delivery_path=str(self.path),model_revision=999)));config.chmod(0o600)
  before=list(self.f.store.db.iterdump());run=subprocess.run([sys.executable,'-B','-W','error::ResourceWarning','-m','seraph_platform.verification_host','--config',str(config),'reconcile-input-change'],capture_output=True,text=True,timeout=20,env={**os.environ,'PYTHONDONTWRITEBYTECODE':'1'})
  self.assertEqual(run.returncode,0,run.stderr);value=json.loads(run.stdout);self.assertEqual(value['state'],'retired');self.assertFalse(value['assessment_applied']);self.assertNotIn(self.f.token,run.stdout+run.stderr)
  self.journal=VerificationDelivery(self.path,self.client);self.addCleanup(self.journal.close);self.assertIsNone(self.journal.pending_report());self.assertEqual(list(self.f.store.db.iterdump()),before);self.assertEqual(self.h.calls,1);self.assertEqual(len(self.sent),1)
 def test_duplicate_wire_proofs_and_broken_guard_observation_never_retire_report(self):
  from unittest.mock import patch
  from seraph_platform import PlatformError
  from seraph_platform.verification import Verification
  self.resume();real=self.real
  class Duplicate:
   scope_id=real.scope_id
   binding_id=real.binding_id
   def call(self,name,args):
    value=real.call(name,args)
    if name=='verification_evidence_status':value['resumption_proofs']*=2
    return value
  self.consumer.client=Duplicate()
  with self.assertRaises(ClientError):self.consumer.reconcile_input_change()
  self.assertEqual(self.journal.pending_report(),self.pending);before=list(self.f.store.db.iterdump())
  with patch('seraph_platform.split_preparation_checkpoint.receipt_ledger_intact',return_value=False):
   with self.assertRaises(PlatformError):Verification(self.f.store).evidence_status(self.f.owner,self.f.scope,self.failed['id'])
  self.assertEqual(list(self.f.store.db.iterdump()),before);self.assertEqual(self.journal.pending_report(),self.pending)

class ResumedAdjudicationConsumerTests(unittest.TestCase):
 def test_privileged_old_report_retires_then_new_generation_applies_exactly_once(self):
  import test_adjudication_consumer as adjudicated
  from seraph_platform.verification_consumer import AdjudicationConsumer
  from seraph_platform.verification_delivery import AdjudicationDelivery
  h=adjudicated.AdjudicationConsumerTests();self.addCleanup(h.doCleanups);h.setUp();h.allow();f=h.f;real=h.client
  for _ in range(2):
   task=real.call('verification_claim',dict(stage='adjudicate'));real.call('verification_retry',dict(job_id=task['id'],fencing_token=task['fencing_token'],error_code='SYNTHETIC_RETRY'));f.now+=100
  sent=[]
  class Unsent:
   binding_id=real.binding_id
   scope_id=real.scope_id
   def call(self,name,args):
    if name=='verification_report':sent.append(dict(args));raise ClientError('CLIENT_TRANSPORT_ERROR')
    return real.call(name,args)
  client=Unsent();journal=AdjudicationDelivery(Path(f.temp.name)/'resumed-adjudication.db',client);self.addCleanup(journal.close);consumer=AdjudicationConsumer(client,h.evaluator,delivery=journal)
  with self.assertRaises(ClientError):consumer.run_once()
  pending=journal.pending_report();self.assertTrue(pending['apply_assessment']);f.now+=61;self.assertIsNone(real.call('verification_claim',dict(stage='adjudicate')))
  failed=real.call('verification_get',dict(job_id=pending['job_id']))
  VerificationResume(f.store).apply(f.owner,f.scope,failed['id'],expected_fencing_token=failed['fencing_token'],expected_input_digest=failed['input_digest'],reason='Synthetic privileged resumption',operation_id='adjudication-resume',confirm_resume=True)
  before=list(f.store.db.iterdump());result=consumer.reconcile_input_change();self.assertEqual(result['state'],'retired');self.assertFalse(result['assessment_applied']);self.assertEqual(list(f.store.db.iterdump()),before)
  self.assertIsNone(journal.pending_report());self.assertEqual(len(sent),1);self.assertEqual(h.calls,1)
  result=AdjudicationConsumer(real,h.evaluator,delivery=journal).run_once();self.assertTrue(result['assessment_applied']);self.assertEqual(h.calls,2)
  current=real.call('verification_get',dict(job_id=failed['id']));self.assertEqual(current['attempts'],4);self.assertEqual(f.store.db.execute('SELECT count(*) FROM review_revisions').fetchone()[0],1)

class ResumptionProofContractTests(unittest.TestCase):
 def setUp(self):
  self.h=ResumedGenerationConsumerTests();self.addCleanup(self.h.doCleanups);self.h.setUp();self.h.resume();self.f=self.h.f
 def test_closed_proof_contract_rejects_forged_identity_generation_budget_and_extra_fields(self):
  import copy
  from seraph_platform.tool_outputs import validate
  from seraph_platform import PlatformError
  value=self.h.real.call('verification_evidence_status',dict(job_id=self.h.failed['id']));args=dict(scope_id=self.f.scope,job_id=self.h.failed['id'])
  for change in (dict(scope_id='foreign'),dict(input_digest='0'*64),dict(previous_generation_applied=True),dict(native_receipt_checked=False),dict(fencing_token=99),dict(max_attempts=7),dict(receipt_sha256='bad'),dict(operator_reason='must-not-forward')):
   bad=copy.deepcopy(value);bad['resumption_proofs'][0].update(change)
   with self.assertRaises(PlatformError):validate('verification_evidence_status',bad,arguments=args)
  bad=copy.deepcopy(value);bad['resumption_proofs']*=2
  with self.assertRaises(PlatformError):validate('verification_evidence_status',bad,arguments=args)
 def test_native_read_budget_and_ambiguous_receipts_fail_instead_of_returning_partial_proofs(self):
  from unittest.mock import patch
  from seraph_platform import PlatformError
  from seraph_platform.verification import Verification
  connection=self.f.store.db;before=list(connection.iterdump())
  class Rows:
   def __init__(self,rows):self.rows=rows
   def fetchall(self):return self.rows
  for variant in ('events','receipts'):
   class Reader:
    def __getattr__(self,key):return getattr(connection,key)
    def execute(self,sql,args=()):
     cursor=connection.execute(sql,args)
     if variant=='events' and sql.startswith('SELECT aggregate_revision,operation_id FROM outbox'):return Rows(cursor.fetchall()*101)
     if variant=='receipts' and sql.startswith('SELECT input_digest,result_json FROM operations'):return Rows(cursor.fetchall()*2)
     return cursor
   with patch.object(self.f.store,'db',Reader()):
    with self.assertRaises(PlatformError) as caught:Verification(self.f.store).evidence_status(self.f.owner,self.f.scope,self.h.failed['id'])
    self.assertEqual(caught.exception.code,'MAPPING_INTEGRITY')
  self.assertEqual(list(connection.iterdump()),before)
