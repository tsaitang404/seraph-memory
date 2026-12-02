"""Malformed receipt types must not retire an exact durable report intent."""
import copy
from contextlib import closing
from pathlib import Path
import unittest
import test_verification_consumer as fixtures
from seraph_platform.client import ClientError
from seraph_platform.verification_consumer import VerificationConsumer, _same_json
from seraph_platform.verification_delivery import VerificationDelivery


class VerificationReceiptTypeTests(unittest.TestCase):
    def setUp(self):
        self.h=fixtures.ConsumerTests();self.h.setUp();self.addCleanup(self.h.doCleanups)

    def exercise(self,mutate):
        h=self.h;real=h.f.client;calls=[];evaluations=[]
        class AlteredReceipt:
            binding_id=real.binding_id
            scope_id=real.scope_id
            def call(self,name,args):
                calls.append(name);result=real.call(name,args)
                if name=='verification_report':
                    result=copy.deepcopy(result);mutate(result)
                return result
        client=AlteredReceipt();path=Path(h.f.fixture.temp.name)/'receipt-types.db'
        def evaluate(context,evidence,heartbeat):
            evaluations.append(1)
            return {'outcome':'uncertain','confidence':1,'evidence':[h.ref],'reason':'Synthetic bounded proposal'}
        with closing(VerificationDelivery(path,client)) as journal:
            consumer=VerificationConsumer(client,evaluate,delivery=journal)
            with self.assertRaises(ClientError) as error:consumer.run_once()
            self.assertEqual(error.exception.code,'CLIENT_RESPONSE_INVALID')
            pending=journal.pending_report();self.assertIsNotNone(pending)
            self.assertEqual(type(pending['fencing_token']),int)
            self.assertEqual(type(pending['confidence']),int)
            self.assertEqual(type(pending['evidence'][0]['source_revision']),int)
            self.assertIs(pending['apply_assessment'],False)
            job=real.call('verification_get',{'job_id':pending['job_id']})
            self.assertEqual(job['state'],'succeeded');self.assertIs(job['result']['applied'],False)
        with closing(VerificationDelivery(path,real)) as journal:
            consumer=VerificationConsumer(real,lambda *_:self.fail('Recovery reran evaluator'),delivery=journal)
            self.assertEqual(consumer.run_once(),{'state':'report_retry_required'})
            self.assertEqual(consumer.reconcile_report()['state'],'reported')
            self.assertIsNone(journal.pending_report())
        self.assertEqual(evaluations,[1]);self.assertEqual(calls.count('verification_claim'),1)
        self.assertEqual(calls.count('verification_report'),1)
        db=h.f.fixture.store.db
        self.assertEqual(db.execute("SELECT COUNT(*) FROM jobs WHERE kind='knowledge.adjudicate'").fetchone()[0],1)
        self.assertEqual(db.execute('SELECT COUNT(*) FROM acceptances').fetchone()[0],0)

    def test_boolean_fence_cannot_retire_durable_report(self):
        self.exercise(lambda r:r.__setitem__('fencing_token',True))

    def test_float_fence_cannot_retire_durable_report(self):
        self.exercise(lambda r:r.__setitem__('fencing_token',float(r['fencing_token'])))

    def test_boolean_source_revision_cannot_confirm_saved_submission(self):
        self.exercise(lambda r:r['result']['submission']['evidence'][0].__setitem__('source_revision',True))

    def test_float_source_revision_cannot_confirm_saved_submission(self):
        self.exercise(lambda r:r['result']['submission']['evidence'][0].__setitem__('source_revision',1.0))

    def test_boolean_confidence_cannot_confirm_numeric_proposal(self):
        self.exercise(lambda r:r['result']['submission'].__setitem__('confidence',True))

    def test_changed_numeric_wire_representation_does_not_confirm_exact_payload(self):
        self.exercise(lambda r:r['result']['submission'].__setitem__('confidence',1.0))

    def test_numeric_zero_does_not_confirm_false_apply_assessment(self):
        self.exercise(lambda r:r['result']['submission'].__setitem__('apply_assessment',0))

    def test_json_object_key_order_is_not_significant(self):
        self.assertTrue(_same_json({'evidence':[{'source_revision':1,'source_id':'synthetic'}],'confidence':1},
                                  {'confidence':1,'evidence':[{'source_id':'synthetic','source_revision':1}]}))
        self.assertFalse(_same_json({'confidence':float('nan')},{'confidence':float('nan')}))

    def test_journal_abandon_rejects_boolean_and_float_fences(self):
        real=self.h.f.client
        arguments={'job_id':'synthetic-job','fencing_token':1,'outcome':'uncertain',
                   'confidence':1,'evidence':[self.h.ref],'reason':'Synthetic proposal','apply_assessment':False}
        path=Path(self.h.f.fixture.temp.name)/'abandon-types.db'
        with closing(VerificationDelivery(path,real)) as journal:
            journal.enqueue_report(arguments)
            for fence in (True,1.0):
                receipt={'state':'abandoned','job_id':arguments['job_id'],'fencing_token':fence,
                         'observed_job_state':'running','remote_task_cancelled':False,'report_saved':None}
                with self.subTest(fence=repr(fence)):
                    with self.assertRaises(ClientError) as error:journal.abandon(arguments,'Explicit local retirement',receipt)
                    self.assertEqual(error.exception.code,'DELIVERY_ARGUMENTS_INVALID')
                    self.assertEqual(journal.pending_report(),arguments)
            receipt['fencing_token']=1
            journal.abandon(arguments,'Explicit local retirement',receipt)
            self.assertIsNone(journal.pending_report())
            journal.abandon(arguments,'Explicit local retirement',dict(reversed(list(receipt.items()))))
