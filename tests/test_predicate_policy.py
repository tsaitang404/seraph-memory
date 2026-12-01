import sqlite3
from unittest.mock import patch
from seraph_platform import PlatformError
from seraph_platform.predicate_policy import PredicatePolicy
from seraph_platform.service import Credential,ToolService
from test_platform_core import PlatformCase


class PredicatePolicyTests(PlatformCase):
    def setUp(self):super().setUp();self.api=PredicatePolicy(self.store)
    def configure(self,predicates,**changes):
        args=dict(values={'predicates':predicates},expected_revision=0,reason='Fictional predicate semantics',operation_id=self.op());args.update(changes)
        return self.api.configure(self.admin,self.scope,**args)
    def test_defaults_are_unspecified_and_reads_never_persist_policy(self):
        before=self.store.db.total_changes;r=self.api.get(self.agent,self.scope)
        self.assertEqual(r['values'],{'predicates':{}});self.assertEqual(r['revision'],0)
        self.assertEqual(self.api.history(self.agent,self.scope)['items'],[]);self.assertEqual(self.store.db.total_changes,before)
    def test_configure_cas_replay_history_and_reopen_preserve_original_receipts(self):
        r=self.configure({'owner':'single'},operation_id='first');self.assertEqual(r['revision'],1)
        self.configure({'owner':'multiple'},expected_revision=1,operation_id='second')
        self.assertEqual(self.configure({'owner':'single'},operation_id='first'),r)
        self.assertEqual(self.api.get(self.agent,self.scope)['revision'],2)
        self.code('REVISION_CONFLICT',lambda:self.configure({'other':'single'},expected_revision=1))
        self.code('OPERATION_REUSED',lambda:self.configure({'other':'single'},operation_id='first'))
        first=self.api.history(self.agent,self.scope,limit=1);self.assertTrue(first['has_more']);self.assertEqual(first['items'][0]['revision'],2)
        older=self.api.history(self.agent,self.scope,before_revision=first['next_before'],limit=1)
        self.assertEqual(older['items'][0]['values'],{'predicates':{'owner':'single'}});self.assertFalse(older['has_more'])
        reopened=self.open_store();self.assertEqual(PredicatePolicy(reopened).get(self.agent,self.scope)['values'],{'predicates':{'owner':'multiple'}})
    def test_same_configuration_and_default_empty_do_not_add_revisions(self):
        self.assertFalse(self.configure({})['changed']);self.assertEqual(self.api.get(self.agent,self.scope)['revision'],0)
        self.configure({'owner':'single'});r=self.configure({'owner':'single'},expected_revision=1)
        self.assertFalse(r['changed']);self.assertEqual(r['revision'],1)
        self.assertEqual(len(self.api.history(self.agent,self.scope)['items']),1)
    def test_nonadmin_private_scope_and_delegated_write_ceiling_are_enforced(self):
        self.code('FORBIDDEN',lambda:self.api.configure(self.agent,self.scope,values={'predicates':{}},expected_revision=0,reason='No authority',operation_id='deny'))
        self.code('NOT_FOUND',lambda:self.api.get(self.agent,self.private))
        credential=Credential('0'*64,self.admin.principal_id,frozenset([self.scope]),9999999999,permissions=frozenset(['read']))
        service=ToolService(self.store,[]);self.assertEqual(service.call(credential,'predicate_policy_get',{'scope_id':self.scope})['revision'],0)
        self.code('INSUFFICIENT_SCOPE',lambda:service.call(credential,'predicate_policy_configure',dict(scope_id=self.scope,values={'predicates':{'owner':'single'}},expected_revision=0,reason='No delegated write',operation_id='ceiling')))
    def test_invalid_configuration_and_history_limits_fail_without_changes(self):
        before=self.store.db.total_changes
        for predicates in ([],{'name':'automatic'},{' name':'single'},{'name':True},{'x'*101:'single'},{str(i):'single' for i in range(101)}):
            self.code('INPUT_INVALID',lambda:self.configure(predicates))
        for values in ({},{'predicates':{},'confidence':1}):
            self.code('INPUT_INVALID',lambda:self.api.configure(self.admin,self.scope,values=values,expected_revision=0,reason='Invalid',operation_id='bad'))
        for limit in (0,True,101):self.code('INPUT_INVALID',lambda:self.api.history(self.agent,self.scope,limit=limit))
        self.assertEqual(self.store.db.total_changes,before)
    def test_event_failure_rolls_back_policy_head_history_and_receipt(self):
        before=self.counts()
        with patch.object(self.store,'_event',side_effect=RuntimeError('Fictional event failure')):
            with self.assertRaises(RuntimeError):self.configure({'owner':'single'})
        self.assertEqual(self.api.get(self.agent,self.scope)['revision'],0);self.assertEqual(self.api.history(self.agent,self.scope)['items'],[]);self.assertEqual(self.counts(),before)
    def test_history_is_immutable_and_frozen_scope_rejects_configuration(self):
        self.configure({'owner':'single'})
        for statement in ('UPDATE predicate_policy_revisions SET reason=reason','DELETE FROM predicate_policy_revisions'):
            with self.assertRaises(sqlite3.IntegrityError):self.store.db.execute(statement)
        from seraph_platform.maintenance import ScopeMaintenance
        ScopeMaintenance(self.store).configure(self.admin,self.scope,frozen=True,expected_revision=0,reason='Fictional freeze',operation_id='freeze')
        self.code('SCOPE_FROZEN',lambda:self.configure({'owner':'multiple'},expected_revision=1))
        self.assertEqual(self.api.get(self.agent,self.scope)['revision'],1)
    def test_descriptor_has_exact_values_schema_and_zero_revision_for_initial_config(self):
        descriptor=next(d for d in ToolService(self.store,[]).descriptors() if d['name']=='predicate_policy_configure')
        props=descriptor['inputSchema']['properties'];self.assertEqual(props['expected_revision']['minimum'],0)
        self.assertEqual(props['values']['properties']['predicates']['additionalProperties']['enum'],['single','multiple'])
