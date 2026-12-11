"""Bounded reads; semantic preparation is separate from no-network snapshots."""
from contextlib import contextmanager
import threading
import sqlite3
from .core import fail,Session


def eligible(name,arguments):
    return name in ('memory_search','memory_context_build') or (name=='memory_hybrid_search' and arguments.get('use_semantic',False) is False)


def staged_semantic(name,arguments):
    return name=='memory_semantic_search' or name=='memory_hybrid_search' and arguments.get('use_semantic') is True


class ReadServicePool:
    def __init__(self,service,limit,*,execution_slots=0,coalesce_pending_reads=False):
        if type(limit) is not int or not 1<=limit<=10 or type(execution_slots) is not int or not 0<=execution_slots<=limit:raise ValueError('Use bounded read admission and execution slots')
        if type(coalesce_pending_reads) is not bool or coalesce_pending_reads and not execution_slots:raise ValueError('Pending coalescing requires explicit execution slots')
        self._execution=threading.BoundedSemaphore(execution_slots) if execution_slots else None
        self._coalescer=None
        if coalesce_pending_reads:
            from .read_coalescing import QueuedReadCoalescer
            self._coalescer=QueuedReadCoalescer(limit)
        self.service=service;self.limit=limit
        self._slots=threading.BoundedSemaphore(limit);self._lock=threading.Lock();self._idle=[];self._closed=False

    def _new(self):
        from .service import ToolService
        reader=self.service.store.open_reader()
        try:return reader,ToolService(reader,[],lexical_index_enabled=self.service.lexical_index_enabled,l2_result_projection=self.service.l2_result_projection,prepared_bodies=self.service.prepared_bodies,l2_source_refresh=self.service.l2_source_refresh,vector_numeric_facts=self.service.vectors.numeric_facts,vector_numeric_kernel=self.service.vectors.numeric_kernel)
        except BaseException:reader.close();raise

    @contextmanager
    def lease(self,*,_admitted=False,_execution_timeout=5):
        if not _admitted and not self._slots.acquire(blocking=False):fail('SERVER_BUSY','Read connection limit reached; retry later.')
        entry=None;executing=False
        try:
            # Bound admitted waiters by connection slots, before opening a read
            # transaction. Grants/expiry are checked after the wait, never reused.
            if self._execution is not None:
                executing=self._execution.acquire(timeout=_execution_timeout)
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
                        for name in ('_source_refresh','_l3_source_refresh'):
                            slot=getattr(getattr(entry[1],'retrieval',None),name,None)
                            if slot is not None:slot.discard()
                        reader.db.close()
            finally:
                if executing:self._execution.release()
                if not _admitted:self._slots.release()

    def call(self,credential,name,arguments):
        if not eligible(name,arguments):fail('INPUT_INVALID','Tool is not a pure pooled read.')
        if self._coalescer is not None and name=='memory_search' and arguments.get('layer','L2')=='L2':
            return self._coalescer.call(self,credential,name,arguments)
        return self._call_native(credential,name,arguments)

    def _call_native(self,credential,name,arguments,*,_admitted=False,_execution_timeout=5,_before_snapshot=None):
        with self.lease(_admitted=_admitted,_execution_timeout=_execution_timeout) as (reader,service):
            if _before_snapshot is not None:_before_snapshot()
            if self._execution is not None:self.service._recheck_credential(credential)
            with reader.transaction(read_only=True):
                reader.verify_reader_identity()
                return service.call(credential,name,arguments)

    def call_semantic(self,credential,name,arguments):
        if not staged_semantic(name,arguments):fail('INPUT_INVALID','Use an explicit staged semantic query.')
        # Reserve admission only: no connection, execution slot or SQLite
        # transaction is held across a provider request. No automatic retry.
        if not self._slots.acquire(blocking=False):fail('SERVER_BUSY','Read connection limit reached; retry later.')
        try:
            with self._lock:
                if self._closed:fail('SERVER_BUSY','Read service is closing.')
            self.service._recheck_credential(credential)
            session=Session(credential.principal_id);values=dict(arguments)
            if name=='memory_hybrid_search':
                from .vectors import _hybrid_options
                use_semantic=values.pop('use_semantic',False);candidates=values.pop('candidate_limit',50)
                _hybrid_options(use_semantic,values.get('limit',20),candidates)
                values['fusion_candidates']=candidates
            prepared=self.service.vectors._prepare_search(session,**values)
            with self.lease(_admitted=True) as (reader,service):
                # Includes model time and admission/execution waits. The receipt
                # itself conveys no credential, grant or source authority.
                self.service._recheck_credential(credential)
                with reader.transaction(read_only=True):
                    reader.verify_reader_identity()
                    return service.vectors._finish_search(session,prepared)
        finally:self._slots.release()

    def close(self):
        # Never close an active connection from another thread. Leased entries
        # close on return; server shutdown normally drains handlers first.
        with self._lock:self._closed=True;idle=self._idle;self._idle=[]
        if self._coalescer is not None:self._coalescer.close()
        for reader,service in idle:
            for name in ('_source_refresh','_l3_source_refresh'):
                slot=getattr(getattr(service,'retrieval',None),name,None)
                if slot is not None:slot.discard()
            reader.close()
