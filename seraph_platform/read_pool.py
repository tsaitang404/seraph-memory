"""Bounded, lazy, read-only services for a closed list of no-network reads."""
from contextlib import contextmanager
import threading
import sqlite3
from .core import fail


def eligible(name,arguments):
    return name in ('memory_search','memory_context_build') or (name=='memory_hybrid_search' and arguments.get('use_semantic',False) is False)


class ReadServicePool:
    def __init__(self,service,limit):
        self.service=service;self.limit=limit
        self._slots=threading.BoundedSemaphore(limit);self._lock=threading.Lock();self._idle=[];self._closed=False

    def _new(self):
        from .service import ToolService
        reader=self.service.store.open_reader()
        try:return reader,ToolService(reader,[],lexical_index_enabled=self.service.lexical_index_enabled)
        except BaseException:reader.close();raise

    @contextmanager
    def lease(self):
        if not self._slots.acquire(blocking=False):fail('SERVER_BUSY','Read connection limit reached; retry later.')
        entry=None
        try:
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
                    if entry is not None:reader.db.close()
            finally:self._slots.release()

    def call(self,credential,name,arguments):
        if not eligible(name,arguments):fail('INPUT_INVALID','Tool is not a pure pooled read.')
        with self.lease() as (reader,service):
            with reader.transaction(read_only=True):
                reader.verify_reader_identity()
                return service.call(credential,name,arguments)

    def close(self):
        # Never close an active connection from another thread. Leased entries
        # close on return; server shutdown normally drains handlers first.
        with self._lock:self._closed=True;idle=self._idle;self._idle=[]
        for reader,_ in idle:reader.close()
