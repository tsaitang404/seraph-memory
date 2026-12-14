"""Explicit foreground verification or adjudication host. No daemon, discovery or automatic model network."""
import argparse,json,os,stat,sqlite3,signal,threading,math
try:
    import fcntl
except ImportError:
    fcntl=None
from contextlib import contextmanager
from pathlib import Path
from .client import PlatformClient,ClientError
from .core import PlatformError
from .models import ModelTransport,strict_json
from .worker import load_secret_map
from .verification_consumer import VerificationConsumer,AdjudicationConsumer
from .verification_delivery import VerificationDelivery,AdjudicationDelivery
from .verification_model import VerificationModelEvaluator


_POSIX_SECURITY = os.name == 'posix'
_NOFOLLOW = getattr(os, 'O_NOFOLLOW', 0)
_NONBLOCK = getattr(os, 'O_NONBLOCK', 0)
_CLOEXEC = getattr(os, 'O_CLOEXEC', 0)


def _private(info, mode):
    return (not _POSIX_SECURITY
            or info.st_uid == os.getuid()
            and stat.S_IMODE(info.st_mode) == mode)


def load_configuration(path):
    path=Path(path).absolute()
    if path.resolve()!=path:raise ClientError('CLIENT_CONFIGURATION')
    fd=os.open(path,os.O_RDONLY|_NOFOLLOW|_NONBLOCK)
    with os.fdopen(fd,'r',encoding='utf-8') as stream:
        info=os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or not _private(info,0o600) or info.st_nlink!=1 or info.st_size>65536:raise ClientError('CLIENT_CONFIGURATION')
        value=strict_json(stream.read(65537))
    required={'endpoint','scope_id','credential_ref','credential_file','delivery_path','model_revision'}
    optional={'stage','model_credential_file','skill_id','skill_revision','lease_seconds','timeout'}
    if not isinstance(value,dict) or not required<=set(value) or set(value)-required-optional:raise ClientError('CLIENT_CONFIGURATION')
    if value.get('stage','verify') not in ('verify','adjudicate','source-review','source-adjudicate'):raise ClientError('CLIENT_CONFIGURATION')
    for key in ('endpoint','scope_id','credential_ref','credential_file','delivery_path'):
        if not isinstance(value[key],str) or not value[key]:raise ClientError('CLIENT_CONFIGURATION')
    for key in ('credential_file','delivery_path','model_credential_file'):
        if key in value and (not isinstance(value[key],str) or not Path(value[key]).is_absolute()):raise ClientError('CLIENT_CONFIGURATION')
    for key,minimum,maximum,default in (('model_revision',1,2**63-1,None),('skill_revision',0,2**63-1,0),('lease_seconds',1,3600,60),('timeout',1,300,30)):
        selected=value.get(key,default)
        if type(selected) is not int or not minimum<=selected<=maximum:raise ClientError('CLIENT_CONFIGURATION')
    if not isinstance(value.get('skill_id','memory.verify'),str) or not value.get('skill_id','memory.verify'):raise ClientError('CLIENT_CONFIGURATION')
    return value


def lock_journal(path,*,shared=False):
    """Linux cooperative ownership of the actual journal inode; no PID lock file."""
    fd=os.open(path,(os.O_RDONLY if shared else os.O_RDWR|os.O_CREAT)|_NOFOLLOW|_NONBLOCK|_CLOEXEC,0o600)
    try:
        info=os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or not _private(info,0o600) or info.st_nlink!=1:
            raise ClientError('CLIENT_CONFIGURATION')
        if fcntl is not None:
            try:fcntl.flock(fd,(fcntl.LOCK_SH if shared else fcntl.LOCK_EX)|fcntl.LOCK_NB)
            except BlockingIOError:raise ClientError('CLIENT_HOST_BUSY') from None
        check_journal(path,fd)
        return fd
    except Exception:os.close(fd);raise


def check_journal(path,fd):
    original=os.fstat(fd);current=os.stat(path,follow_symlinks=False)
    if ((original.st_dev,original.st_ino)!=(current.st_dev,current.st_ino) or not stat.S_ISREG(current.st_mode)
            or not _private(current,0o600) or current.st_nlink!=1):
        raise ClientError('CLIENT_JOURNAL_REPLACED')


def run_consumer(consumer,stop,*,poll_seconds=2.,emit,check_owner=None):
    """Foreground loop; uncertain reports require explicit recovery, never auto-replay."""
    if type(poll_seconds) not in (int,float) or not math.isfinite(poll_seconds) or not .1<=poll_seconds<=60:raise ClientError('CLIENT_CONFIGURATION')
    while not stop.is_set():
        if check_owner is not None:check_owner()
        result=consumer.run_once()
        if not isinstance(result,dict) or result.get('state') not in ('reported','superseded','retired','idle','deferred','report_retry_required','unconfirmed'):raise ClientError('CLIENT_RESPONSE_INVALID')
        result=_recover_pending(consumer,result)
        emit(result)
        if result['state'] in ('report_retry_required','unconfirmed'):return 3
        stop.wait(poll_seconds)
    emit({'state':'stopped','model_call_cancelled':False})
    return 0


def _recover_pending(consumer,result):
    if result.get('state') not in ('report_retry_required','unconfirmed'):return result
    reconcile=getattr(consumer,'reconcile_input_change',None)
    if callable(reconcile):
        try:observed=reconcile()
        except ClientError:return result
        if isinstance(observed,dict) and observed.get('state') in ('superseded','retired'):return observed
    return result


def configured_client(config,*,enabled=False):
    def resolve(reference):return load_secret_map(config['credential_file'])[reference]
    client=PlatformClient(config['endpoint'],config['scope_id'],config['credential_ref'],resolve,timeout=config.get('timeout',30))
    def model_secret(reference):
        if 'model_credential_file' not in config:raise ClientError('MODEL_CREDENTIAL_UNCONFIGURED')
        return load_secret_map(config['model_credential_file'])[reference]
    evaluator_type=VerificationModelEvaluator;default_skill='memory.verify'
    if config.get('stage')=='source-review':
        from .source_review_model import SourceReviewModelEvaluator
        evaluator_type=SourceReviewModelEvaluator;default_skill='memory.source-review'
    if config.get('stage')=='source-adjudicate':
        from .source_adjudication_model import SourceAdjudicationModelEvaluator
        evaluator_type=SourceAdjudicationModelEvaluator;default_skill='memory.source-adjudicate'
    evaluator=evaluator_type(client,model_revision=config['model_revision'],
        skill_id=config.get('skill_id',default_skill),skill_revision=config.get('skill_revision',0),
        transport=ModelTransport(enabled=enabled,resolve_secret=model_secret))
    return client,evaluator


def consumer_types(config):
    stage=config.get('stage','verify')
    if stage=='verify':return VerificationConsumer,VerificationDelivery
    if stage=='adjudicate':return AdjudicationConsumer,AdjudicationDelivery
    if stage=='source-review':
        from .source_review_consumer import SourceReviewConsumer
        from .source_review_delivery import SourceReviewDelivery
        return SourceReviewConsumer,SourceReviewDelivery
    if stage=='source-adjudicate':
        from .source_adjudication_consumer import SourceAdjudicationConsumer,SourceAdjudicationDelivery
        return SourceAdjudicationConsumer,SourceAdjudicationDelivery
    raise ClientError('CLIENT_CONFIGURATION')


@contextmanager
def open_consumer(path,*,scope_id,enable_model_network=False):
    """Explicit pipeline attachment, retaining the existing actual-journal lock."""
    config=load_configuration(path)
    if config['scope_id']!=scope_id:raise ClientError('CLIENT_CONFIGURATION')
    if enable_model_network is not True:raise ClientError('MODEL_DISABLED')
    client,evaluator=configured_client(config,enabled=True)
    delivery=Path(config['delivery_path']);parent=delivery.parent.stat()
    if (delivery.parent.resolve()!=delivery.parent or not _private(parent,0o700)
            or delivery in {Path(path).absolute(),Path(config['credential_file']),Path(config.get('model_credential_file',config['credential_file']))}):raise ClientError('CLIENT_CONFIGURATION')
    fd=lock_journal(delivery);journal=None
    try:
        consumer_type,delivery_type=consumer_types(config)
        journal=delivery_type(delivery,client)
        consumer=consumer_type(client,evaluator,lease_seconds=config.get('lease_seconds',60),delivery=journal)
        yield consumer,lambda:check_journal(delivery,fd)
    finally:
        try:
            if journal is not None:journal.close()
        finally:os.close(fd)


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config',type=Path,required=True)
    parser.add_argument('command',choices=['check','run','run-once','status','retry-report','reconcile-report','reconcile-input-change','abandon-report'])
    parser.add_argument('--enable-model-network',action='store_true')
    parser.add_argument('--poll-seconds',type=float)
    parser.add_argument('--expected-job-id');parser.add_argument('--expected-fencing-token',type=int)
    parser.add_argument('--reason');parser.add_argument('--confirm-abandon',action='store_true')
    args=parser.parse_args(argv);journal=None;handlers={};guard_fd=None
    try:
        config=load_configuration(args.config)
        interval=2. if args.poll_seconds is None else args.poll_seconds
        if (args.command!='run' and args.poll_seconds is not None) or not math.isfinite(interval) or not .1<=interval<=60:raise ClientError('CLIENT_CONFIGURATION')
        if args.command!='abandon-report' and (args.expected_job_id is not None or args.expected_fencing_token is not None or args.reason is not None or args.confirm_abandon):raise ClientError('CLIENT_CONFIGURATION')
        if args.command in ('run','run-once') and not args.enable_model_network:
            print(json.dumps({'state':'blocked','reason':'MODEL_DISABLED'}));return 2
        if args.command not in ('run','run-once') and args.enable_model_network:raise ClientError('CLIENT_CONFIGURATION')
        client,evaluator=configured_client(config,enabled=args.command in ('run','run-once') and args.enable_model_network)
        if args.command=='check':
            model,skill=evaluator.preflight()
            print(json.dumps({'state':'preflight_passed','stage':config.get('stage','verify'),'accept_permission_verified':False,'model_revision':model['revision'],
                'skill':{'skill_id':skill['skill_id'],'revision':skill['revision'],'content_digest':skill['content_digest']},
                'model_network_called':False,'work_permission_verified':False,'journal_checked':False,
                'provider_quality_proven':False}))
            return 0
        delivery=Path(config['delivery_path']);parent=delivery.parent.stat()
        if (delivery.parent.resolve()!=delivery.parent or not _private(parent,0o700)
                or delivery in {args.config.absolute(),Path(config['credential_file']),Path(config.get('model_credential_file',config['credential_file']))}):raise ClientError('CLIENT_CONFIGURATION')
        try:delivery.lstat()
        except FileNotFoundError:
            if args.command not in ('run','run-once'):
                print(json.dumps({'state':'no_pending_report'}));return 0
        if delivery.is_symlink():raise ClientError('CLIENT_CONFIGURATION')
        guard_fd=lock_journal(delivery,shared=args.command=='status')
        if args.command=='status' and os.fstat(guard_fd).st_size==0:
            print(json.dumps({'state':'blocked','reason':'JOURNAL_UNINITIALIZED'}));return 3
        consumer_type,delivery_type=consumer_types(config)
        journal=delivery_type(config['delivery_path'],client)
        consumer=consumer_type(client,evaluator,lease_seconds=config.get('lease_seconds',60),delivery=journal)
        check_journal(delivery,guard_fd)
        if args.command=='run':
            stop=threading.Event()
            def request_stop(*_):stop.set()
            for signum in (signal.SIGINT,signal.SIGTERM):
                handlers[signum]=signal.getsignal(signum);signal.signal(signum,request_stop)
            return run_consumer(consumer,stop,poll_seconds=interval,emit=lambda value:print(json.dumps(value,ensure_ascii=False,allow_nan=False),flush=True),check_owner=lambda:check_journal(delivery,guard_fd))
        elif args.command=='run-once':
            check_journal(delivery,guard_fd);result=_recover_pending(consumer,consumer.run_once())
        elif args.command=='status':result=consumer.pending_status()
        elif args.command=='retry-report':result=consumer.retry_report()
        elif args.command=='reconcile-report':result=consumer.reconcile_report()
        elif args.command=='reconcile-input-change':result=consumer.reconcile_input_change()
        else:result=consumer.abandon_report(expected_job_id=args.expected_job_id,expected_fencing_token=args.expected_fencing_token,reason=args.reason,confirm_abandon=args.confirm_abandon)
        print(json.dumps(result,ensure_ascii=False,allow_nan=False))
        return 3 if result['state'] in ('report_retry_required','unconfirmed','deferred') else 0
    except (ClientError,PlatformError,OSError,ValueError,TypeError,KeyError,sqlite3.Error) as error:
        if isinstance(error,ClientError) and error.code=='CLIENT_HOST_BUSY':
            print(json.dumps({'state':'blocked','reason':'VERIFICATION_HOST_BUSY'}));return 3
        print(json.dumps({'state':'failed','reason':'VERIFICATION_HOST_FAILED'}));return 1
    finally:
        for signum,handler in handlers.items():signal.signal(signum,handler)
        try:
            if journal is not None:journal.close()
        finally:
            if guard_fd is not None:os.close(guard_fd)


if __name__=='__main__':raise SystemExit(main())
