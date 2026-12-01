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


def load_tests(loader,tests,pattern):
    return loader.loadTestsFromTestCase(ConsumerTests)
