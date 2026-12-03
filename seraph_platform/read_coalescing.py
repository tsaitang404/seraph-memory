"""Opt-in pending-only L2 reads. Every recipient retains live authority checks."""
import json
from time import monotonic
from .core import Session,_authority,fail
from .read_request_batches import PendingReadBatches


def _key(credential,name,arguments):
    ceiling=_authority.get()
    value={'principal':credential.principal_id,'credential_digest':credential.digest,
        'credential_scopes':sorted(credential.scope_ids),'credential_permissions':None if credential.permissions is None else sorted(credential.permissions),
        'expires_at':credential.expires_at,'authority':None if ceiling is None else [sorted(ceiling[0]),sorted(ceiling[1])],
        'tool':name,'arguments':arguments}
    chunks=[];size=0
    try:
        for chunk in json.JSONEncoder(ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).iterencode(value):
            raw=chunk.encode('utf-8');size+=len(raw)
            if size>16384:return None
            chunks.append(raw)
    except (TypeError,ValueError,UnicodeError,RuntimeError):return None
    return b''.join(chunks)


def _remaining(admitted_at,started_at=None):
    # Only pre-snapshot admission waiting consumes this budget. Independent
    # fallback does not reset it, nor charge prior native computation as wait.
    spent=max(0,(monotonic() if started_at is None else started_at)-admitted_at)
    remaining=5-spent
    if remaining<=0:fail('SERVER_BUSY','Read execution wait expired; retry later.')
    return min(5,remaining)


class QueuedReadCoalescer:
    def __init__(self,limit):self.groups=PendingReadBatches(limit)

    def _authorize_recipient(self,pool,credential,scope):
        pool.service._recheck_credential(credential)
        if not isinstance(scope,str) or scope not in credential.scope_ids:fail('NOT_FOUND','Scope is unavailable.')
        with pool.service.store.transaction(read_only=True):
            pool.service.store._authorize(Session(credential.principal_id),scope,'read',_fresh=True)

    def _independent(self,pool,credential,name,arguments,admitted_at,started_at):
        with pool._lock:
            if pool._closed:fail('SERVER_BUSY','Read service is closing.')
        result=pool._call_native(credential,name,arguments,_admitted=True,
            _execution_timeout=_remaining(admitted_at,started_at))
        self._authorize_recipient(pool,credential,arguments['scope_id'])
        return result

    def call(self,pool,credential,name,arguments):
        with pool._lock:
            if pool._closed:fail('SERVER_BUSY','Read service is closing.')
        # A caller-owned primary transaction could pin an older grant view.
        # Keep the original independent reader path rather than sharing a
        # result whose delivery check would nest in that transaction.
        if pool.service.store.db.in_transaction:return pool._call_native(credential,name,arguments)
        key=_key(credential,name,arguments)
        if key is None:return pool._call_native(credential,name,arguments)
        # Freeze the admitted wire arguments as well as their key. A Python
        # caller mutating its dictionary must not change the producer query or
        # the scope independently reauthorized for delivery.
        arguments=json.loads(key)['arguments']
        if arguments.get('layer','L2')!='L2':return pool._call_native(credential,name,arguments)
        if not pool._slots.acquire(blocking=False):fail('SERVER_BUSY','Read connection limit reached; retry later.')
        admitted_at=monotonic()
        try:
            try:ticket=self.groups.join(key)
            except RuntimeError:fail('SERVER_BUSY','Read service is closing.')
            with ticket:
                if ticket.producer:
                    try:
                        result=pool._call_native(credential,name,arguments,_admitted=True,
                            _execution_timeout=_remaining(admitted_at),_before_snapshot=ticket.seal)
                        ticket.finish(result)
                        self._authorize_recipient(pool,credential,arguments['scope_id'])
                        return result
                    finally:ticket.abort()
                started=ticket.wait_started(_remaining(admitted_at))
                self._authorize_recipient(pool,credential,arguments['scope_id'])
                if not started:
                    if ticket.outcome().state=='aborted':
                        return self._independent(pool,credential,name,arguments,admitted_at,None)
                    fail('SERVER_BUSY','Grouped read did not start; retry later.')
                # The old native path has no computation timeout. Wait in
                # bounded intervals; producer finally/close always settles it.
                while True:
                    outcome=ticket.outcome(5)
                    if outcome.state!='pending':break
                self._authorize_recipient(pool,credential,arguments['scope_id'])
                if outcome.state=='shared':return outcome.value
                # Oversize results and producer errors are not empty successes
                # or cached exceptions. Run this recipient's native path once.
                return self._independent(pool,credential,name,arguments,admitted_at,ticket.started_at)
        finally:pool._slots.release()

    def close(self):self.groups.close()
