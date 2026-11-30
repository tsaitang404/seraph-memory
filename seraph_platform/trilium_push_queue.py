"""Explicit trusted-host queue lane. No scheduler/service is activated here."""
import json
from .core import fail,digest,PlatformError,text
from .client import ClientError
from .queue import JobQueue
from .trilium_delivery import TriliumPushDelivery

KIND='trilium.push/1'


class TriliumPushQueue:
    def __init__(self,store,*,resolver,enabled=False,host_guard=None):
        self.store=store
        self.queue=JobQueue(store)
        self.delivery=TriliumPushDelivery(store,resolver=resolver,enabled=enabled,host_guard=host_guard)

    def enqueue(self,session,scope_id,*,intent_id,operation_id):
        if not isinstance(operation_id,str) or operation_id!=operation_id.strip():fail('INPUT_INVALID','Invalid operation ID.')
        operation_id=text(operation_id,'operation_id',200)
        with self.store.transaction():
            self.store._admin(session)
            def action():
                self.delivery._guard(session,scope_id,intent_id)
                return self.queue.enqueue(session,scope_id,kind=KIND,dedupe_key='trilium.push:'+intent_id,
                    payload=dict(intent_id=intent_id,producer=session.principal_id,operation_id=operation_id),max_attempts=3)
            return self.store._command(session,scope_id,'admin',operation_id,'trilium.enqueue_push',{'intent_id':intent_id},action)

    def _permit(self,session,scope_id,job):
        payload=job['payload']
        if (not isinstance(payload,dict) or set(payload)!={'intent_id','producer','operation_id'}
                or any(not isinstance(value,str) or not 1<=len(value)<=200 for value in payload.values())
                or payload['producer']!=session.principal_id):
            fail('TRILIUM_QUEUE_UNTRUSTED','Use the submitting service identity.')
        principal=self.store._admin(session)
        row=self.store.db.execute('SELECT * FROM operations WHERE workspace_id=? AND principal_id=? AND operation_id=?',
            (principal['workspace_id'],session.principal_id,payload['operation_id'])).fetchone()
        expected=digest({'kind':'trilium.enqueue_push','scope_id':scope_id,'payload':{'intent_id':payload['intent_id']}})
        if not row or row['input_digest']!=expected or json.loads(row['result_json']).get('id')!=job['id']:
            fail('TRILIUM_QUEUE_UNTRUSTED','A generic job is not delivery authorization.')

    def process_one(self,session,scope_id):
        if not self.delivery.enabled:fail('TRILIUM_DELIVERY_DISABLED','Host delivery is disabled.')
        with self.store.transaction():self.store._admin(session)
        job=self.queue.claim(session,scope_id,kinds=[KIND],lease_seconds=3600)
        if job is None:return None
        def barrier():
            row=self.queue._owned(session,scope_id,job['id'],job['fencing_token'])
            self.queue._running(row)
            self._permit(session,scope_id,job)
        try:
            with self.store.transaction():barrier()
            result=self.delivery.send(session,scope_id,intent_id=job['payload']['intent_id'],
                operation_id='trilium-queued-send:'+job['id'],barrier=barrier)
            if result.get('state')!='confirmed':
                return self.queue.retry(session,scope_id,job['id'],job['fencing_token'],
                    error_code='TRILIUM_NEEDS_REVIEW',retryable=False)
            return self.queue.complete(session,scope_id,job['id'],job['fencing_token'],result=result)
        except (ClientError,PlatformError) as exc:
            if getattr(exc,'code',None)=='STALE_LEASE':raise
            retryable=exc.code in ('TRILIUM_TRANSPORT_ERROR','TRILIUM_AUTHENTICATION','TRILIUM_REMOTE_ERROR')
            return self.queue.retry(session,scope_id,job['id'],job['fencing_token'],error_code=exc.code,retryable=retryable)
