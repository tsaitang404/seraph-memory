from test_schema_fixture import without_forgetting_schema
"""Terminal unknown receipts stay native unknown; follow-up needs exact human evidence approval."""
import json,sqlite3,unittest
from pathlib import Path
import test_gateway_routing as fixtures
from seraph_platform import PlatformError,PlatformStore
from seraph_platform.gateway_routing import GatewayRouting

class ReconciliationTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.RoutingTests();self.f.setUp();self.addCleanup(self.f.doCleanups);self.store=self.f.store;self.owner=self.f.owner;self.agent=self.f.agent;self.scope=self.f.scope;self.api=self.f.routing;self.f.policy('inspect','write');self.args={'text':'Private synthetic business inputs'}
    def unknown(self,operation='lost'):
        approval=self.f.approve(self.args,operation);original=self.f.f.on_call
        def lost(params):result=original(params);self.f.f.wrong_id=True;return result
        self.f.f.on_call=lost;self.f.assert_error(self.f.routed(self.f.write_name,self.args,operation,approval),'GATEWAY_PROTOCOL');self.f.f.wrong_id=False;self.f.f.on_call=original
        return next(c for c in self.api.calls(self.agent,self.scope)['items'] if c['operation_id']==operation)
    def evidence(self,scope=None):return self.store.record_source(self.owner,scope or self.scope,system='manual-gateway-review',external_id=self.f.op(),content='Fictional operator examined upstream transaction log; record contains no private input or credential.',operation_id=self.f.op())
    def plan(self,call,decision='effect_confirmed',source=None):
        source=source or self.evidence();return self.api.reconciliation_preview(self.owner,self.scope,call_id=call['id'],decision=decision,source_id=source['source_id'],source_revision=source['revision'])
    def apply(self,call,plan):return self.api.reconciliation_apply(self.owner,self.scope,call_id=call['id'],decision=plan['decision'],source_id=plan['source_id'],source_revision=plan['source_revision'],expected_revision=plan['expected_revision'],plan_digest=plan['plan_digest'],reason='Operator independently inspected synthetic upstream',operation_id=self.f.op())
    def approve_followup(self,operation,ack=True):
        p=self.api.approval_preview(self.owner,self.scope,upstream_id='synthetic',tool_name='inspect',caller_principal_id=self.agent.principal_id,arguments=self.args,call_operation_id=operation)
        args=dict(upstream_id='synthetic',tool_name='inspect',caller_principal_id=self.agent.principal_id,arguments=self.args,call_operation_id=operation,plan_digest=p['plan_digest'],valid_for=300,reason='Explicitly authorize a distinct purpose after manual business review',operation_id=self.f.op())
        if ack:args['acknowledge_reconciliations']=p['reconciliation_digest']
        return self.api.approval_apply(self.owner,self.scope,**args)
    def test_manual_evidence_does_not_rewrite_native_receipt_or_replay_original_call(self):
        c=self.unknown();native=c['result'];before=len(self.f.f.requests);p=self.plan(c);r=self.apply(c,p);self.assertEqual(r['result'],native);self.assertEqual(r['result']['outcome'],'unknown');self.assertFalse(r['manual_conclusion_is_native_confirmation']);self.assertEqual(r['manual_reconciliation']['decision'],'effect_confirmed');self.assertEqual(len(self.f.f.requests),before)
        self.f.assert_error(self.f.routed(self.f.write_name,self.args,'lost',c['approval_id']),'GATEWAY_CALL_UNCERTAIN');self.assertEqual(self.f.remote_writes,1)
        with self.assertRaises(PlatformError) as e:self.approve_followup('followup',ack=False)
        self.assertEqual(e.exception.code,'GATEWAY_RECONCILIATION_ACK_REQUIRED');approval=self.approve_followup('followup');self.assertEqual(len(approval['reconciliation_bindings']),1)
        result=self.f.routed(self.f.write_name,self.args,'followup',approval['id']);self.assertFalse(result['result']['isError']);self.assertEqual(self.f.remote_writes,2);self.assertEqual(self.api.call_status(self.agent,self.scope,call_id=c['id'])['result'],native)
        self.assertNotIn(self.args['text'],'\n'.join(self.store.db.iterdump()))
    def test_existing_approval_cannot_revive_after_manual_adjudication(self):
        stale=self.f.approve(self.args,'preapproved');c=self.unknown();self.apply(c,self.plan(c));before=len(self.f.f.requests)
        self.f.assert_error(self.f.routed(self.f.write_name,self.args,'preapproved',stale),'GATEWAY_RECONCILIATION_APPROVAL_REQUIRED');self.assertEqual(len(self.f.f.requests),before)
        with self.assertRaises(PlatformError):self.approve_followup('preapproved')
    def test_revised_or_retracted_evidence_invalidates_an_unspent_followup_approval(self):
        c=self.unknown();self.apply(c,self.plan(c,'effect_absent'));approval=self.approve_followup('followup');self.apply(c,self.plan(c,'unresolved'));before=len(self.f.f.requests)
        self.f.assert_error(self.f.routed(self.f.write_name,self.args,'followup',approval['id']),'GATEWAY_PRIOR_CALL_UNCERTAIN');self.assertEqual(len(self.f.f.requests),before)
        self.apply(c,self.plan(c,'effect_confirmed'));self.f.assert_error(self.f.routed(self.f.write_name,self.args,'followup',approval['id']),'GATEWAY_RECONCILIATION_APPROVAL_REQUIRED');self.assertEqual(self.f.remote_writes,1)
    def test_ordinary_identity_cross_scope_and_active_call_cannot_adjudicate(self):
        c=self.unknown();p=self.plan(c)
        with self.assertRaises(PlatformError):self.api.reconciliation_preview(self.agent,self.scope,call_id=c['id'],decision=p['decision'],source_id=p['source_id'],source_revision=p['source_revision'])
        foreign=self.evidence(self.f.http.private)
        with self.assertRaises(PlatformError):self.plan(c,source=foreign)
        with self.store.transaction():self.store.db.execute("INSERT INTO gateway_calls SELECT 'active-call',scope_id,principal_id,upstream_id,upstream_revision,plugin_revision,tool_name,policy_revision,discovery_job_id,args_digest,'active-operation',NULL,created_at FROM gateway_calls WHERE id=?",(c['id'],));self.store.db.execute("INSERT INTO gateway_call_attempts VALUES ('active-call',?)",(self.store.clock(),))
        with self.assertRaises(PlatformError) as e:self.plan({'id':'active-call'})
        self.assertEqual(e.exception.code,'GATEWAY_RECONCILIATION_NOT_READY')
    def test_reconciliation_cas_immutable_history_and_reopen(self):
        c=self.unknown();p=self.plan(c);self.apply(c,p)
        with self.assertRaises(PlatformError) as e:self.apply(c,p)
        self.assertEqual(e.exception.code,'REVISION_CONFLICT');self.approve_followup('unused-followup');self.apply(c,self.plan(c,'unresolved'))
        page=self.api.reconciliation_history(self.agent,self.scope,call_id=c['id'],limit=1);self.assertEqual(page['items'][0]['decision'],'unresolved');self.assertEqual(self.api.reconciliation_history(self.agent,self.scope,call_id=c['id'],before_revision=page['next_before'])['items'][0]['decision'],'effect_confirmed')
        for table in ('gateway_call_reconciliations','gateway_approval_reconciliations'):
            with self.assertRaises(sqlite3.IntegrityError):self.store.db.execute('DELETE FROM '+table)
        reopened=PlatformStore(self.store.path)
        try:self.assertEqual(GatewayRouting(reopened).call_status(self.agent,self.scope,call_id=c['id'])['manual_reconciliation']['revision'],2);self.assertEqual(reopened.db.execute('PRAGMA foreign_key_check').fetchall(),[])
        finally:reopened.close()
    def test_evidence_changed_during_discovery_stops_before_followup_business_send(self):
        c=self.unknown();self.apply(c,self.plan(c));approval=self.approve_followup('followup');original=self.f.f.factory
        def factory(config,**kwargs):
            client=original(config,**kwargs);discover=client.discover
            def changed():
                result=discover();self.apply(c,self.plan(c,'effect_absent'));return result
            client.discover=changed;return client
        self.f.http.service.gateway_router._factory=factory
        self.f.assert_error(self.f.routed(self.f.write_name,self.args,'followup',approval['id']),'GATEWAY_RECONCILIATION_APPROVAL_REQUIRED');self.assertEqual(self.f.remote_writes,1)
        row=next(r for r in self.api.calls(self.agent,self.scope)['items'] if r['operation_id']=='followup');self.assertFalse(row['may_have_been_sent']);self.assertEqual(row['result']['outcome'],'not_sent')
    def test_retraction_during_followup_write_withholds_result_and_keeps_unknown_native_receipt(self):
        c=self.unknown();self.apply(c,self.plan(c));approval=self.approve_followup('followup');original=self.f.f.on_call
        def retracted(params):
            result=original(params);self.apply(c,self.plan(c,'unresolved'));return result
        self.f.f.on_call=retracted
        self.f.assert_error(self.f.routed(self.f.write_name,self.args,'followup',approval['id']),'GATEWAY_PRIOR_CALL_UNCERTAIN');self.assertEqual(self.f.remote_writes,2)
        row=next(r for r in self.api.calls(self.agent,self.scope)['items'] if r['operation_id']=='followup');self.assertTrue(row['may_have_been_sent']);self.assertEqual(row['result']['outcome'],'unknown')
    def test_approval_binding_transaction_failure_leaves_no_usable_partial_approval(self):
        c=self.unknown();self.apply(c,self.plan(c));before=self.store.db.execute('SELECT count(*) FROM gateway_call_approvals').fetchone()[0]
        self.store.db.execute("CREATE TRIGGER reject_binding BEFORE INSERT ON gateway_approval_reconciliations BEGIN SELECT RAISE(ABORT,'synthetic transaction failure'); END")
        with self.assertRaises(sqlite3.IntegrityError):self.approve_followup('followup')
        self.assertEqual(self.store.db.execute('SELECT count(*) FROM gateway_call_approvals').fetchone()[0],before);self.assertEqual(self.store.db.execute('SELECT count(*) FROM gateway_approval_reconciliations').fetchone()[0],0);self.assertEqual(self.f.remote_writes,1)
    def test_schema38_upgrade_preserves_unknown_call_and_does_not_clear_it(self):
        c=self.unknown();path=Path(self.f.http.temp.name)/'schema38.db';db=sqlite3.connect(path);self.store.db.backup(db)
        for table in ('gateway_authorization_bindings','gateway_session_cleanups','gateway_call_executors','gateway_approval_reconciliations','gateway_call_reconciliations'):db.execute('DROP TABLE '+table)
        without_forgetting_schema(db);db.execute("DELETE FROM platform_meta WHERE key='migration_43_digest'");db.execute("DELETE FROM platform_meta WHERE key='migration_42_digest'");db.execute("DELETE FROM platform_meta WHERE key='migration_41_digest'");db.execute("DELETE FROM platform_meta WHERE key='migration_40_digest'");db.execute("DELETE FROM platform_meta WHERE key='migration_39_digest'");db.execute("UPDATE platform_meta SET value='38' WHERE key='schema_version'");db.commit();db.close();reopened=PlatformStore(path)
        try:
            api=GatewayRouting(reopened);r=api.call_status(self.agent,self.scope,call_id=c['id']);self.assertEqual(r['result']['outcome'],'unknown');self.assertIsNone(r['manual_reconciliation']);self.assertEqual(api.uncertain_calls(self.scope,self.agent.principal_id,'synthetic','inspect',c['args_digest'],'new'),[c['id']])
        finally:reopened.close()
    def test_actual_authenticated_mcp_adjudication_uses_existing_evidence_and_keeps_native_unknown(self):
        c=self.unknown();e=self.evidence();args={'scope_id':self.scope,'call_id':c['id'],'decision':'effect_confirmed','source_id':e['source_id'],'source_revision':e['revision']}
        denied=self.f.rpc('gateway_call_reconciliation_preview',args);self.f.assert_error(denied,'FORBIDDEN')
        r=self.f.rpc('gateway_call_reconciliation_preview',args,token=self.f.admin_token);self.assertFalse(r['result']['isError']);p=json.loads(r['result']['content'][0]['text']);r=self.f.rpc('gateway_call_reconciliation_apply',{**args,'expected_revision':0,'plan_digest':p['plan_digest'],'reason':'Synthetic out-of-band business evidence','operation_id':'mcp-adjudication'},token=self.f.admin_token);self.assertFalse(r['result']['isError']);result=json.loads(r['result']['content'][0]['text']);self.assertEqual(result['result']['outcome'],'unknown');self.assertEqual(result['manual_reconciliation']['source_id'],e['source_id']);self.assertEqual(self.f.remote_writes,1)

if __name__=='__main__':unittest.main()
