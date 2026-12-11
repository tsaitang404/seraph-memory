"""Real authenticated HTTP plus durable report recovery; no provider or remote services."""
import copy,hashlib,json,subprocess,threading,unittest
from pathlib import Path
from unittest.mock import patch
from seraph_platform.client import PlatformClient,ClientError
from seraph_platform.service import Credential,ToolService,local_server
from seraph_platform.verification import Verification
from seraph_platform.verification_consumer import VerificationConsumer
from seraph_platform.verification_delivery import VerificationDelivery
from seraph_platform.evidence_tasks import enqueue
from seraph_platform.worker import PipelineWorker
from seraph_platform.verification_host import run_consumer
import test_endpoint_review_lifecycle as fixtures


class EndpointReviewConsumerTests(unittest.TestCase):
    def setUp(self):
        self.l=fixtures.EndpointReviewLifecycleTests();self.addCleanup(self.l.doCleanups);self.l.setUp();self.l.automated()
        self.f=self.l.f;self.store=self.l.store;self.aid=self.l.aid
        self.store.set_grants(self.f.admin,self.f.agent.principal_id,self.f.scope,['read','work'])
        token='synthetic-endpoint-review-consumer-token'
        credential=Credential(hashlib.sha256(token.encode()).hexdigest(),self.f.agent.principal_id,
            frozenset([self.f.scope]),self.store.clock()+300,permissions=frozenset(['read','work']))
        self.server=local_server(ToolService(self.store,[credential]));self.thread=threading.Thread(
            target=self.server.serve_forever,kwargs={'poll_interval':.01},daemon=True);self.thread.start()
        self.addCleanup(self.close_server)
        self.real=PlatformClient(f'http://127.0.0.1:{self.server.server_port}',self.f.scope,'secret://synthetic-agent',lambda _:token)
        outer=self
        class LostBeforeSend:
            binding_id=outer.real.binding_id;scope_id=outer.real.scope_id
            def call(inner,name,args):
                outer.calls.append(name)
                if name=='verification_report':raise ClientError('CLIENT_TRANSPORT_ERROR')
                return outer.real.call(name,args)
        self.calls=[];self.evaluations=0;self.client=LostBeforeSend()
        self.path=self.store.path.parent/'endpoint-review-reports.db'
        self.journal=VerificationDelivery(self.path,self.client);self.addCleanup(self.journal.close)
        self.consumer=VerificationConsumer(self.client,self.evaluate,delivery=self.journal)
        state=self.l.state()
        with self.store.transaction():
            self.job=enqueue(self.store,self.f.scope,kind='knowledge.verify',dedupe_key='synthetic-consumer-review-check',
                payload=dict(assertion_id=self.aid,assertion_revision=2,review_revision=state['review_revision']),
                input_versions=[dict(type='assertion',id=self.aid,revision=2),dict(type='review',id=self.aid,revision=state['review_revision'])])
        with self.assertRaises(ClientError):self.consumer.run_once()
        self.pending=self.journal.pending_report();self.assertIsNotNone(self.pending)

    def close_server(self):
        self.server.shutdown();self.thread.join(timeout=5);self.server.server_close()

    def evaluate(self,context,evidence,heartbeat):
        self.evaluations+=1
        return dict(outcome='uncertain',confidence=.2,evidence=context['assertion']['evidence'],reason='Synthetic evidence still requires checking')

    def invalidate(self):
        self.l.h.revoke();self.l.h.promotion.apply(self.f.admin,self.f.scope,self.aid)
        return Verification(self.store).evidence_status(self.f.agent,self.f.scope,self.job['id'])

    def test_native_review_change_retires_durable_report_without_resubmission_or_model(self):
        snapshot=self.invalidate();self.assertEqual(snapshot['evidence_binding']['bound_epoch'],snapshot['evidence_binding']['current_epoch'])
        self.assertGreater(snapshot['job']['fencing_token'],self.pending['fencing_token'])
        before=self.store.db.total_changes;result=self.consumer.reconcile_input_change()
        self.assertEqual(result['state'],'superseded');self.assertFalse(result['assessment_applied'])
        self.assertEqual(self.store.db.total_changes,before);self.assertIsNone(self.journal.pending_report())
        self.assertEqual(self.calls.count('verification_report'),1);self.assertEqual(self.evaluations,1)
        saved=json.loads(self.journal._db.execute('SELECT receipt FROM deliveries').fetchone()[0])
        self.assertEqual(saved,result);self.assertIsNone(self.journal._db.execute('SELECT payload FROM deliveries').fetchone()[0])

    def test_restarted_consumer_reconciles_same_private_journal(self):
        self.invalidate();self.journal.close();reopened=VerificationDelivery(self.path,self.real)
        try:
            consumer=VerificationConsumer(self.real,self.evaluate,delivery=reopened)
            self.assertEqual(consumer.reconcile_input_change()['state'],'superseded');self.assertIsNone(reopened.pending_report())
        finally:reopened.close()
        self.assertEqual(self.evaluations,1)

    def test_new_generation_can_run_after_proven_recovery_without_applying_assessment(self):
        self.invalidate();self.consumer.reconcile_input_change()
        replacement=VerificationConsumer(self.real,self.evaluate,delivery=self.journal);result=replacement.run_once()
        self.assertEqual(result['state'],'reported');self.assertNotEqual(result['job_id'],self.pending['job_id'])
        self.assertFalse(result['assessment_applied']);self.assertIsNone(self.l.state()['confidence']);self.assertEqual(self.evaluations,2)

    def test_pipeline_recovery_has_no_other_pipeline_effects_or_model_calls(self):
        self.invalidate();before=self.store.db.total_changes
        result=PipelineWorker(self.store,verification_consumer=self.consumer).step(self.f.admin,self.f.scope)
        self.assertEqual(result['verification']['state'],'superseded');self.assertFalse(result['model_called'])
        self.assertFalse(result['pipeline_work_performed']);self.assertEqual(self.store.db.total_changes,before);self.assertEqual(self.evaluations,1)

    def test_host_loop_recovers_terminal_proof_without_retrying_pending_report(self):
        self.invalidate();events=[]
        class Stop:
            stopped=False
            def is_set(inner):return inner.stopped
            def wait(inner,*args):inner.stopped=True
        before=self.store.db.total_changes
        self.assertEqual(run_consumer(self.consumer,Stop(),emit=events.append),0)
        self.assertEqual([e['state'] for e in events],['superseded','stopped'])
        self.assertEqual(self.evaluations,1);self.assertEqual(self.store.db.total_changes,before)

    def test_running_job_is_not_proof_even_with_changed_digest(self):
        self.l.h.revoke();before=self.store.db.total_changes
        self.assertEqual(self.consumer.reconcile_input_change()['state'],'unconfirmed')
        self.assertEqual(self.journal.pending_report(),self.pending);self.assertEqual(self.store.db.total_changes,before)

    def test_same_or_incomplete_digest_never_retires_report(self):
        original=self.invalidate();binding=original['endpoint_review_binding'];bound=binding['bound_digest']
        variants=[None,{},dict(binding,schema='unknown'),dict(binding,current_digest=bound),dict(binding,current_digest=None),
            dict(binding,current_digest='0'),dict(binding,current_digest=True),dict(binding,current_digest='G'*64),
            dict(binding,bound_digest='1'*64),dict(binding,bound_digest=None)]
        for value in variants:
            with self.subTest(value=value):
                snapshot={**original,'endpoint_review_binding':value}
                with patch.object(self.consumer.client,'call',return_value=snapshot):
                    self.assertEqual(self.consumer.reconcile_input_change()['state'],'unconfirmed')
                self.assertEqual(self.journal.pending_report(),self.pending)

    def test_wrong_terminal_identity_or_lease_fields_keep_report(self):
        original=self.invalidate();job=original['job']
        changes=[dict(id='other'),dict(kind='knowledge.adjudicate'),dict(state='succeeded'),dict(state='failed'),dict(state='cancelled'),
            dict(state='running'),dict(result={}),dict(lease_until=100),dict(fencing_token=True),dict(fencing_token='2'),
            dict(fencing_token=0),dict(fencing_token=2**63),dict(payload={})]
        for change in changes:
            with self.subTest(change=change),patch.object(self.consumer.client,'call',return_value={**original,'job':{**job,**change}}):
                self.assertEqual(self.consumer.reconcile_input_change()['state'],'unconfirmed')
                self.assertEqual(self.journal.pending_report(),self.pending)
        for missing in ('result','lease_until'):
            altered={k:v for k,v in job.items() if k!=missing}
            with patch.object(self.consumer.client,'call',return_value={**original,'job':altered}):
                self.assertEqual(self.consumer.reconcile_input_change()['state'],'unconfirmed')

    def test_bad_envelope_or_transport_failure_preserves_pending(self):
        original=self.invalidate()
        for snapshot in ({},None,dict(original,read_only=1),dict(original,schema='wrong'),dict(original,job=None)):
            with patch.object(self.consumer.client,'call',return_value=snapshot):
                with self.assertRaises(ClientError):self.consumer.reconcile_input_change()
            self.assertEqual(self.journal.pending_report(),self.pending)
        with patch.object(self.consumer.client,'call',side_effect=ClientError('CLIENT_TRANSPORT_ERROR')):
            with self.assertRaises(ClientError):self.consumer.reconcile_input_change()
        self.assertEqual(self.journal.pending_report(),self.pending)

    def test_ambiguous_local_acknowledgement_can_replay_exact_retirement(self):
        self.invalidate();acknowledge=self.journal.acknowledge
        def lost(arguments,receipt):
            acknowledge(arguments,receipt);raise ClientError('SYNTHETIC_LOCAL_RESPONSE_LOST')
        with patch.object(self.journal,'acknowledge',side_effect=lost):
            with self.assertRaises(ClientError):self.consumer.reconcile_input_change()
        self.assertIsNone(self.journal.pending_report());self.assertIsNotNone(self.consumer._pending)
        self.assertEqual(self.consumer.reconcile_input_change()['state'],'superseded')
        self.assertEqual(self.consumer.pending_status(),{'state':'no_pending_report'});self.assertEqual(self.evaluations,1)

    def test_explicit_cli_recovery_is_read_only_and_needs_no_model_network(self):
        self.invalidate()
        from test_verification_host import VerificationHostTests
        root=self.store.path.parent;secrets=root/'review-consumer-secrets.json';config=root/'review-consumer-host.json'
        secrets.write_text(json.dumps({'secret://synthetic-agent':'synthetic-endpoint-review-consumer-token'}));secrets.chmod(0o600)
        config.write_text(json.dumps(dict(endpoint=f'http://127.0.0.1:{self.server.server_port}',scope_id=self.f.scope,
            credential_ref='secret://synthetic-agent',credential_file=str(secrets),delivery_path=str(self.path),model_revision=1,timeout=2)));config.chmod(0o600)
        helper=VerificationHostTests();helper.config=config;before=self.store.db.total_changes
        result=subprocess.run(helper.host_command('reconcile-input-change'),capture_output=True,text=True,timeout=20)
        self.assertEqual(result.returncode,0,result.stderr);self.assertEqual(json.loads(result.stdout)['state'],'superseded')
        self.assertEqual(self.store.db.total_changes,before);self.assertIsNone(self.journal.pending_report());self.assertEqual(self.evaluations,1)


if __name__=='__main__':unittest.main()
