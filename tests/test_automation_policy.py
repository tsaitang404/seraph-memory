import unittest
from test_knowledge_review import ReviewTests
from seraph_platform import Session, PlatformError, PlatformStore
from seraph_platform.automation import AutomationPolicy


class PolicyTests(ReviewTests):
    def setUp(self):
        super().setUp()
        self.policy=AutomationPolicy(self.store)

    def configure(self,expected=0,**values):
        return self.policy.configure(self.admin,self.scope,values={'auto_verify':True,'verify_below':.65,**values},expected_revision=expected,reason='Explicit policy',operation_id='configure-'+str(expected))

    def test_defaults_and_low_assessment_automatically_queue_verification(self):
        self.assertEqual(self.policy.get(self.agent,self.scope)['revision'],0)
        result=self.assess(expected=0,confidence=.4)
        self.assertEqual(result['status'],'needs_review')
        self.assertIsNone(result['confidence'])
        self.assertEqual(self.search()['total'],0)
        self.assertEqual(self.store.db.execute("SELECT COUNT(*) FROM jobs WHERE kind='knowledge.verify'").fetchone()[0],1)
        self.assertEqual(self.policy.evaluate_one(self.agent,self.scope,self.id)['action'],'unchanged')
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM jobs').fetchone()[0],1)

    def test_policy_persists_and_cas_and_admin_are_required(self):
        first=self.configure()
        self.assertEqual(first,self.configure())
        with self.assertRaises(PlatformError): self.configure(verify_below=.8)
        with self.assertRaises(PlatformError):
            self.policy.configure(self.agent,self.scope,values={'auto_verify':False,'verify_below':.5},expected_revision=1,reason='Self',operation_id='self')
        other=PlatformStore(self.store.path)
        try: self.assertEqual(AutomationPolicy(other).get(self.agent,self.scope),first)
        finally: other.close()

    def test_disabled_policy_does_not_cancel_existing_negative_review(self):
        self.feedback()
        self.configure(auto_verify=False)
        self.assertEqual(self.policy.evaluate_one(self.agent,self.scope,self.id)['action'],'disabled')
        self.assertEqual(self.search()['total'],0)
        result=self.assess(confidence=.4)
        self.assertEqual(result['status'],'verified')
        self.assertEqual(self.search(min_confidence=.3)['total'],1)

    def test_reconfigured_threshold_scan_holds_low_existing_assessment(self):
        self.assess(expected=0,confidence=.8)
        self.configure(verify_below=.9)
        scan=self.policy.evaluate(self.agent,self.scope,limit=1)
        self.assertEqual(scan['items'][0]['action'],'verify')
        self.assertEqual(self.search()['total'],0)
        self.assertEqual(self.policy.evaluate(self.agent,self.scope)['items'][0]['action'],'unchanged')

    def test_unknown_scores_and_positive_feedback_never_auto_gain_trust(self):
        result=self.policy.evaluate(self.agent,self.scope)
        self.assertEqual(result['items'][0]['review']['status'],'unassessed')
        self.assertEqual(self.store.db.execute('SELECT COUNT(*) FROM jobs').fetchone()[0],0)

    def test_invalid_thresholds_and_fields_rejected(self):
        for threshold in (float('nan'),True,-.1,1.1):
            with self.assertRaises(PlatformError): self.configure(verify_below=threshold)
        with self.assertRaises(PlatformError): self.configure(auto_promote=True)
        self.assertEqual(self.policy.get(self.agent,self.scope)['revision'],0)

    def test_accept_grant_without_write_can_assess_under_policy(self):
        reviewer=Session(self.store.provision_principal(self.admin,'Reviewer'))
        self.store.set_grants(self.admin,reviewer.principal_id,self.scope,['read','accept'])
        result=self.review.assess(reviewer,self.scope,self.id,assertion_revision=1,expected_review_revision=0,status='verified',confidence=.2,evidence=[{'source_id':self.source['source_id'],'source_revision':1}],reason='Checked low score',operation_id='reviewer')
        self.assertEqual(result['status'],'needs_review')


def load_tests(loader,tests,pattern):
    return unittest.TestSuite(PolicyTests(name) for name in (
        'test_defaults_and_low_assessment_automatically_queue_verification',
        'test_policy_persists_and_cas_and_admin_are_required',
        'test_disabled_policy_does_not_cancel_existing_negative_review',
        'test_reconfigured_threshold_scan_holds_low_existing_assessment',
        'test_unknown_scores_and_positive_feedback_never_auto_gain_trust',
        'test_invalid_thresholds_and_fields_rejected',
        'test_accept_grant_without_write_can_assess_under_policy'))
