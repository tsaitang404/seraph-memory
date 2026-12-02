"""Bounded immutable L2 result projections for one native reader connection.

No authorization decisions or write operations are cached here. The caller must
first authorize inside the current managed snapshot and supply its observation.
"""
from collections import OrderedDict
from dataclasses import dataclass
from datetime import datetime, timezone
import json
import hashlib
from itertools import islice
import sys


@dataclass(frozen=True)
class _Projection:
    version: object
    evaluated_at: object
    next_transition: object
    batches: tuple
    record_count: int
    result_hash: str
    cost: int

    def time_unchanged(self, timestamp):
        try:now=datetime.fromtimestamp(timestamp,timezone.utc)
        except (ValueError,OverflowError,TypeError,OSError):return False
        return now>=self.evaluated_at and (self.next_transition is None or now<self.next_transition)

    def page(self, offset, limit):
        # Decode only intersecting 64-record batches (at most three for the
        # native 100-item page limit). Never expose cached mutable containers.
        first=offset//64;last=min(len(self.batches),(offset+limit+63)//64)
        decoded=[record for batch in self.batches[first:last] for record in json.loads(batch)]
        start=offset%64
        return decoded[start:start+limit]


class L2ResultProjections:
    def __init__(self, *, max_bytes=8*1024*1024, max_entries=4):
        if type(max_bytes) is not int or not 1<=max_bytes<=64*1024*1024 or type(max_entries) is not int or not 1<=max_entries<=16:
            raise ValueError('Use bounded native projection budgets.')
        self.max_bytes=max_bytes;self.max_entries=max_entries
        self._entries=OrderedDict();self._bytes=0;self._version=None
        self._hits=0;self._misses=0;self._oversized=0;self._version_invalidations=0;self._time_invalidations=0

    def clear(self):
        self._entries.clear();self._bytes=0;self._version=None

    def statistics(self):
        return dict(hits=self._hits,misses=self._misses,oversized=self._oversized,version_invalidations=self._version_invalidations,time_invalidations=self._time_invalidations,entries=len(self._entries),accounted_bytes=self._bytes,max_bytes=self.max_bytes)

    def get(self, key, version, timestamp):
        if self._version is not None and not version.matches_prior(self._version):
            self._version_invalidations+=1;self.clear()
        entry=self._entries.get(key)
        if entry is None:
            self._misses+=1;return None
        if not version.matches_prior(entry.version) or not entry.time_unchanged(timestamp):
            if not entry.time_unchanged(timestamp):self._time_invalidations+=1
            self._bytes-=self._entries.pop(key).cost;self._misses+=1
            return None
        self._entries.move_to_end(key);self._hits+=1
        return entry

    def put(self, key, version, validity, records):
        if not version.active():return None
        if self._version is not None and not version.matches_prior(self._version):self.clear()
        encoded=[];cost=512;count=0
        result=hashlib.sha256();result.update(b'[');iterator=iter(records)
        if cost>self.max_bytes:
            self._oversized+=1;return None
        encoder=json.JSONEncoder(ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False)
        while batch:=list(islice(iterator,64)):
            data=encoder.encode(batch).encode('utf-8')
            cost+=sys.getsizeof(data)+8
            if cost>self.max_bytes:
                self._oversized+=1;return None
            if count:result.update(b',')
            result.update(data[1:-1]);count+=len(batch);encoded.append(data)
        result.update(b']')
        entry=_Projection(version,validity.evaluated_at,validity.next_transition,tuple(encoded),count,result.hexdigest(),cost)
        if key in self._entries:self._bytes-=self._entries.pop(key).cost
        while self._entries and (len(self._entries)>=self.max_entries or self._bytes+cost>self.max_bytes):
            _,old=self._entries.popitem(last=False);self._bytes-=old.cost
        self._entries[key]=entry;self._bytes+=cost;self._version=version
        return entry
