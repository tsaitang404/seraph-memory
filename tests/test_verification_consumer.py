"""Synthetic consumer using real authenticated loopback HTTP, no provider."""
import unittest
from test_hermes_adapter import HermesAdapterTests
from seraph_platform.verification_consumer import VerificationConsumer
from seraph_platform.client import ClientError

class ConsumerTests(unittest.TestCase):
    def setUp(self):
        f=HermesAdapterTests();f.setUp();self.addCleanup(f.doCleanups);self.f=f
        s=f.fixture;s.store.set_grants(s.owner,s.agent.principal_id,s.scope,['read','write','work'])
        source=f.client.call('source_record',dict(system='consumer',external_id='fixture',content='Fictional evidence',operation_id='source'))
        self.ref={'source_id':source['source_id'],'source_revision':1}
        self.claim=f.client.call('assertion_create',dict(body={'text':'Fictional claim'},**self.ref,operation_id='claim'))
        f.client.call('knowledge_feedback',dict(assertion_id=self.claim['assertion_id'],assertion_revision=1,kind='uncertain',reason='Inspect',operation_id='feedback'))
    def evaluator(self,context,evidence,heartbeat):
        self.assertEqual(evidence[0]['content'],'Fictional evidence');heartbeat()
        return {'outcome':'uncertain','confidence':.2,'evidence':[self.ref],'reason':'Independent proof missing'}
    def test_real_consumer_reports_proposal_without_applying_or_promoting(self):
        consumer=VerificationConsumer(self.f.client,self.evaluator)
        result=consumer.run_once();self.assertEqual(result['job_state'],'succeeded');self.assertFalse(result['assessment_applied'])
        self.assertEqual(consumer.run_once(),{'state':'idle'})
        review=self.f.client.call('knowledge_review_get',{'assertion_id':self.claim['assertion_id']})
        self.assertEqual(review['status'],'needs_review')
        self.assertEqual(self.f.fixture.store.db.execute('SELECT count(*) FROM acceptances').fetchone()[0],0)
    def test_evidence_supersession_reconciles_durable_report_over_HTTP_and_next_generation_runs(self):
        from pathlib import Path
        import json
        from seraph_platform.verification_delivery import VerificationDelivery
        from seraph_platform.worker import PipelineWorker
        real=self.f.client;f=self.f.fixture;attempts=[]
        class BeforeSendFailure:
            binding_id=real.binding_id
            scope_id=real.scope_id
            def call(self,name,args):
                if name=='verification_report':attempts.append(args['job_id']);raise ClientError('CLIENT_TRANSPORT_ERROR')
                return real.call(name,args)
        client=BeforeSendFailure();journal=VerificationDelivery(Path(f.temp.name)/'evidence-report.db',client)
        try:
            consumer=VerificationConsumer(client,self.evaluator,delivery=journal)
            with self.assertRaises(ClientError):consumer.run_once()
            pending=consumer.pending_status();self.assertIsNotNone(journal.pending_report())
            extra=real.call('source_record',{'system':'consumer','external_id':'extra','content':'Further fictional evidence','operation_id':'extra-source'})
            real.call('assertion_create',{'body':{'text':'Fictional claim'},'source_id':extra['source_id'],'source_revision':1,'operation_id':'extra-support'})
            before=f.store.db.total_changes;worker=PipelineWorker(f.store,verification_consumer=consumer)
            result=worker.step(f.owner,f.scope)
            self.assertEqual(result['verification']['state'],'superseded');self.assertFalse(result['model_called'])
            self.assertEqual(f.store.db.total_changes,before);self.assertIsNone(journal.pending_report());self.assertEqual(attempts,[pending['job_id']])
            saved=json.loads(journal._db.execute('SELECT receipt FROM deliveries').fetchone()[0]);self.assertEqual(saved['state'],'superseded')
            def evaluate(context,evidence,heartbeat):
                self.assertIn(self.ref,context['assertion']['evidence'])
                return {'outcome':'uncertain','confidence':.2,'evidence':[self.ref],'reason':'Synthetic new context remains uncertain'}
            replacement=VerificationConsumer(real,evaluate,delivery=journal);outcome=replacement.run_once()
            self.assertEqual(outcome['state'],'reported');self.assertNotEqual(outcome['job_id'],pending['job_id'])
            self.assertEqual(f.store.db.execute('SELECT count(*) FROM acceptances').fetchone()[0],0)
        finally:journal.close()

    def test_ambiguous_report_retries_exact_request_without_re_evaluation_or_claim(self):
        real=self.f.client;calls=[]
        class LostResponse:
            lost=True
            def call(self,name,args):
                calls.append((name,args.copy()));result=real.call(name,args)
                if name=='verification_report' and self.lost:self.lost=False;raise ClientError('CLIENT_TRANSPORT_ERROR')
                return result
        evaluations=[]
        def evaluate(*args):evaluations.append(1);return self.evaluator(*args)
        consumer=VerificationConsumer(LostResponse(),evaluate)
        with self.assertRaises(ClientError):consumer.run_once()
        self.assertEqual(consumer.run_once(),{'state':'report_retry_required'})
        result=consumer.retry_report();self.assertEqual(result['job_state'],'succeeded')
        self.assertEqual(len(evaluations),1)
        reports=[args for name,args in calls if name=='verification_report'];self.assertEqual(reports[0],reports[1])
        self.assertEqual(sum(name=='verification_claim' for name,_ in calls),1)
    def test_callback_failure_is_sanitized_and_invalid_output_cannot_apply(self):
        def bad(*_):raise RuntimeError('sensitive provider response')
        result=VerificationConsumer(self.f.client,bad).run_once()
        self.assertEqual(result['reason'],'EVALUATOR_FAILED')
        self.assertNotIn('sensitive',str(result))
        job=self.f.client.call('verification_get',{'job_id':result['job_id']})
        self.assertEqual(job['error_code'],'EVALUATOR_FAILED');self.assertIsNone(job['result'])
    def test_budget_exhaustion_does_not_call_evaluator(self):
        def forbidden(*_):self.fail('Must not evaluate oversized evidence')
        result=VerificationConsumer(self.f.client,forbidden,evidence_bytes=1).run_once()
        self.assertEqual(result['reason'],'EVIDENCE_BUDGET')

    def test_invalid_output_cannot_request_assessment(self):
        def invalid(context,evidence,heartbeat):
            return {'outcome':'verified','confidence':1,'evidence':[self.ref],'reason':'No review','apply_assessment':True}
        result=VerificationConsumer(self.f.client,invalid).run_once()
        self.assertEqual(result['reason'],'EVALUATOR_OUTPUT_INVALID')
        self.assertEqual(self.f.client.call('knowledge_review_get',{'assertion_id':self.claim['assertion_id']})['status'],'needs_review')

    def test_malformed_completion_keeps_exact_report_for_recovery(self):
        real=self.f.client
        class Malformed:
            bad=True
            def call(self,name,args):
                result=real.call(name,args)
                if name=='verification_report' and self.bad:self.bad=False;return {'id':'unrelated','state':'succeeded'}
                return result
        consumer=VerificationConsumer(Malformed(),self.evaluator)
        with self.assertRaises(ClientError):consumer.run_once()
        self.assertEqual(consumer.run_once(),{'state':'report_retry_required'})
        self.assertEqual(consumer.retry_report()['job_state'],'succeeded')

    def test_mismatched_saved_submission_is_not_accepted_as_report_success(self):
        real=self.f.client
        class AlteredReceipt:
            bad=True
            def call(self,name,args):
                result=real.call(name,args)
                if name=='verification_report' and self.bad:
                    self.bad=False;result['result']['submission']['reason']='Different report'
                return result
        consumer=VerificationConsumer(AlteredReceipt(),self.evaluator)
        with self.assertRaises(ClientError):consumer.run_once()
        self.assertEqual(consumer.run_once(),{'state':'report_retry_required'})
        self.assertEqual(consumer.retry_report()['state'],'reported')

    def test_knowledge_changed_during_evaluation_returns_superseded_not_reported(self):
        f=self.f.fixture
        def changed(context,evidence,heartbeat):
            f.store.revise_assertion(f.owner,f.scope,self.claim['assertion_id'],body={'text':'Corrected fictional claim'},**self.ref,expected_revision=1,reason='Correction',operation_id='consumer-correct')
            return self.evaluator(context,evidence,heartbeat)
        consumer=VerificationConsumer(self.f.client,changed)
        result=consumer.run_once();self.assertEqual(result['state'],'superseded')
        self.assertFalse(result['assessment_applied'])
        self.assertEqual(consumer.retry_report(),{'state':'no_pending_report'})
        self.assertEqual(f.store.db.execute("SELECT count(*) FROM jobs WHERE kind='knowledge.adjudicate'").fetchone()[0],0)

    def test_mismatched_evidence_response_never_reaches_evaluator(self):
        real=self.f.client
        class WrongSource:
            def call(self,name,args):
                result=real.call(name,args)
                if name=='source_get':result['source_id']='unrelated-source'
                return result
        def forbidden(*_):self.fail('Unrelated evidence reached evaluator')
        result=VerificationConsumer(WrongSource(),forbidden).run_once()
        self.assertEqual(result['reason'],'EVIDENCE_RESPONSE_INVALID')

    def test_expired_lease_cannot_submit_late_evaluator_result(self):
        def late(context,evidence,heartbeat):
            self.f.fixture.now+=10
            return {'outcome':'verified','confidence':.9,'evidence':[self.ref],'reason':'Late fictional proposal'}
        consumer=VerificationConsumer(self.f.client,late,lease_seconds=1)
        with self.assertRaises(ClientError):consumer.run_once()
        self.assertEqual(consumer.run_once(),{'state':'report_retry_required'})
        self.assertEqual(self.f.fixture.store.db.execute("SELECT count(*) FROM jobs WHERE kind='knowledge.adjudicate'").fetchone()[0],0)
        self.assertEqual(self.f.client.call('knowledge_review_get',{'assertion_id':self.claim['assertion_id']})['status'],'needs_review')

    def test_durable_report_recovers_in_new_process_after_lost_success(self):
        import json,subprocess,sys
        from pathlib import Path
        from seraph_platform.verification_delivery import VerificationDelivery
        real=self.f.client;f=self.f.fixture
        path=Path(f.temp.name)/'verification-delivery.db'
        class Lost:
            binding_id=real.binding_id
            def call(self,name,args):
                result=real.call(name,args)
                if name=='verification_report':raise ClientError('CLIENT_TRANSPORT_ERROR')
                return result
        lost=Lost();journal=VerificationDelivery(path,lost)
        try:
            consumer=VerificationConsumer(lost,self.evaluator,delivery=journal)
            with self.assertRaises(ClientError):consumer.run_once()
            self.assertEqual(journal.status()['pending'],1)
        finally:journal.close()
        script="""import json,sys,os
from pathlib import Path
site=os.environ.get('SERAPH_PLATFORM_TEST_SITE')
if site:sys.path.insert(0,site)
import seraph_platform
if site:assert Path(seraph_platform.__file__).resolve().is_relative_to(Path(site).resolve())
from seraph_platform.client import PlatformClient
from seraph_platform.verification_delivery import VerificationDelivery
from seraph_platform.verification_consumer import VerificationConsumer
v=json.load(sys.stdin)
client=PlatformClient(v['endpoint'],v['scope'],'secret://agent',lambda _:v['token'])
journal=VerificationDelivery(v['path'],client)
def forbidden(*_):raise AssertionError('Evaluator must not run during recovery')
try:
 c=VerificationConsumer(client,forbidden,delivery=journal)
 assert c.run_once()=={'state':'report_retry_required'}
 r=c.retry_report();assert r['state']=='reported' and not r['assessment_applied']
 assert journal.status()['pending']==0
 print(json.dumps(r))
finally:journal.close()
"""
        run=subprocess.run([sys.executable,'-B','-c',script],input=json.dumps({'endpoint':f'http://127.0.0.1:{f.server.server_port}','scope':f.scope,'token':f.token,'path':str(path)}),text=True,capture_output=True,timeout=15)
        self.assertEqual(run.returncode,0,run.stderr)
        self.assertEqual(json.loads(run.stdout)['job_state'],'succeeded')
        reopened=VerificationDelivery(path,real)
        try:self.assertIsNone(reopened.pending_report());self.assertEqual(reopened.status()['total'],1)
        finally:reopened.close()
        self.assertNotIn(f.token,path.read_bytes().decode('latin1'))
        self.assertEqual(f.store.db.execute("SELECT count(*) FROM jobs WHERE kind='knowledge.adjudicate'").fetchone()[0],1)

    def test_journal_failure_prevents_network_report_even_on_explicit_retry(self):
        real=self.f.client;calls=[]
        class Recording:
            binding_id=real.binding_id
            def call(self,name,args):calls.append(name);return real.call(name,args)
        class FailedJournal:
            binding_id=real.binding_id
            def pending_report(self):return None
            def enqueue_report(self,args):raise OSError('Synthetic journal unavailable')
        consumer=VerificationConsumer(Recording(),self.evaluator,delivery=FailedJournal())
        with self.assertRaises(OSError):consumer.run_once()
        with self.assertRaises(OSError):consumer.retry_report()
        self.assertNotIn('verification_report',calls)
        self.assertEqual(self.f.fixture.store.db.execute("SELECT count(*) FROM jobs WHERE kind='knowledge.adjudicate'").fetchone()[0],0)

    def test_journal_binding_and_private_file_requirements(self):
        from pathlib import Path
        from seraph_platform.client import PlatformClient
        from seraph_platform.verification_delivery import VerificationDelivery
        f=self.f.fixture;path=Path(f.temp.name)/'report-private.db'
        journal=VerificationDelivery(path,self.f.client);journal.close()
        other=PlatformClient(f'http://127.0.0.1:{f.server.server_port}',f.scope,'secret://different-reference',lambda _:f.token)
        with self.assertRaises(ClientError):VerificationDelivery(path,other)
        path.chmod(0o644)
        with self.assertRaises(ClientError):VerificationDelivery(path,self.f.client)

    def test_reconciliation_reads_saved_report_without_resubmission(self):
        real=self.f.client;calls=[]
        class Lost:
            def call(self,name,args):
                calls.append(name);result=real.call(name,args)
                if name=='verification_report':raise ClientError('CLIENT_TRANSPORT_ERROR')
                return result
        consumer=VerificationConsumer(Lost(),self.evaluator)
        with self.assertRaises(ClientError):consumer.run_once()
        self.assertEqual(consumer.reconcile_report()['state'],'reported')
        self.assertEqual(calls.count('verification_report'),1)
        self.assertEqual(consumer.pending_status(),{'state':'no_pending_report'})

    def test_explicit_abandon_only_retires_local_intent_and_is_audited(self):
        from pathlib import Path
        import json
        from seraph_platform.verification_delivery import VerificationDelivery
        real=self.f.client;f=self.f.fixture
        class BeforeSendFailure:
            binding_id=real.binding_id
            def call(self,name,args):
                if name=='verification_report':raise ClientError('CLIENT_TRANSPORT_ERROR')
                return real.call(name,args)
        client=BeforeSendFailure();journal=VerificationDelivery(Path(f.temp.name)/'abandon.db',client)
        try:
            consumer=VerificationConsumer(client,self.evaluator,delivery=journal)
            with self.assertRaises(ClientError):consumer.run_once()
            pending=consumer.pending_status()
            self.assertEqual(consumer.reconcile_report()['state'],'unconfirmed')
            args=dict(expected_job_id=pending['job_id'],expected_fencing_token=pending['fencing_token'],reason='Explicitly retire local retry')
            with self.assertRaises(ClientError):consumer.abandon_report(**args)
            with self.assertRaises(ClientError):consumer.abandon_report(**{**args,'expected_job_id':'different'},confirm_abandon=True)
            original=journal.pending_report()
            stale_consumer=VerificationConsumer(client,self.evaluator,delivery=journal)
            result=consumer.abandon_report(**args,confirm_abandon=True)
            self.assertFalse(result['remote_task_cancelled']);self.assertIsNone(result['report_saved'])
            self.assertIsNone(journal.pending_report())
            with self.assertRaises(ClientError) as retired:stale_consumer.retry_report()
            self.assertEqual(retired.exception.code,'DELIVERY_REPORT_RETIRED')
            receipt=json.loads(journal._db.execute('SELECT receipt FROM deliveries').fetchone()[0])
            self.assertEqual(receipt['reason'],args['reason'])
            with self.assertRaises(ClientError):journal.acknowledge(original,{'state':'reported','job_id':pending['job_id'],'job_state':'succeeded','assessment_applied':False})
            self.assertEqual(json.loads(journal._db.execute('SELECT receipt FROM deliveries').fetchone()[0]),receipt)
            self.assertEqual(real.call('verification_get',{'job_id':pending['job_id']})['state'],'running')
        finally:journal.close()

    def test_confirmed_remote_report_requires_reconcile_instead_of_abandon(self):
        real=self.f.client
        class Lost:
            def call(self,name,args):
                result=real.call(name,args)
                if name=='verification_report':raise ClientError('CLIENT_TRANSPORT_ERROR')
                return result
        consumer=VerificationConsumer(Lost(),self.evaluator)
        with self.assertRaises(ClientError):consumer.run_once()
        pending=consumer.pending_status()
        with self.assertRaises(ClientError):consumer.abandon_report(expected_job_id=pending['job_id'],expected_fencing_token=pending['fencing_token'],reason='Must reconcile',confirm_abandon=True)
        self.assertEqual(consumer.reconcile_report()['state'],'reported')

    def test_consumer_fetches_bounded_counterpart_evidence_but_reports_only_own_refs(self):
        real=self.f.client
        other=real.call('source_record',{'system':'counter-source','external_id':'other','content':'Fictional counterevidence','operation_id':'counter-source'})
        class ContextClient:
            def call(self,name,args):
                result=real.call(name,args)
                if name=='verification_context':
                    result['counterparts']=[{'record':{'evidence':[{'source_id':other['source_id'],'source_revision':1}]}}]
                return result
        def evaluate(context,evidence,heartbeat):
            self.assertEqual({s['source_id'] for s in evidence},{self.ref['source_id'],other['source_id']})
            return {'outcome':'uncertain','confidence':.2,'evidence':[self.ref],'reason':'Counterevidence requires independent review'}
        result=VerificationConsumer(ContextClient(),evaluate).run_once()
        report=real.call('verification_get',{'job_id':result['job_id']})
        self.assertEqual(report['result']['submission']['evidence'],[self.ref])
        self.assertFalse(report['result']['applied'])


def load_tests(loader,tests,pattern):
    return loader.loadTestsFromTestCase(ConsumerTests)
