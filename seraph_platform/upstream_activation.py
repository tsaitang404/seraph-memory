"""Explicit owner activation: one Core commit under the original private guard.

No private grant write and no network request occur during activation. Any
later grant/guard/config mismatch refuses execution; there is no token fallback.
"""
import json,time
from contextlib import contextmanager,nullcontext,ExitStack
from .core import digest,encode,fail,text,_authority
from .gateway import Gateway
from .privacy import credential_like


def authorization_binding(store,scope,key,*,allow_suspended=False):
    gateway=Gateway(store);row=gateway._row(scope,key);config=json.loads(row['config_json'])
    bound=store.db.execute('SELECT * FROM gateway_authorization_bindings WHERE scope_id=? AND upstream_id=? AND upstream_revision=?',(scope,key,row['revision'])).fetchone()
    if bound is not None:
        if bound['state']=='suspended' and not allow_suspended:fail('GATEWAY_OAUTH_SUSPENDED','This existing reference is suspended; explicit review is required to resume')
        return dict(bound)
    historical=store.db.execute('SELECT 1 FROM gateway_authorization_bindings WHERE (scope_id=? AND upstream_id=?) OR reference=? LIMIT 1',(scope,key,config['credential_ref'])).fetchone()
    if historical:fail('GATEWAY_OAUTH_ACTIVATION_REQUIRED','Review the current configuration and authorization identity; no static fallback')
    return None

class GatewayActivation:
    def __init__(self,vault,client):self.vault=vault;self.client=client;self.store=vault.platform;self.gateway=Gateway(self.store)
    def _reference(self,session,scope,key,*,permission="write"):
        with self.store._lock:
            if self.store.db.in_transaction:fail('GATEWAY_TRANSACTION','Activation must start outside an existing Core transaction')
        self.vault._owner(session)
        with self.store.transaction():
            self.store._authorize(session,scope,permission);row=self.gateway._row(scope,key)
            return json.loads(row['config_json'])['credential_ref']
    def _grant(self,reference,lease):
        with self.vault.transaction():
            row=self.vault._bound_row(reference,lease);generation=self.vault._grant_id(reference)
            if row['state']!='ready' or generation is None:fail('GATEWAY_OAUTH_REAUTH_REQUIRED','Review a ready grant with an explicit identity first')
            if row['binding_json']!=encode(self.client.binding()):fail('GATEWAY_OAUTH_BINDING','Reuse the exact existing client and resource')
            return {'reference':reference,'resource':self.client.resource,'grant_id':generation,'client_binding_digest':digest(self.client.binding()),'guard_digest':digest(lease.metadata),'owner_principal_id':self.vault.owner}
    def _plan(self,session,scope,key,grant,allowed_scopes,*,transition="activate"):
        self.vault._owner(session)
        if allowed_scopes is not None and (not isinstance(allowed_scopes,(list,tuple)) or not all(isinstance(v,str) for v in allowed_scopes)):raise ValueError('Use the live account scope ceiling')
        if allowed_scopes is not None and scope not in allowed_scopes:fail('FORBIDDEN','The selected space is outside this account')
        selected=self.gateway._row(scope,key)
        if json.loads(selected['config_json'])['credential_ref']!=grant['reference']:fail('REVISION_CONFLICT','The selected existing reference changed')
        refs=[];calls=[];jobs=[];all_active=True;all_suspended=True
        for row in self.store.db.execute('SELECT r.* FROM gateway_upstream_heads h JOIN gateway_upstream_revisions r USING(scope_id,upstream_id,revision) JOIN scopes s ON s.id=h.scope_id WHERE s.workspace_id=? ORDER BY h.scope_id,h.upstream_id',(self.vault.workspace,)):
            config=json.loads(row['config_json'])
            if config['credential_ref']!=grant['reference']:continue
            if allowed_scopes is not None and row['scope_id'] not in allowed_scopes:fail('FORBIDDEN','Shared reference has uses outside this account ceiling')
            self.store._authorize(session,row['scope_id'],'maintenance' if transition=='recovery_check' else 'write');plugin=self.gateway.plugins.require(session,row['scope_id'],'gateway','upstreams.configure')
            if row['owner_principal_id']!=self.vault.owner or config['auth']!='bearer' or config['endpoint']!=grant['resource']:fail('GATEWAY_OAUTH_BINDING','Every shared reference must retain the same existing owner and exact resource')
            previous=self.store.db.execute('SELECT * FROM gateway_authorization_bindings WHERE scope_id=? AND upstream_id=? AND upstream_revision=?',(row['scope_id'],row['upstream_id'],row['revision'])).fetchone()
            active=previous is not None and previous['state']=='active' and all(previous[k]==v for k,v in grant.items());all_active=all_active and active
            all_suspended=all_suspended and previous is not None and previous['state']=='suspended'
            refs.append({'scope_id':row['scope_id'],'upstream_id':row['upstream_id'],'upstream_revision':row['revision'],'plugin_revision':plugin['revision'],'name':config['name'],'already_bound':active,'binding_state':None if previous is None else previous['state'],'route_heads_digest':digest([dict(r) for r in self.store.db.execute('SELECT tool_name,revision FROM gateway_route_heads WHERE scope_id=? AND upstream_id=? ORDER BY tool_name',(row['scope_id'],row['upstream_id']))]),'route_policies':self.store.db.execute('SELECT count(*) FROM gateway_route_heads WHERE scope_id=? AND upstream_id=?',(row['scope_id'],row['upstream_id'])).fetchone()[0]})
            calls.extend(r[0] for r in self.store.db.execute('SELECT c.id FROM gateway_calls c LEFT JOIN gateway_call_results r ON r.call_id=c.id WHERE c.scope_id=? AND c.upstream_id=? AND r.call_id IS NULL ORDER BY c.id',(row['scope_id'],row['upstream_id'])))
            jobs.extend(r[0] for r in self.store.db.execute("SELECT r.job_id FROM gateway_requests r JOIN jobs j ON j.id=r.job_id WHERE r.scope_id=? AND r.upstream_id=? AND j.state IN ('queued','running','retry_wait') ORDER BY r.job_id",(row['scope_id'],row['upstream_id'])))
        if not refs or len(refs)>100:fail('GATEWAY_OAUTH_BINDING','Use a bounded complete existing reference set')
        plan={**grant,'transition':transition,'already_suspended':all_suspended,'scope_id':scope,'upstream_id':key,'references':refs,'blocking_calls':calls,'blocking_jobs':jobs,'already_active':all_active,'network_request_made':False,'requires_fresh_discovery_and_policy_review':True,'in_flight_requests_cancelled':False}
        return {**plan,'plan_digest':digest(plan)}
    def preview(self,session,scope,key,*,allowed_scopes=None):
        ceiling=_authority.get()
        if ceiling is not None:allowed_scopes=sorted(ceiling[0] if allowed_scopes is None else ceiling[0]&set(allowed_scopes))
        reference=self._reference(session,scope,key)
        with self.vault._lease(reference,time.monotonic()+1) as lease:
            grant=self._grant(reference,lease)
            with self.store.transaction():return self._plan(session,scope,key,grant,allowed_scopes)
    def apply(self,session,scope,key,*,plan_digest,reason,operation_id,allowed_scopes=None,authorization_guard=nullcontext):
        ceiling=_authority.get()
        if ceiling is not None:allowed_scopes=sorted(ceiling[0] if allowed_scopes is None else ceiling[0]&set(allowed_scopes))
        reason=text(reason,'reason',1500)
        if not isinstance(plan_digest,str) or credential_like(reason):fail('INPUT_INVALID','Use a reviewed plan and non-secret reason')
        reference=self._reference(session,scope,key)
        with self.vault._lease(reference,time.monotonic()+1) as lease:
            grant=self._grant(reference,lease)
            def action():
                plan=self._plan(session,scope,key,grant,allowed_scopes);lease.check()
                if plan['plan_digest']!=plan_digest:fail('REVISION_CONFLICT','Review the current complete reference and grant set')
                if plan['already_active']:fail('GATEWAY_OAUTH_ALREADY_ACTIVE','Reuse the current activation; no new revisions required')
                if plan['blocking_calls'] or plan['blocking_jobs']:fail('GATEWAY_OAUTH_ACTIVATION_BUSY','Finish or recover the original pending operations first')
                affected=[]
                for item in plan['references']:
                    row=self.gateway._row(item['scope_id'],item['upstream_id']);revision=row['revision']+1
                    self.store.db.execute('INSERT INTO gateway_upstream_revisions VALUES (?,?,?,?,?,?,?,?,?)',(item['scope_id'],item['upstream_id'],revision,row['config_json'],row['owner_principal_id'],session.principal_id,reason,operation_id,self.store.clock()))
                    self.store.db.execute('UPDATE gateway_upstream_heads SET revision=? WHERE scope_id=? AND upstream_id=?',(revision,item['scope_id'],item['upstream_id']))
                    self.store.db.execute('INSERT INTO gateway_authorization_bindings VALUES (?,?,?,?,?,?,?,?,?,?,?,?)',(item['scope_id'],item['upstream_id'],revision,grant['reference'],grant['resource'],grant['grant_id'],grant['client_binding_digest'],grant['guard_digest'],grant['owner_principal_id'],operation_id,self.store.clock(),'active'))
                    affected.append({'scope_id':item['scope_id'],'upstream_id':item['upstream_id'],'upstream_revision':revision})
                return {'grant_id':grant['grant_id'],'reference':reference,'affected':affected,'requires_fresh_discovery_and_policy_review':True,'network_request_made':False,'receipt_only':True}
            # Acquire Core SQL before the optional account SQL guard; retain
            # the latter until Core commit/rollback has actually completed.
            with ExitStack() as authorization:
                with self.store.transaction():
                    authorization.enter_context(authorization_guard())
                    result=self.store._command(session,scope,'write',operation_id,'gateway.oauth_activate',{'upstream_id':key,'plan_digest':plan_digest,'reason':reason,'allowed_scopes':allowed_scopes},action)
                return result


    def recovery_check(self,session,scope,key,*,allowed_scopes=None):
        ceiling=_authority.get()
        if ceiling is not None:allowed_scopes=sorted(ceiling[0] if allowed_scopes is None else ceiling[0]&set(allowed_scopes))
        reference=self._reference(session,scope,key,permission='maintenance')
        with self.vault.original_guard_check(session,reference) as private:
            if private['client_binding_digest']!=digest(self.client.binding()):fail('GATEWAY_OAUTH_BINDING','Check the same prepared existing client')
            grant={k:private[k] for k in ('grant_id','client_binding_digest','guard_digest')}
            grant.update(reference=reference,resource=self.client.resource,owner_principal_id=self.vault.owner)
            with self.store.transaction():
                plan=self._plan(session,scope,key,grant,allowed_scopes,transition='recovery_check')
                references=[]
                for item in plan['references']:
                    bound=self.store.db.execute('SELECT * FROM gateway_authorization_bindings WHERE scope_id=? AND upstream_id=? AND upstream_revision=?',(item['scope_id'],item['upstream_id'],item['upstream_revision'])).fetchone()
                    matches=bound is not None and private['grant_id'] is not None and all(bound[k]==v for k,v in grant.items())
                    from .maintenance import ScopeMaintenance
                    maintenance=ScopeMaintenance(self.store).get(session,item['scope_id'])
                    references.append({**item,'authorization_identity_matches':matches,'scope_frozen':maintenance['frozen'],'maintenance_revision':maintenance['revision']})
                result={'schema':'seraph.upstream-recovery-check/1','references':references,
                    'authorization':private,'all_current_binding_identities_match':all(r['authorization_identity_matches'] for r in references),
                    'unresolved_calls':len(plan['blocking_calls']),'unfinished_jobs':len(plan['blocking_jobs']),
                    'network_request_made':False,'remote_authorization_verified':False,'ready_for_service_resume':False,
                    'activation_performed':False,'checked_state_is_not_resume_authorization':True}
            return result

    def _suspension_grant(self,session,scope,key):
        reference=self._reference(session,scope,key)
        with self.store.transaction():
            row=self.store.db.execute('SELECT * FROM gateway_authorization_bindings WHERE scope_id=? AND upstream_id=? AND reference=? ORDER BY upstream_revision DESC LIMIT 1',(scope,key,reference)).fetchone()
            if row is None or row['owner_principal_id']!=self.vault.owner:fail('GATEWAY_OAUTH_ACTIVATION_REQUIRED','Only a previously bound existing reference can be suspended')
            return {k:row[k] for k in ('reference','resource','grant_id','client_binding_digest','guard_digest','owner_principal_id')}
    def suspension_preview(self,session,scope,key,*,allowed_scopes=None):
        ceiling=_authority.get()
        if ceiling is not None:allowed_scopes=sorted(ceiling[0] if allowed_scopes is None else ceiling[0]&set(allowed_scopes))
        grant=self._suspension_grant(session,scope,key)
        with self.store.transaction():return self._plan(session,scope,key,grant,allowed_scopes,transition='suspend')
    def suspension_apply(self,session,scope,key,*,plan_digest,reason,operation_id,allowed_scopes=None,authorization_guard=nullcontext):
        ceiling=_authority.get()
        if ceiling is not None:allowed_scopes=sorted(ceiling[0] if allowed_scopes is None else ceiling[0]&set(allowed_scopes))
        reason=text(reason,'reason',1500)
        if not isinstance(plan_digest,str) or credential_like(reason):fail('INPUT_INVALID','Use a reviewed suspension and non-secret reason')
        grant=self._suspension_grant(session,scope,key)
        def action():
            plan=self._plan(session,scope,key,grant,allowed_scopes,transition='suspend')
            if plan['plan_digest']!=plan_digest:fail('REVISION_CONFLICT','Review all current shared references before suspension')
            if plan['already_suspended']:fail('GATEWAY_OAUTH_ALREADY_SUSPENDED','Reuse the existing suspension; no duplicate revisions')
            affected=[]
            for item in plan['references']:
                row=self.gateway._row(item['scope_id'],item['upstream_id']);revision=row['revision']+1
                self.store.db.execute('INSERT INTO gateway_upstream_revisions VALUES (?,?,?,?,?,?,?,?,?)',(item['scope_id'],item['upstream_id'],revision,row['config_json'],row['owner_principal_id'],session.principal_id,reason,operation_id,self.store.clock()))
                self.store.db.execute('UPDATE gateway_upstream_heads SET revision=? WHERE scope_id=? AND upstream_id=?',(revision,item['scope_id'],item['upstream_id']))
                self.store.db.execute('INSERT INTO gateway_authorization_bindings VALUES (?,?,?,?,?,?,?,?,?,?,?,?)',(item['scope_id'],item['upstream_id'],revision,grant['reference'],grant['resource'],grant['grant_id'],grant['client_binding_digest'],grant['guard_digest'],grant['owner_principal_id'],operation_id,self.store.clock(),'suspended'))
                affected.append({'scope_id':item['scope_id'],'upstream_id':item['upstream_id'],'upstream_revision':revision})
            return {'grant_id':grant['grant_id'],'reference':grant['reference'],'affected':affected,'state':'suspended','network_request_made':False,'in_flight_requests_cancelled':False,'remote_credentials_revoked':False,'receipt_only':True}
        # Local denial does not wait for a busy/damaged private token guard.
        # Already issued requests retain their original native receipts.
        with ExitStack() as authorization:
            with self.store.transaction():
                authorization.enter_context(authorization_guard())
                result=self.store._command(session,scope,'write',operation_id,'gateway.oauth_suspend',{'upstream_id':key,'plan_digest':plan_digest,'reason':reason,'allowed_scopes':allowed_scopes},action)
            return result

class ActivatedResolver:
    """Trusted host dispatcher. No automatic OAuth choice or static fallback for bound refs."""
    def __init__(self,vault,providers,*,static_fallback=None):
        self.vault=vault;self.store=vault.platform;self.providers=dict(providers);self.fallback=static_fallback
    def _activation(self,scope,key):
        entry=self.providers.get((scope,key))
        if entry is None:fail('GATEWAY_OAUTH_HOST_REQUIRED','Prepare this exact existing provider first')
        return GatewayActivation(self.vault,entry[0])
    def recovery_check(self,session,scope_id,*,upstream_id):return self._activation(scope_id,upstream_id).recovery_check(session,scope_id,upstream_id)
    def activation_preview(self,session,scope_id,*,upstream_id):return self._activation(scope_id,upstream_id).preview(session,scope_id,upstream_id)
    def activation_apply(self,session,scope_id,*,upstream_id,plan_digest,reason,operation_id):return self._activation(scope_id,upstream_id).apply(session,scope_id,upstream_id,plan_digest=plan_digest,reason=reason,operation_id=operation_id)
    def suspension_preview(self,session,scope_id,*,upstream_id):return self._activation(scope_id,upstream_id).suspension_preview(session,scope_id,upstream_id)
    def suspension_apply(self,session,scope_id,*,upstream_id,plan_digest,reason,operation_id):return self._activation(scope_id,upstream_id).suspension_apply(session,scope_id,upstream_id,plan_digest=plan_digest,reason=reason,operation_id=operation_id)
    def bind_for_gateway(self,binding):
        if not isinstance(binding,dict):fail('GATEWAY_OAUTH_HOST_REQUIRED','Use the immutable native Core binding')
        if binding.get('state')=='suspended':fail('GATEWAY_OAUTH_SUSPENDED','Explicitly review resumption before calling this reference')
        key=(binding.get('scope_id'),binding.get('upstream_id'));entry=self.providers.get(key)
        if entry is None:fail('GATEWAY_OAUTH_HOST_REQUIRED','Prepare this existing provider in the native host')
        client=entry[0]
        if digest(client.binding())!=binding.get('client_binding_digest'):fail('GATEWAY_OAUTH_BINDING','Prepared client differs from the activated identity')
        resolver=_ActivatedBinding(self,binding,client);resolver.check();return resolver
    def resolve_for_gateway(self,reference,resource,**kwargs):
        with self.store.transaction():
            if self.store.db.execute('SELECT 1 FROM gateway_authorization_bindings WHERE reference=? LIMIT 1',(reference,)).fetchone():fail('GATEWAY_OAUTH_HOST_REQUIRED','Use the explicit reviewed per-upstream binding; no fallback')
        return self.fallback(reference) if self.fallback is not None else None

class _ActivatedBinding:
    def __init__(self,host,binding,client):
        self.host=host;self.binding=dict(binding);self.client=client;self.base=host.vault.resolver(client,binding['reference'],expected_grant=binding['grant_id'])
    def check(self):
        with self.host.store.transaction():
            current=authorization_binding(self.host.store,self.binding['scope_id'],self.binding['upstream_id'])
            if current!=self.binding:fail('GATEWAY_OAUTH_ACTIVATION_REQUIRED','The exact reviewed activation changed')
    def resolve_for_gateway(self,reference,resource,*,before_send,**kwargs):
        def guard():self.check();before_send()
        self.check();return self.base.resolve_for_gateway(reference,resource,before_send=guard,**kwargs)
    @contextmanager
    def request_guard(self,reference,resource,token,*,deadline):
        with self.base.request_guard(reference,resource,token,deadline=deadline) as lease:
            if digest(lease.metadata)!=self.binding['guard_digest']:fail('GATEWAY_EXECUTOR_IDENTITY','Activated authorization no longer names its original private guard')
            self.check();yield lease
    def reject_for_gateway(self,*args):return self.base.reject_for_gateway(*args)
