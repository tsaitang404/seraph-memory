"""Bounded, lazy, read-only services for a closed list of no-network reads."""
from contextlib import contextmanager
import threading
import sqlite3
from .core import fail


def eligible(name,arguments):
    return name in ('memory_search','memory_context_build') or (name=='memory_hybrid_search' and arguments.get('use_semantic',False) is False)


class ReadServicePool:
    def __init__(self,service,limit,*,execution_slots=0):
        if type(limit) is not int or not 1<=limit<=10 or type(execution_slots) is not int or not 0<=execution_slots<=limit:raise ValueError('Use bounded read admission and execution slots')
        self._execution=threading.BoundedSemaphore(execution_slots) if execution_slots else None
        self.service=service;self.limit=limit
        self._slots=threading.BoundedSemaphore(limit);self._lock=threading.Lock();self._idle=[];self._closed=False

    def _new(self):
        from .service import ToolService
        reader=self.service.store.open_reader()
        try:return reader,ToolService(reader,[],lexical_index_enabled=self.service.lexical_index_enabled,l2_result_projection=self.service.l2_result_projection,prepared_bodies=self.service.prepared_bodies,l2_source_refresh=self.service.l2_source_refresh)
        except BaseException:reader.close();raise

    @contextmanager
    def lease(self):
        if not self._slots.acquire(blocking=False):fail('SERVER_BUSY','Read connection limit reached; retry later.')
        entry=None;executing=False
        try:
            # Bound admitted waiters by connection slots, before opening a read
            # transaction. Grants/expiry are checked after the wait, never reused.
            if self._execution is not None:
                executing=self._execution.acquire(timeout=5)
                if not executing:fail('SERVER_BUSY','Read execution wait expired; retry later.')
            with self._lock:
                if self._closed:fail('SERVER_BUSY','Read service is closing.')
                if self._idle:entry=self._idle.pop()
            if entry is None:entry=self._new()
            yield entry
        finally:
            try:
                if entry is not None:
                    reader,_=entry
                    try:healthy=not reader.db.in_transaction and reader._depth==0 and reader.db.execute('PRAGMA query_only').fetchone()[0]==1
                    except sqlite3.Error:healthy=False
                    with self._lock:
                        if not self._closed and healthy:self._idle.append(entry);entry=None
                    if entry is not None:
                        slot=getattr(getattr(entry[1],'retrieval',None),'_source_refresh',None)
                        if slot is not None:slot.discard()
                        reader.db.close()
            finally:
                if executing:self._execution.release()
                self._slots.release()

    def call(self,credential,name,arguments):
        if not eligible(name,arguments):fail('INPUT_INVALID','Tool is not a pure pooled read.')
        with self.lease() as (reader,service):
            if self._execution is not None:self.service._recheck_credential(credential)
            with reader.transaction(read_only=True):
                reader.verify_reader_identity()
                return service.call(credential,name,arguments)

    def close(self):
        # Never close an active connection from another thread. Leased entries
        # close on return; server shutdown normally drains handlers first.
        with self._lock:self._closed=True;idle=self._idle;self._idle=[]
        for reader,service in idle:
            slot=getattr(getattr(service,'retrieval',None),'_source_refresh',None)
            if slot is not None:slot.discard()
            reader.close()
