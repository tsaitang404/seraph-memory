"""Bounded pending read groups, not a cache or an authorization certificate.

A trusted host must partition keys by full caller authority and query, seal a
producer BEFORE opening its native snapshot, and independently reauthorize each
recipient. Nothing in this module reads a database or grants access. Native
host integration is separately opt-in; this primitive never enables it.
"""
from dataclasses import dataclass,field
import json
import math
from threading import Event,Lock
from time import monotonic


@dataclass(frozen=True,slots=True)
class BatchOutcome:
    state: str
    value: object = field(default=None,repr=False)


class _Group:
    def __init__(self,key,owner):
        self.key=key;self.owner=owner;self.members={owner}
        self.started=Event();self.done=Event();self.started_at=None
        self.state='pending';self.payload=None


class ReadParticipant:
    __slots__=('_manager','_group','_token','_released')
    def __init__(self,manager,group,token):
        self._manager=manager;self._group=group;self._token=token;self._released=False
    @property
    def producer(self):
        with self._manager._lock:
            self._manager._member(self)
            return self._token is self._group.owner
    @property
    def started_at(self):
        with self._manager._lock:
            self._manager._member(self);return self._group.started_at
    def seal(self):return self._manager._seal(self)
    def finish(self,value):return self._manager._finish(self,value)
    def abort(self):return self._manager._abort(self)
    def wait_started(self,timeout=0):
        self._manager._wait(self,self._group.started,timeout)
        with self._manager._lock:
            self._manager._member(self);return self._group.started_at is not None
    def outcome(self,timeout=0):
        self._manager._wait(self,self._group.done,timeout)
        with self._manager._lock:
            group=self._manager._member(self);state=group.state;payload=group.payload
        value=json.loads(payload) if state=='shared' else None
        with self._manager._lock:self._manager._member(self)
        return BatchOutcome(state,value)
    def release(self):return self._manager._release(self)
    def __enter__(self):
        with self._manager._lock:self._manager._member(self)
        return self
    def __exit__(self,*exc):self.release()


class PendingReadBatches:
    def __init__(self,limit=10,*,max_key_bytes=16384,max_result_bytes=1048576):
        if (type(limit) is not int or not 1<=limit<=10 or type(max_key_bytes) is not int
            or not 1<=max_key_bytes<=16384 or type(max_result_bytes) is not int
            or not 256<=max_result_bytes<=1048576):raise ValueError('Use bounded pending read budgets.')
        self.limit=limit;self.max_key_bytes=max_key_bytes;self.max_result_bytes=max_result_bytes
        self._lock=Lock();self._pending={};self._groups=set();self._active=0;self._closed=False

    def join(self,key):
        if type(key) is not bytes or not 0<len(key)<=self.max_key_bytes:raise ValueError('Use a bounded opaque native read key.')
        with self._lock:
            if self._closed or self._active>=self.limit:raise RuntimeError('Pending read admission unavailable.')
            token=object();group=self._pending.get(key)
            if group is None:
                group=_Group(key,token);self._pending[key]=group;self._groups.add(group)
            else:group.members.add(token)
            self._active+=1
            return ReadParticipant(self,group,token)

    def _member(self,ticket):
        if ticket._manager is not self or ticket._released or ticket._token not in ticket._group.members:
            raise RuntimeError('Read participant is no longer active.')
        return ticket._group

    def _owner(self,ticket):
        group=self._member(ticket)
        if ticket._token is not group.owner:raise PermissionError('Only the native producer may settle this group.')
        return group

    def _drop_pending(self,group):
        if self._pending.get(group.key) is group:del self._pending[group.key]

    def _settle(self,group,state,payload=None):
        self._drop_pending(group);group.state=state;group.payload=payload
        group.started.set();group.done.set()

    def _seal(self,ticket):
        with self._lock:
            group=self._owner(ticket)
            if self._closed or group.state!='pending' or group.started_at is not None:
                raise RuntimeError('Pending read group cannot start.')
            self._drop_pending(group);group.started_at=monotonic();group.started.set()
            return group.started_at

    def _encode(self,value):
        if type(value) is not dict:return None
        chunks=[];size=0
        encoder=json.JSONEncoder(ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False)
        try:
            for chunk in encoder.iterencode(value):
                raw=chunk.encode('utf-8');size+=len(raw)
                if size>self.max_result_bytes:return None
                chunks.append(raw)
        except (TypeError,ValueError,UnicodeError,RecursionError):return None
        return b''.join(chunks)

    def _finish(self,ticket,value):
        with self._lock:
            group=self._owner(ticket)
            if group.state!='pending' or group.started_at is None:raise RuntimeError('Seal a native read group before completion.')
        # Serialization never holds the admission lock. Only immutable JSON
        # bytes are retained; every recipient gets a fresh public wire value.
        payload=self._encode(value)
        with self._lock:
            group=self._owner(ticket)
            if group.state!='pending':raise RuntimeError('Read group already settled.')
            self._settle(group,'shared' if payload is not None else 'independent',payload)
        return payload is not None

    def _abort(self,ticket):
        with self._lock:
            group=self._owner(ticket)
            if group.state!='pending':return False
            self._settle(group,'aborted');return True

    def _wait(self,ticket,event,timeout):
        if type(timeout) not in (int,float) or not math.isfinite(timeout) or not 0<=timeout<=5:
            raise ValueError('Use a bounded wait of at most five seconds.')
        with self._lock:self._member(ticket)
        event.wait(timeout)

    def _release(self,ticket):
        with self._lock:
            if ticket._released:return False
            group=self._member(ticket)
            if ticket._token is group.owner and group.state=='pending':self._settle(group,'aborted')
            group.members.remove(ticket._token);ticket._released=True;self._active-=1
            if not group.members:
                self._drop_pending(group);self._groups.remove(group);group.payload=None;group.key=b''
            return True

    def statistics(self):
        with self._lock:
            return {'participants':self._active,'open_groups':len(self._pending),'live_groups':len(self._groups),
                'retained_key_bytes':sum(len(g.key) for g in self._groups),
                'retained_payload_bytes':sum(len(g.payload) for g in self._groups if g.payload is not None),
                'closed':self._closed}

    def close(self):
        with self._lock:
            self._closed=True
            for group in list(self._pending.values()):self._settle(group,'aborted')
