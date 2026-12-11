"""Opt-in private report journal built on the existing local delivery outbox."""
import hashlib,json,math
from .client import ClientError
from .delivery import SessionDelivery
from .privacy import credential_like


class VerificationDelivery(SessionDelivery):
    """Dedicated file, same private-directory and FULL transaction contract.

    Payload contains the bounded proposal and source IDs, never source bodies,
    tokens or credentials. Sending and validating receipts belong to the consumer.
    """
    REPORT_KIND="verification-report/v1"
    APPLY_ASSESSMENT=False

    def __init__(self,path,client):
        super().__init__(path,client)
        if self._db.execute("SELECT 1 FROM deliveries WHERE kind!=? LIMIT 1",(self.REPORT_KIND,)).fetchone():
            self.close();raise ClientError('DELIVERY_DATABASE_INVALID')

    @classmethod
    def _payload(cls,arguments):
        if (not isinstance(arguments,dict) or set(arguments) not in ({'job_id','fencing_token','outcome','confidence','evidence','reason','apply_assessment'},{'job_id','fencing_token','outcome','confidence','evidence','reason','apply_assessment','model_provenance'})
                or not isinstance(arguments['job_id'],str) or not arguments['job_id'] or len(arguments['job_id'])>200
                or type(arguments['fencing_token']) is not int or arguments['fencing_token']<1
                or arguments['apply_assessment'] is not cls.APPLY_ASSESSMENT
                or arguments['outcome'] not in ('verified','rejected','uncertain')
                or (cls.APPLY_ASSESSMENT and arguments['outcome']=='uncertain')
                or type(arguments['confidence']) not in (float,int) or not math.isfinite(arguments['confidence']) or not 0<=arguments['confidence']<=1
                or not isinstance(arguments['reason'],str) or not arguments['reason'].strip() or len(arguments['reason'])>2000
                or arguments['reason']!=arguments['reason'].strip() or credential_like(arguments['reason'])
                or not isinstance(arguments['evidence'],list) or not 1<=len(arguments['evidence'])<=98):
            raise ClientError('DELIVERY_ARGUMENTS_INVALID')
        if 'model_provenance' in arguments:
            from .verification_provenance import valid_model_provenance
            if not valid_model_provenance(arguments['model_provenance']):raise ClientError('DELIVERY_ARGUMENTS_INVALID')
        seen=set()
        for ref in arguments['evidence']:
            if (not isinstance(ref,dict) or set(ref)!={'source_id','source_revision'} or not isinstance(ref['source_id'],str)
                    or not ref['source_id'] or len(ref['source_id'])>200 or type(ref['source_revision']) is not int or ref['source_revision']<1):
                raise ClientError('DELIVERY_ARGUMENTS_INVALID')
            key=(ref['source_id'],ref['source_revision'])
            if key in seen:raise ClientError('DELIVERY_ARGUMENTS_INVALID')
            seen.add(key)
        payload=json.dumps(arguments,sort_keys=True,ensure_ascii=False,allow_nan=False)
        if len(payload.encode())>65536:raise ClientError('DELIVERY_ARGUMENTS_INVALID')
        return payload

    def enqueue_report(self,arguments):
        payload=self._payload(arguments);key='verification:'+hashlib.sha256(payload.encode()).hexdigest()
        with self._lock:
            self._db.execute('BEGIN IMMEDIATE')
            try:
                existing=self._db.execute('SELECT operation_id FROM deliveries WHERE receipt IS NULL').fetchall()
                if any(row[0]!=key for row in existing):raise ClientError('DELIVERY_PENDING_REPORT')
                row=self._db.execute('SELECT payload_hash,kind,receipt FROM deliveries WHERE operation_id=?',(key,)).fetchone()
                digest=hashlib.sha256(payload.encode()).hexdigest()
                if row and row[:2]!=(digest,self.REPORT_KIND):raise ClientError('DELIVERY_OPERATION_REUSED')
                if row and row[2] is not None:raise ClientError('DELIVERY_REPORT_RETIRED')
                if not row:self._db.execute("INSERT INTO deliveries(operation_id,payload,payload_hash,kind) VALUES (?,?,?,?)",(key,payload,digest,self.REPORT_KIND))
                self._db.commit()
            except Exception:self._db.rollback();raise
        return key

    def pending_report(self):
        with self._lock:
            rows=self._db.execute('SELECT payload,payload_hash FROM deliveries WHERE receipt IS NULL').fetchall()
            if not rows:return None
            if len(rows)!=1:raise ClientError('DELIVERY_DATABASE_INVALID')
            payload,digest=rows[0]
            if not isinstance(payload,str) or len(payload.encode())>65536 or hashlib.sha256(payload.encode()).hexdigest()!=digest:
                raise ClientError('DELIVERY_DATABASE_INVALID')
            try:arguments=json.loads(payload)
            except ValueError:raise ClientError('DELIVERY_DATABASE_INVALID') from None
            if self._payload(arguments)!=payload:raise ClientError('DELIVERY_DATABASE_INVALID')
            return arguments

    def acknowledge(self,arguments,receipt):
        if (not isinstance(receipt,dict) or set(receipt)!={'state','job_id','job_state','assessment_applied'}
                or receipt.get('job_id')!=arguments.get('job_id') or receipt.get('assessment_applied') is not (self.APPLY_ASSESSMENT and receipt.get('state')=='reported')
                or (receipt.get('state'),receipt.get('job_state')) not in (('reported','succeeded'),('superseded','superseded'),('retired','resumed'))):
            raise ClientError('DELIVERY_ARGUMENTS_INVALID')
        self._record(arguments,receipt)

    def abandon(self,arguments,reason,receipt):
        if (not isinstance(reason,str) or not reason.strip() or len(reason)>2000 or credential_like(reason)
                or not isinstance(receipt,dict) or receipt.get('state')!='abandoned'
                or receipt.get('job_id')!=arguments.get('job_id')
                or type(receipt.get('fencing_token')) is not int or receipt['fencing_token']<1
                or receipt.get('fencing_token')!=arguments.get('fencing_token')
                or receipt.get('remote_task_cancelled') is not False or receipt.get('report_saved') is not None):
            raise ClientError('DELIVERY_ARGUMENTS_INVALID')
        self._record(arguments,{**receipt,'reason':reason})

    def _record(self,arguments,receipt):
        payload=self._payload(arguments);key='verification:'+hashlib.sha256(payload.encode()).hexdigest()
        with self._lock:
            self._db.execute('BEGIN IMMEDIATE')
            try:
                row=self._db.execute('SELECT payload,receipt FROM deliveries WHERE operation_id=?',(key,)).fetchone()
                if row is None:raise ClientError('DELIVERY_NOT_FOUND')
                if row[1] is not None:
                    if json.loads(row[1])!=receipt:raise ClientError('DELIVERY_RECEIPT_CONFLICT')
                else:
                    if row[0]!=payload:raise ClientError('DELIVERY_OPERATION_REUSED')
                    self._db.execute('UPDATE deliveries SET payload=NULL,receipt=?,error=NULL WHERE operation_id=?',(json.dumps(receipt,sort_keys=True),key))
                self._db.commit()
            except Exception:self._db.rollback();raise

    def enqueue(self,*args,**kwargs):raise ClientError('DELIVERY_ARGUMENTS_INVALID')
    def enqueue_snapshot(self,*args,**kwargs):raise ClientError('DELIVERY_ARGUMENTS_INVALID')
    def deliver(self,*args,**kwargs):raise ClientError('DELIVERY_CONSUMER_REQUIRED')


class AdjudicationDelivery(VerificationDelivery):
    """Separate explicitly privileged journal; never reuse a proposal journal."""
    REPORT_KIND='adjudication-report/v1'
    APPLY_ASSESSMENT=True
