"""Synthetic benchmark-only request/group/snapshot provenance, no service hooks."""
from collections import Counter
from contextlib import contextmanager,ExitStack
from threading import Lock,local
from time import perf_counter_ns
from unittest.mock import patch
import json
from seraph_platform import PlatformStore
from seraph_platform.core import _authority
from seraph_platform.read_pool import ReadServicePool
from seraph_platform.read_request_batches import ReadParticipant

HEADER='X-Seraph-Probe'


def authority_key(credential,name,arguments):
    # Deliberately independent of the runtime coalescer key implementation.
    return (credential,_authority.get(),name,json.dumps(arguments,sort_keys=True,ensure_ascii=False,separators=(',',':'),allow_nan=False))


class CoalescingReadObserver:
    def __init__(self,pool,server,expected):
        self.pool=pool;self.server=server;self.expected=expected;self.active=False
        self._lock=Lock();self._local=local();self.requests=[];self.groups={};self.by_trace={};self.clients=[];self.native_executions=0

    def _joined(self,ticket):
        request=getattr(self._local,'request',None)
        if request is None or ticket._manager is not self.pool._coalescer.groups:return
        with self._lock:
            group=self.groups.setdefault(ticket._group,{'id':len(self.groups),'owner':None,'seal_ns':None})
            request['group']=group;request['joined_ns']=perf_counter_ns()
            if ticket._token is ticket._group.owner:group['owner']=request

    def _sealed(self,ticket):
        with self._lock:
            group=self.groups.get(ticket._group)
            if group is not None:group['seal_ns']=perf_counter_ns()

    def snapshot(self,api,credential,name,arguments,*,watermark):
        request=getattr(self._local,'request',None)
        if request is None:raise AssertionError('Native snapshot has no observed HTTP request')
        with self._lock:
            self.native_executions+=1
            request['proof']={'begin_ns':request.get('transaction_ns'),'expected':self.expected.get(watermark),
                              'key':authority_key(credential,name,arguments)}

    def _validate(self,request,value):
        proof=request.get('proof');error=None
        if proof is None:
            group=request.get('group');owner=None if group is None else group['owner']
            proof=None if owner is None else owner.get('proof')
            if group is None or group['seal_ns'] is None:error='UNSEALED_GROUP'
            elif request['joined_ns']>group['seal_ns']:error='LATE_ADMISSION'
            elif proof is None or proof['begin_ns'] is None:error='MISSING_NATIVE_PROOF'
            elif not request['joined_ns']<=group['seal_ns']<=proof['begin_ns']:error='LATE_ADMISSION'
        if proof is None or proof['begin_ns'] is None:error=error or 'MISSING_NATIVE_PROOF'
        elif request['begin_ns']>proof['begin_ns']:error=error or 'LATE_ADMISSION'
        elif request['key']!=proof['key']:error=error or 'WRONG_AUTHORITY_OR_QUERY'
        elif proof['expected'] is None or value!=proof['expected'][1]:error=error or 'WRONG_RESPONSE'
        request['error']=error;request['expected']=None if proof is None else proof['expected']
        request['native']=request.get('proof') is not None

    def check_client(self,trace,status,body):
        with self._lock:
            request=self.by_trace.get(trace);error='MISSING_TRACE' if request is None else request.get('error')
            expected=None if request is None else request.get('expected')
            if request is not None and not request.get('returned'):error=error or 'INCOMPLETE_REQUEST'
            if expected is None or status!=200 or body!={'result':expected[1]}:error=error or 'WRONG_WIRE_RESPONSE'
            self.clients.append({'trace':trace,'valid':error is None,'error':error,'stage':None if expected is None else expected[0]})
            return error is None

    @contextmanager
    def observe(self):
        native_call=ReadServicePool.call;native_transaction=PlatformStore.transaction
        native_init=ReadParticipant.__init__;native_seal=ReadParticipant.seal
        handler=self.server.RequestHandlerClass;native_post=handler.do_POST
        observer=self
        def post(http):
            values=http.headers.get_all(HEADER,[]);text=values[0] if len(values)==1 else ''
            previous=getattr(observer._local,'trace',None)
            observer._local.trace=int(text) if 0<len(text)<=12 and text.isascii() and text.isdigit() else None
            try:return native_post(http)
            finally:observer._local.trace=previous
        def call(pool,credential,name,arguments):
            if pool is not observer.pool:return native_call(pool,credential,name,arguments)
            request={'id':len(observer.requests),'trace':getattr(observer._local,'trace',None),'begin_ns':perf_counter_ns(),
                     'key':authority_key(credential,name,arguments),'group':None,'proof':None,'returned':False}
            with observer._lock:
                request['id']=len(observer.requests);observer.requests.append(request)
                if request['trace'] is None or request['trace'] in observer.by_trace:request['trace_error']=True
                else:observer.by_trace[request['trace']]=request
            previous=getattr(observer._local,'request',None);observer._local.request=request
            try:
                value=native_call(pool,credential,name,arguments)
                with observer._lock:
                    observer._validate(request,value);request['returned']=True
                    if request.get('trace_error'):request['error']='DUPLICATE_OR_MISSING_TRACE'
                return value
            except BaseException:
                with observer._lock:request['error']='NATIVE_REQUEST_FAILED';request['returned']=True
                raise
            finally:observer._local.request=previous
        @contextmanager
        def transaction(store,*,read_only=False):
            with native_transaction(store,read_only=read_only):
                request=getattr(observer._local,'request',None)
                if request is not None and getattr(store,'_reader',False) and store._depth==1:
                    request['transaction_ns']=perf_counter_ns()
                yield
        def initialized(ticket,*args,**kwargs):
            native_init(ticket,*args,**kwargs);observer._joined(ticket)
        def sealed(ticket):
            value=native_seal(ticket);observer._sealed(ticket);return value
        with ExitStack() as stack:
            for target,name,replacement in ((handler,'do_POST',post),(ReadServicePool,'call',call),
                (PlatformStore,'transaction',transaction),(ReadParticipant,'__init__',initialized),(ReadParticipant,'seal',sealed)):
                stack.enter_context(patch.object(target,name,replacement))
            self.active=True
            try:yield self
            finally:self.active=False

    def report(self):
        with self._lock:
            errors=Counter(r.get('error') for r in self.requests if r.get('error'))
            client_errors=Counter(r['error'] for r in self.clients if r['error'])
            return {'requests_observed':len(self.requests),'native_executions':self.native_executions,
                'shared_recipients':sum(not r.get('native',False) and not r.get('error') for r in self.requests),
                'response_checks':len(self.clients),'validation_errors':sum(errors.values())+sum(client_errors.values()),
                'server_error_counts':dict(errors),'client_error_counts':dict(client_errors),
                'response_stage_counts':dict(Counter(str(r['stage']) for r in self.clients)),
                'records':[{'request':r['id'],'trace':r['trace'],'group':None if r['group'] is None else r['group']['id'],
                    'native':r.get('native',False),'valid':not r.get('error'),'error':r.get('error')} for r in self.requests],
                'proof':'independent HTTP trace, pre-seal member timestamp, actual outer read transaction and scoped database watermark; full wire response compared with precomputed native snapshot',
                'private_keys_or_results_output':False}
