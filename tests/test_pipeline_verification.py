"""Explicit same-scope pipeline/consumer composition; local synthetic providers only."""
import unittest
import test_verification_model as model_fixture
from test_pipeline_worker import PipelineTransport
from seraph_platform.worker import PipelineWorker
from seraph_platform.verification_consumer import VerificationConsumer
from seraph_platform.client import ClientError
from seraph_platform import PlatformError

class PipelineVerificationTests(unittest.TestCase):
    def setUp(self):
        self.f=model_fixture.VerificationModelTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.native=self.f.f.f.fixture;self.client=self.f.f.f.client
    def worker(self,consumer):
        return PipelineWorker(self.native.store,transport=PipelineTransport(),verification_consumer=consumer)
    def step(self,worker):return worker.step(self.native.owner,self.native.scope)
    def test_pipeline_and_real_consumer_keep_proposal_separate_from_assessment(self):
        result=self.step(self.worker(VerificationConsumer(self.client,self.f.adapter())))
        self.assertEqual(result['state'],'stepped')
        self.assertEqual(result['verification']['state'],'reported')
        self.assertFalse(result['verification']['assessment_applied'])
        self.assertEqual(self.native.store.db.execute('SELECT count(*) FROM acceptances').fetchone()[0],0)
    def test_pending_report_blocks_before_any_pipeline_effect_or_model_call(self):
        consumer=VerificationConsumer(self.client,self.f.adapter())
        consumer._pending={'job_id':'synthetic-pending','fencing_token':1}
        before=self.native.store.db.total_changes
        result=self.step(self.worker(consumer))
        self.assertEqual(result['reason'],'VERIFICATION_REPORT_PENDING')
        self.assertEqual(self.native.store.db.total_changes,before)
        self.assertFalse(hasattr(self.f,'request'))
    def test_proven_evidence_supersession_retires_pending_before_any_new_model_work(self):
        consumer=VerificationConsumer(self.client,self.f.adapter());consumer._pending={'job_id':'synthetic-fenced','fencing_token':1}
        reads=[]
        def reconcile():
            reads.append('read');consumer._pending=None
            return {'state':'superseded','job_id':'synthetic-fenced','job_state':'superseded','assessment_applied':False}
        consumer.reconcile_evidence_change=reconcile
        before=self.native.store.db.total_changes;result=self.step(self.worker(consumer))
        self.assertEqual(result['state'],'stepped');self.assertEqual(result['verification']['state'],'superseded')
        self.assertFalse(result['model_called']);self.assertFalse(result['pipeline_work_performed'])
        self.assertEqual(self.native.store.db.total_changes,before);self.assertEqual(reads,['read'])
        self.assertEqual(consumer.pending_status(),{'state':'no_pending_report'})

    def test_mismatched_scope_refuses_before_pipeline_work(self):
        consumer=VerificationConsumer(self.client,self.f.adapter())
        consumer.client.scope_id='another-scope'
        before=self.native.store.db.total_changes
        with self.assertRaises(PlatformError):self.step(self.worker(consumer))
        self.assertEqual(self.native.store.db.total_changes,before)
    def test_injected_consumer_does_not_override_disabled_pipeline_model_network(self):
        consumer=VerificationConsumer(self.client,self.f.adapter())
        result=self.step(PipelineWorker(self.native.store,verification_consumer=consumer))
        self.assertNotIn('verification',result)
        self.assertEqual(result['reason'],'MODEL_DISABLED')
        self.assertFalse(hasattr(self.f,'request'))
        self.assertEqual(self.native.store.db.execute("SELECT count(*) FROM jobs WHERE kind='knowledge.verify' AND state='running'").fetchone()[0],0)
    def test_lost_report_stops_next_cycle_until_explicit_original_report_recovery(self):
        real=self.client
        class Lost:
            scope_id=real.scope_id
            binding_id=real.binding_id
            def call(self,name,args):
                result=real.call(name,args)
                if name=='verification_report':raise ClientError('CLIENT_TRANSPORT_ERROR')
                return result
        consumer=VerificationConsumer(Lost(),self.f.adapter());worker=self.worker(consumer)
        result=self.step(worker)
        self.assertEqual(result['reason'],'VERIFICATION_REPORT_PENDING')
        self.assertTrue(result['pipeline_effects_committed'])
        before=self.native.store.db.total_changes
        self.assertEqual(self.step(worker)['reason'],'VERIFICATION_REPORT_PENDING')
        self.assertEqual(self.native.store.db.total_changes,before)
        consumer.client=real
        self.assertEqual(consumer.retry_report()['state'],'reported')
        self.assertEqual(consumer.pending_status()['state'],'no_pending_report')
