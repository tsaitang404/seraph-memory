"""Bounded host-only numeric facts, never knowledge or authorization results.

Every hit binds exact canonical JSON bytes and dimensions to immutable packed
float64 values. Scope/revision/generation keys are only lookup hints. All live
knowledge gates must run before calling this cache. No disk or database writes.
"""
from dataclasses import dataclass
import hashlib
import json
import struct
import sys
from threading import RLock


@dataclass(frozen=True,slots=True)
class _Fact:
    dimensions:int
    raw_digest:bytes
    payload:bytes
    payload_digest:bytes
    charge:int


class VectorNumericFacts:
    HEADER=4096
    MAX_ENTRIES=4096
    MAX_BYTES=16*1024*1024

    def __init__(self,*,budget=MAX_BYTES):
        if type(budget) is not int or not self.HEADER+256<=budget<=self.MAX_BYTES:
            raise ValueError('Use a bounded native numeric-fact budget.')
        self.budget=budget;self._entries={};self._lock=RLock();self._normalizer=None
        self._used=self.HEADER+sys.getsizeof(self._entries);self._peak=self._used
        self._hits=self._misses=self._rejected=self._invalidations=0

    def _drop(self,key):
        if self._entries.pop(key,None) is not None:
            self._entries=dict(self._entries)
            self._used=self.HEADER+sys.getsizeof(self._entries)+sum(value.charge for value in self._entries.values())

    def vector(self,key,raw,dimensions,normalizer):
        valid=(type(key) is tuple and len(key)==4 and all(type(v) is str and 0<len(v.encode())<=800 for v in key[:2])
               and all(type(v) is int and v>0 for v in key[2:]) and type(raw) is str
               and len(raw)<=8*1024*1024 and type(dimensions) is int and 1<=dimensions<=65536)
        if not valid:return normalizer(json.loads(raw),dimensions)
        with self._lock:
            if self._normalizer is not normalizer:
                self._entries.clear();self._normalizer=normalizer
                self._used=self.HEADER+sys.getsizeof(self._entries)
            fact=self._entries.get(key)
        if fact is not None:
            bound=(fact.dimensions==dimensions and type(fact.payload) is bytes and len(fact.payload)==8*dimensions
                   and fact.raw_digest==hashlib.sha256(raw.encode('utf-8')).digest()
                   and fact.payload_digest==hashlib.sha256(fact.payload).digest())
            if bound:
                # Immutable bytes own the exact normalized float64 bits. On
                # little-endian hosts iterate without allocating a full tuple
                # of boxed floats for every hit; no writable view escapes.
                values=(memoryview(fact.payload).cast('d') if sys.byteorder=='little'
                        else struct.unpack('<'+str(dimensions)+'d',fact.payload))
                with self._lock:self._hits+=1
                return values
            with self._lock:
                self._invalidations+=1;self._drop(key)
        with self._lock:self._misses+=1
        # All admission values are computed here, never accepted from callers.
        values=normalizer(json.loads(raw),dimensions)
        key_size=sys.getsizeof(key)+sum(sys.getsizeof(value) for value in key)
        with self._lock:
            if (self._normalizer is not normalizer or len(self._entries)>=self.MAX_ENTRIES
                    or self._used+8*dimensions+key_size+512>self.budget):
                self._rejected+=1;return values
        payload=struct.pack('<'+str(dimensions)+'d',*values)
        raw_digest=hashlib.sha256(raw.encode('utf-8')).digest();payload_digest=hashlib.sha256(payload).digest()
        provisional=_Fact(dimensions,raw_digest,payload,payload_digest,0)
        charge=key_size+sys.getsizeof(provisional)+sum(sys.getsizeof(value) for value in
            (dimensions,raw_digest,payload,payload_digest,0))+64
        fact=_Fact(dimensions,raw_digest,payload,payload_digest,charge)
        with self._lock:
            if self._normalizer is not normalizer:
                self._rejected+=1;return values
            if key in self._entries:return values
            # Reserve dictionary resize work before insertion as well as the
            # retained entry; the actual retained size is checked below too.
            reserve=max(1024,2*sys.getsizeof(self._entries))
            if len(self._entries)>=self.MAX_ENTRIES or self._used+charge+reserve>self.budget:
                self._rejected+=1;return values
            before=sys.getsizeof(self._entries);self._entries[key]=fact
            cost=charge+max(0,sys.getsizeof(self._entries)-before)
            if self._used+cost>self.budget:
                self._drop(key);self._rejected+=1
            else:self._used+=cost;self._peak=max(self._peak,self._used)
        return values

    def statistics(self):
        with self._lock:
            return {'entries':len(self._entries),'accounted_bytes':self._used,'peak_accounted_bytes':self._peak,
                    'budget_bytes':self.budget,'hits':self._hits,'misses':self._misses,
                    'rejected_admissions':self._rejected,'invalidations':self._invalidations}

    def clear(self):
        with self._lock:
            self._entries.clear();self._normalizer=None;self._used=self.HEADER+sys.getsizeof(self._entries)
