"""Administrator-reviewed gateway ACLs and exact one-call write approvals."""
import json
from .core import Session,fail,text,revision,digest,encode,identifier
from .gateway import Gateway
from .plugins import PluginRegistry
from .privacy import credential_like


def arguments_digest(arguments):
    if not isinstance(arguments,dict) or len(encode(arguments).encode())>131072:fail('GATEWAY_ARGUMENTS','Use an argument object within the 128 KiB routing budget.')
    return digest(arguments)


def operation_key(value):
    text(value,'operation_id',200)
    if value!=value.strip():fail('INPUT_INVALID','Use an exact operation ID without surrounding whitespace.')
    return value


class GatewayRouting:
    def __init__(self,store):self.store=store;self.gateway=Gateway(store);self.plugins=PluginRegistry(store)
    def access(self,session,scope_id):
        with self.store.transaction():
            p=self.store._authorize(session,scope_id,'read')
            return {'principal_id':session.principal_id,'is_admin':bool(p['admin'])}
    def callers(self,session,scope_id,*,after='',limit=25):
        if not isinstance(after,str) or type(limit) is not int or not 1<=limit<=100:fail('INPUT_INVALID','Use bounded existing identity pages.')
        with self.store.transaction():
            p=self.store._admin(session);self.store._authorize(session,scope_id,'read')
            rows=self.store.db.execute('SELECT id,name,admin,disabled FROM principals WHERE workspace_id=? AND id>? ORDER BY id LIMIT ?',(p['workspace_id'],after,limit+1)).fetchall()
            items=[]
            for row in rows[:limit]:
                grants=[r[0] for r in self.store.db.execute('SELECT permission FROM scope_grants WHERE scope_id=? AND principal_id=? ORDER BY permission',(scope_id,row['id']))]
                items.append({'principal_id':row['id'],'name':row['name'],'disabled':bool(row['disabled']),'permissions':[] if row['disabled'] else ['read','write','accept','work'] if row['admin'] else grants})
            return {'items':items,'next_after':rows[limit-1]['id'] if len(rows)>limit else None}
    def _head(self,scope,key,tool):
        row=self.store.db.execute('SELECT r.* FROM gateway_route_heads h JOIN gateway_route_revisions r USING(scope_id,upstream_id,tool_name,revision) WHERE h.scope_id=? AND h.upstream_id=? AND h.tool_name=?',(scope,key,tool)).fetchone()
        return None if row is None else dict(row)
    def _principals(self,session,ids,enabled):
        if not isinstance(ids,list) or len(ids)>100 or any(not isinstance(p,str) for p in ids) or len(set(ids))!=len(ids) or enabled and not ids:fail('GATEWAY_ROUTE_PRINCIPALS','Explicitly select existing platform identities.')
        owner=self.store._admin(session)
        for key in ids:
            p=self.store._principal(Session(key))
            if p['workspace_id']!=owner['workspace_id']:fail('NOT_FOUND','Principal is unavailable.')
        return sorted(ids)
    def policy(self,session,scope_id,*,upstream_id,tool_name):
        with self.store.transaction():
            self.store._admin(session);self.store._authorize(session,scope_id,'read');row=self._head(scope_id,upstream_id,tool_name)
            if row is not None:
                row['principal_ids']=json.loads(row.pop('principals_json'));row['enabled']=bool(row['enabled'])
            return {'policy':row}
    def preview(self,session,scope_id,*,upstream_id,tool_name,mode,principal_ids,enabled):
        if mode not in ('read','write') or type(enabled) is not bool:fail('GATEWAY_ROUTE_POLICY','Choose read/write and explicit enablement.')
        with self.store.transaction():
            self.store._admin(session);self.store._authorize(session,scope_id,'write');ids=self._principals(session,principal_ids,enabled)
            old=self._head(scope_id,upstream_id,tool_name);upstream=self.gateway._row(scope_id,upstream_id)
            if not enabled:
                if old is None:fail('NOT_FOUND','There is no route to disable.')
                target={k:old[k] for k in ('upstream_revision','plugin_revision','discovery_job_id','tool_digest')};tool=None
            else:
                plugin=self.plugins.require(session,scope_id,'gateway','upstreams.configure','tools.route',*(['tools.write'] if mode=='write' else []))
                current=self.gateway.get(session,scope_id,upstream_id=upstream_id)
                observed=self.gateway._observation(scope_id,upstream_id,current['discovery_job_id'],upstream['revision'],plugin['revision'])
                tool=next((t for t in json.loads(observed['tools_json']) if t['name']==tool_name),None)
                if tool is None:fail('GATEWAY_TOOL_NOT_DISCOVERED','Select an exact natively observed tool.')
                target=dict(upstream_revision=upstream['revision'],plugin_revision=plugin['revision'],discovery_job_id=observed['job_id'],tool_digest=digest(tool))
            result={**target,'scope_id':scope_id,'upstream_id':upstream_id,'tool_name':tool_name,'mode':mode,'enabled':enabled,'principal_ids':ids,'expected_revision':0 if old is None else old['revision'],'config':json.loads(upstream['config_json']),'tool':tool,'network_request_made':False,'previous_policy':None if old is None else {'revision':old['revision'],'enabled':bool(old['enabled']),'mode':old['mode'],'principal_ids':json.loads(old['principals_json'])}}
            return {**result,'plan_digest':digest(result)}
    def apply(self,session,scope_id,*,upstream_id,tool_name,mode,principal_ids,enabled,expected_revision,plan_digest,reason,operation_id):
        revision(expected_revision,zero=True);reason=text(reason,'reason',1500);self.store._admin(session)
        if credential_like(reason):fail('GATEWAY_METADATA_SECRET','Do not put secret values in audit reasons.')
        def action():
            self.store._admin(session);plan=self.preview(session,scope_id,upstream_id=upstream_id,tool_name=tool_name,mode=mode,principal_ids=principal_ids,enabled=enabled)
            if plan['expected_revision']!=expected_revision or plan['plan_digest']!=plan_digest:fail('REVISION_CONFLICT','Review the current exact route plan.')
            version=expected_revision+1
            self.store.db.execute('INSERT INTO gateway_route_revisions VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',(scope_id,upstream_id,tool_name,version,plan['upstream_revision'],plan['plugin_revision'],plan['discovery_job_id'],plan['tool_digest'],mode,int(enabled),encode(plan['principal_ids']),session.principal_id,reason,operation_id,self.store.clock()))
            self.store.db.execute('INSERT INTO gateway_route_heads VALUES (?,?,?,?) ON CONFLICT(scope_id,upstream_id,tool_name) DO UPDATE SET revision=excluded.revision',(scope_id,upstream_id,tool_name,version))
            return {'upstream_id':upstream_id,'tool_name':tool_name,'revision':version,'enabled':enabled,'mode':mode}
        return self.store._command(session,scope_id,'write',operation_id,'gateway.route_apply',dict(upstream_id=upstream_id,tool_name=tool_name,mode=mode,principal_ids=principal_ids,enabled=enabled,expected_revision=expected_revision,plan_digest=plan_digest,reason=reason),action)
    def routes(self,session,scope_id,*,after='',limit=25):
        if not isinstance(after,str) or type(limit) is not int or not 1<=limit<=100:fail('INPUT_INVALID','Use bounded route pages.')
        with self.store.transaction():
            self.store._admin(session);self.store._authorize(session,scope_id,'read')
            rows=self.store.db.execute("SELECT r.*,(h.upstream_id||'/'||h.tool_name) AS cursor FROM gateway_route_heads h JOIN gateway_route_revisions r USING(scope_id,upstream_id,tool_name,revision) WHERE h.scope_id=? AND (h.upstream_id||'/'||h.tool_name)>? ORDER BY cursor LIMIT ?",(scope_id,after,limit+1)).fetchall()
            items=[]
            for row in rows[:limit]:
                value=dict(row);value['principal_ids']=json.loads(value.pop('principals_json'));value['enabled']=bool(value['enabled']);items.append(value)
            return {'items':items,'next_after':rows[limit-1]['cursor'] if len(rows)>limit else None}
    def resolve(self,session,scope,key,name):
        self.store._authorize(session,scope,'read');row=self._head(scope,key,name)
        if row is None or not row['enabled'] or session.principal_id not in json.loads(row['principals_json']):fail('GATEWAY_ROUTE_UNAVAILABLE','No enabled route grants this identity access.')
        if row['mode']=='write':self.store._authorize(session,scope,'write')
        p=self.plugins.require(session,scope,'gateway','tools.route',*(['tools.write'] if row['mode']=='write' else []));up=self.gateway._row(scope,key)
        if row['upstream_revision']!=up['revision'] or row['plugin_revision']!=p['revision']:fail('GATEWAY_ROUTE_STALE','Review the route after changing upstream or plugin configuration.')
        obs=self.gateway._observation(scope,key,row['discovery_job_id'],up['revision'],p['revision'])
        current=self.gateway.get(session,scope,upstream_id=key)
        newest=self.store.db.execute('SELECT tools_digest,server_info_json,protocol_version FROM gateway_observations WHERE job_id=?',(current['discovery_job_id'],)).fetchone()
        if newest is None or any(newest[k]!=obs[k] for k in ('tools_digest','server_info_json','protocol_version')):fail('GATEWAY_ROUTE_STALE','The latest native catalog differs from this reviewed route.')
        tool=next((t for t in json.loads(obs['tools_json']) if t['name']==name),None)
        if tool is None or digest(tool)!=row['tool_digest']:fail('GATEWAY_ROUTE_STALE','The reviewed tool definition differs.')
        return row,json.loads(up['config_json']),tool
    def uncertain_calls(self,scope,principal,key,tool,fingerprint,exclude_operation):
        return [r['id'] for r in self.store.db.execute("""SELECT c.id FROM gateway_calls c JOIN gateway_call_attempts a ON a.call_id=c.id JOIN gateway_route_revisions p ON p.scope_id=c.scope_id AND p.upstream_id=c.upstream_id AND p.tool_name=c.tool_name AND p.revision=c.policy_revision LEFT JOIN gateway_call_results r ON r.call_id=c.id
          WHERE c.scope_id=? AND c.principal_id=? AND c.upstream_id=? AND c.tool_name=? AND c.args_digest=? AND c.operation_id!=?
          AND p.mode='write' AND (r.outcome IS NULL OR r.outcome='unknown') ORDER BY c.rowid""",(scope,principal,key,tool,fingerprint,exclude_operation))]
    def _reconciliation(self,call_id):
        row=self.store.db.execute('SELECT * FROM gateway_call_reconciliations WHERE call_id=? ORDER BY revision DESC LIMIT 1',(call_id,)).fetchone()
        return None if row is None else dict(row)
    def reconciliation_preview(self,session,scope_id,*,call_id,decision,source_id,source_revision):
        if decision not in ('effect_confirmed','effect_absent','unresolved'):fail('GATEWAY_RECONCILIATION_DECISION','Select an explicit manual business conclusion.')
        with self.store.transaction():
            self.store._admin(session);self.store._authorize(session,scope_id,'write');status=self.call_status(session,scope_id,call_id=call_id)
            if not status['may_have_been_sent'] or not status['result'] or status['result']['outcome']!='unknown':fail('GATEWAY_RECONCILIATION_NOT_READY','Only an issued call with a terminal native unknown receipt can be manually adjudicated; an active call cannot be cleared.')
            source=self.store._source(scope_id,source_id,source_revision);prior=self._reconciliation(call_id)
            plan={'call_id':call_id,'scope_id':scope_id,'decision':decision,'source_id':source_id,'source_revision':source_revision,'evidence_digest':source['content_hash'],'expected_revision':0 if prior is None else prior['revision'],'previous_reconciliation':prior,'native_receipt':status['result'],'provenance':'operator_attestation','network_request_made':False}
            return {**plan,'plan_digest':digest(plan)}
    def reconciliation_apply(self,session,scope_id,*,call_id,decision,source_id,source_revision,expected_revision,plan_digest,reason,operation_id):
        revision(expected_revision,zero=True);self.store._admin(session);reason=text(reason,'reason',1500)
        if credential_like(reason):fail('GATEWAY_METADATA_SECRET','Do not put credentials in reconciliation reasons.')
        def action():
            self.store._admin(session);plan=self.reconciliation_preview(session,scope_id,call_id=call_id,decision=decision,source_id=source_id,source_revision=source_revision)
            if plan['expected_revision']!=expected_revision or plan['plan_digest']!=plan_digest:fail('REVISION_CONFLICT','Review the latest native receipt, immutable evidence revision and manual conclusion.')
            self.store.db.execute('INSERT INTO gateway_call_reconciliations VALUES (?,?,?,?,?,?,?,?,?,?,?)',(call_id,expected_revision+1,scope_id,decision,source_id,source_revision,plan['evidence_digest'],session.principal_id,reason,operation_id,self.store.clock()))
            return self.call_status(session,scope_id,call_id=call_id)
        return self.store._command(session,scope_id,'write',operation_id,'gateway.reconciliation_apply',dict(call_id=call_id,decision=decision,source_id=source_id,source_revision=source_revision,expected_revision=expected_revision,plan_digest=plan_digest,reason=reason),action)
    def reconciliation_history(self,session,scope_id,*,call_id,before_revision=None,limit=25):
        if before_revision is not None:revision(before_revision)
        if type(limit) is not int or not 1<=limit<=100:fail('INPUT_INVALID','Use bounded reconciliation pages.')
        with self.store.transaction():
            self.call_status(session,scope_id,call_id=call_id)
            rows=self.store.db.execute('SELECT * FROM gateway_call_reconciliations WHERE call_id=? AND revision<? ORDER BY revision DESC LIMIT ?',(call_id,before_revision or 9223372036854775807,limit+1)).fetchall()
            return {'items':[dict(r) for r in rows[:limit]],'next_before':rows[limit-1]['revision'] if len(rows)>limit else None,'provenance':'operator_attestation'}
    def followup_plan(self,scope,principal,key,tool,fingerprint,operation):
        ids=self.uncertain_calls(scope,principal,key,tool,fingerprint,operation);blocked=[];resolved=[]
        for call_id in ids:
            row=self._reconciliation(call_id)
            result=self.store.db.execute('SELECT outcome FROM gateway_call_results WHERE call_id=?',(call_id,)).fetchone()
            if row is None or row['decision']=='unresolved' or result is None or result['outcome']!='unknown':blocked.append(call_id)
            else:resolved.append(row)
        return {'prior_uncertain_call_ids':blocked,'manual_reconciliations':resolved,'reconciliation_digest':digest(resolved) if resolved else None}
    def check_followup(self,scope,principal,key,tool,fingerprint,operation,approval):
        plan=self.followup_plan(scope,principal,key,tool,fingerprint,operation)
        if plan['prior_uncertain_call_ids']:fail('GATEWAY_PRIOR_CALL_UNCERTAIN','Reconcile the exact prior issued call before authorizing another operation.')
        required={(r['call_id'],r['revision']) for r in plan['manual_reconciliations']}
        linked={(r['call_id'],r['reconciliation_revision']) for r in self.store.db.execute('SELECT call_id,reconciliation_revision FROM gateway_approval_reconciliations WHERE approval_id=?',(approval,))}
        if required!=linked:fail('GATEWAY_RECONCILIATION_APPROVAL_REQUIRED','A fresh exact write approval must explicitly acknowledge the current manual evidence; old approvals never revive.')
    def approval_preview(self,session,scope_id,*,upstream_id,tool_name,caller_principal_id,arguments,call_operation_id):
        fingerprint=arguments_digest(arguments);operation_key(call_operation_id)
        with self.store.transaction():
            self.store._admin(session);self.store._authorize(session,scope_id,'write')
            row,config,tool=self.resolve(Session(caller_principal_id),scope_id,upstream_id,tool_name)
            if row['mode']!='write':fail('GATEWAY_APPROVAL_NOT_NEEDED','Read routes do not consume write approvals.')
            old=self.store.db.execute('SELECT id FROM gateway_call_approvals WHERE scope_id=? AND caller_principal_id=? AND call_operation_id=?',(scope_id,caller_principal_id,call_operation_id)).fetchone()
            result={k:row[k] for k in ('upstream_revision','plugin_revision','discovery_job_id')}
            result.update(**self.followup_plan(scope_id,caller_principal_id,upstream_id,tool_name,fingerprint,call_operation_id),scope_id=scope_id,upstream_id=upstream_id,tool_name=tool_name,caller_principal_id=caller_principal_id,policy_revision=row['revision'],args_digest=fingerprint,arguments=arguments,call_operation_id=call_operation_id,config=config,tool=tool,existing_approval_id=None if old is None else old['id'])
            return {**result,'plan_digest':digest(result)}
    def approval_apply(self,session,scope_id,*,upstream_id,tool_name,caller_principal_id,arguments,call_operation_id,plan_digest,valid_for,reason,operation_id,acknowledge_reconciliations=None):
        if type(valid_for) is not int or not 1<=valid_for<=900:fail('GATEWAY_APPROVAL_EXPIRY','One-call approval lasts at most 15 minutes.')
        reason=text(reason,'reason',1500);self.store._admin(session)
        if credential_like(reason):fail('GATEWAY_METADATA_SECRET','Audit reasons cannot contain credentials.')
        fingerprint=arguments_digest(arguments)
        def action():
            self.store._admin(session);plan=self.approval_preview(session,scope_id,upstream_id=upstream_id,tool_name=tool_name,caller_principal_id=caller_principal_id,arguments=arguments,call_operation_id=call_operation_id)
            if plan['plan_digest']!=plan_digest:fail('REVISION_CONFLICT','Review the exact current call arguments and policy.')
            if plan['prior_uncertain_call_ids']:fail('GATEWAY_PRIOR_CALL_UNCERTAIN','Reconcile the existing identical issued call before authorizing another operation ID.')
            if plan['manual_reconciliations'] and acknowledge_reconciliations!=plan['reconciliation_digest']:fail('GATEWAY_RECONCILIATION_ACK_REQUIRED','Explicitly acknowledge the exact current human evidence and duplicate-effect risk before approving a new purpose.')
            if not plan['manual_reconciliations'] and acknowledge_reconciliations is not None:fail('GATEWAY_RECONCILIATION_ACK_REQUIRED','Do not attach unrelated reconciliation acknowledgements.')
            if plan['existing_approval_id']:
                old=self.approval_get(session,scope_id,approval_id=plan['existing_approval_id'])
                if {(r['call_id'],r['revision']) for r in plan['manual_reconciliations']}!={(r['call_id'],r['reconciliation_revision']) for r in old['reconciliation_bindings']}:fail('GATEWAY_RECONCILIATION_APPROVAL_REQUIRED','The existing purpose approval predates the current human evidence; it cannot be revived.')
                return old
            key=identifier();now=self.store.clock()
            self.store.db.execute('INSERT INTO gateway_call_approvals VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',(key,scope_id,caller_principal_id,upstream_id,tool_name,plan['policy_revision'],plan['upstream_revision'],plan['plugin_revision'],plan['discovery_job_id'],fingerprint,call_operation_id,now+valid_for,session.principal_id,reason,operation_id,now))
            for item in plan['manual_reconciliations']:self.store.db.execute('INSERT INTO gateway_approval_reconciliations VALUES (?,?,?)',(key,item['call_id'],item['revision']))
            return self.approval_get(session,scope_id,approval_id=key)
        payload=dict(upstream_id=upstream_id,tool_name=tool_name,caller_principal_id=caller_principal_id,args_digest=fingerprint,call_operation_id=call_operation_id,plan_digest=plan_digest,valid_for=valid_for,reason=reason)
        if acknowledge_reconciliations is not None:payload['acknowledge_reconciliations']=acknowledge_reconciliations
        return self.store._command(session,scope_id,'write',operation_id,'gateway.approval_apply',payload,action)
    def approval_get(self,session,scope_id,*,approval_id):
        with self.store.transaction():
            p=self.store._authorize(session,scope_id,'read');row=self.store.db.execute('SELECT * FROM gateway_call_approvals WHERE id=? AND scope_id=?',(approval_id,scope_id)).fetchone()
            if row is None or not p['admin'] and row['caller_principal_id']!=session.principal_id:fail('NOT_FOUND','Approval is unavailable.')
            return {**dict(row),'used':bool(self.store.db.execute('SELECT 1 FROM gateway_approval_uses WHERE approval_id=?',(approval_id,)).fetchone()),'expired':row['expires_at']<=self.store.clock(),'reconciliation_bindings':[dict(r) for r in self.store.db.execute('SELECT call_id,reconciliation_revision FROM gateway_approval_reconciliations WHERE approval_id=? ORDER BY call_id',(approval_id,))]}
    def call_status(self,session,scope_id,*,call_id):
        with self.store.transaction():
            p=self.store._authorize(session,scope_id,'read');row=self.store.db.execute('SELECT * FROM gateway_calls WHERE id=? AND scope_id=?',(call_id,scope_id)).fetchone()
            if row is None or not p['admin'] and row['principal_id']!=session.principal_id:fail('NOT_FOUND','Call is unavailable.')
            attempted=bool(self.store.db.execute('SELECT 1 FROM gateway_call_attempts WHERE call_id=?',(call_id,)).fetchone());result=self.store.db.execute('SELECT * FROM gateway_call_results WHERE call_id=?',(call_id,)).fetchone()
            return {**dict(row),'may_have_been_sent':attempted,'result':None if result is None else dict(result),'response_body_stored':False,'manual_reconciliation':self._reconciliation(call_id),'manual_conclusion_is_native_confirmation':False,'executor_guarded':bool(self.store.db.execute('SELECT 1 FROM gateway_call_executors WHERE call_id=?',(call_id,)).fetchone()),'session_cleanup':(lambda r:None if r is None else dict(r))(self.store.db.execute('SELECT outcome,attempted,recorded_at FROM gateway_session_cleanups WHERE call_id=?',(call_id,)).fetchone()),'receipt_provenance':None if result is None else 'executor_recovery' if result['error_code']=='GATEWAY_EXECUTOR_RECOVERED' else 'gateway_execution'}
    def calls(self,session,scope_id,*,after='',limit=25,caller_principal_id=None):
        if type(limit) is not int or not 1<=limit<=100:fail('INPUT_INVALID','Use bounded call pages.')
        with self.store.transaction():
            self.store._authorize(session,scope_id,'read');caller=caller_principal_id or session.principal_id
            if caller!=session.principal_id:self.store._admin(session)
            rows=self.store.db.execute('SELECT id FROM gateway_calls WHERE scope_id=? AND principal_id=? AND id>? ORDER BY id LIMIT ?',(scope_id,caller,after,limit+1)).fetchall()
            return {'items':[self.call_status(session,scope_id,call_id=r['id']) for r in rows[:limit]],'next_after':rows[limit-1]['id'] if len(rows)>limit else None}
    def lookup(self,session,scope_id,*,call_operation_id):
        operation_key(call_operation_id)
        with self.store.transaction():
            self.store._authorize(session,scope_id,'read')
            row=self.store.db.execute('SELECT id FROM gateway_calls WHERE scope_id=? AND principal_id=? AND operation_id=?',(scope_id,session.principal_id,call_operation_id)).fetchone()
            if row is None:fail('NOT_FOUND','No call receipt exists for this identity and operation.')
            return self.call_status(session,scope_id,call_id=row['id'])
    def cancel_unissued(self,session,scope_id,*,call_id,reason,operation_id):
        reason=text(reason,'reason',1500)
        if credential_like(reason):fail('GATEWAY_METADATA_SECRET','Audit reasons cannot contain credentials.')
        def action():
            status=self.call_status(session,scope_id,call_id=call_id)
            if status['may_have_been_sent'] or status['result']:fail('GATEWAY_CALL_NOT_CANCELLABLE','An issued or completed call cannot be cancelled by this gateway.')
            self.store.db.execute('INSERT INTO gateway_call_results VALUES (?,?,?,?,?,?,?)',(call_id,'cancelled','GATEWAY_CALL_CANCELLED',None,self.store.clock(),session.principal_id,reason))
            return self.call_status(session,scope_id,call_id=call_id)
        return self.store._command(session,scope_id,'read',operation_id,'gateway.cancel_unissued',dict(call_id=call_id,reason=reason),action)
