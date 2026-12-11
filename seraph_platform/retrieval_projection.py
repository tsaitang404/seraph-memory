"""Bounded immutable L2 result projections for one native reader connection.

No authorization decisions or write operations are cached here. The caller must
first authorize inside the current managed snapshot and supply its observation.
"""
from collections import Counter, OrderedDict
from bisect import bisect_left, bisect_right
from dataclasses import dataclass, replace
from datetime import datetime, timezone
import json
import hashlib
from itertools import islice
import sys
import zlib
from .read_result_codec import COMPRESSED_CODECS,preferred_codec,zstd_template,zstd_compress,zstd_decompress

_MAX_RAW_BLOCK = 8*1024*1024
# Ephemeral blocks: level 4 reduces rebuild cost without widening cache budgets.
_COMPRESSION_LEVEL = 4


class ProjectionUnavailable(Exception):
    """An internal projection cannot be decoded; use canonical retrieval."""


@dataclass(frozen=True)
class _Projection:
    version: object
    evaluated_at: object
    next_transition: object
    batches: tuple
    record_count: int
    result_hash: str
    cost: int
    codec: str
    dictionary: bytes
    raw_lengths: tuple
    record_offsets: tuple

    def time_unchanged(self, timestamp):
        try:now=datetime.fromtimestamp(timestamp,timezone.utc)
        except (ValueError,OverflowError,TypeError,OSError):return False
        return now>=self.evaluated_at and (self.next_transition is None or now<self.next_transition)

    def raw_block(self, index):
        try:
            if len(self.raw_lengths)!=len(self.batches):raise ValueError('Block metadata')
            expected=self.raw_lengths[index]
            if type(expected) is not int or not 2<=expected<=_MAX_RAW_BLOCK:raise ValueError('Block bound')
            data=self.batches[index]
            if self.codec=='zlib':
                decoder=zlib.decompressobj(zdict=self.dictionary)
                raw=decoder.decompress(data,expected+1)
                if len(raw)!=expected or not decoder.eof or decoder.unused_data or decoder.unconsumed_tail:raise ValueError('Incomplete block')
            elif self.codec=='zstd':raw=zstd_decompress(data,self.dictionary,expected)
            elif self.codec=='json':raw=data
            else:raise ValueError('Unknown codec')
            if len(raw)!=expected:raise ValueError('Block length')
            return raw
        except (zlib.error,ValueError,TypeError,IndexError):
            raise ProjectionUnavailable('Projection decode failed.') from None

    def _validated_offsets(self):
        bounds=self.record_offsets
        if (type(self.record_count) is not int or self.record_count<0
            or type(bounds) is not tuple or len(bounds)!=len(self.batches)+1 or not bounds
            or bounds[0]!=0 or bounds[-1]!=self.record_count or any(type(value) is not int for value in bounds)
            or any(not 1<=end-start<=64 for start,end in zip(bounds,bounds[1:]))):
            raise ProjectionUnavailable('Projection block offsets are unavailable.')
        return bounds

    def _rewrite_blocks(self, replacements, *, max_bytes):
        """Pure byte editing, never a new snapshot or permission certificate.

        Preserve the original version/time interval. No cache is published;
        callers still owe complete eligibility and global ordering proofs.
        """
        if type(max_bytes) is not int or not 1<=max_bytes<=64*1024*1024:
            raise ValueError('Use bounded native projection budgets.')
        bounds=self._validated_offsets()
        if (type(replacements) is not dict or any(type(index) is not int or not 0<=index<len(self.batches) for index in replacements)
            or any(type(rows) not in (list,tuple) or len(rows)>64 for rows in replacements.values())):
            raise ValueError('Use existing block indices and bounded replacement records.')
        if self.codec not in ('json',*COMPRESSED_CODECS):raise ProjectionUnavailable('Unknown projection codec.')
        encoder=json.JSONEncoder(ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False)
        from .read_result_encoding import encode_result_batch
        blocks=[];lengths=[];offsets=[0];count=0
        cost=512+(sys.getsizeof(self.dictionary) if self.codec in COMPRESSED_CODECS else 0)
        if cost>max_bytes:return None
        result=hashlib.sha256();result.update(b'[');template=None
        for index in range(len(self.batches)):
            if index in replacements:
                rows=replacements[index]
                if not rows:continue
                raw=encode_result_batch(rows,encoder).encode('utf-8');size=len(rows)
                if len(raw)>_MAX_RAW_BLOCK:return None
                if self.codec in COMPRESSED_CODECS:
                    if template is None:template=L2ResultProjections._template(self.dictionary,codec=self.codec)
                    data=L2ResultProjections._compress(raw,self.dictionary,template=template,codec=self.codec)
                else:data=raw
            else:
                raw=self.raw_block(index);data=self.batches[index];size=bounds[index+1]-bounds[index]
            cost+=L2ResultProjections._cost(data,len(raw))
            if cost>max_bytes:return None
            if count:result.update(b',')
            result.update(raw[1:-1]);count+=size
            blocks.append(data);lengths.append(len(raw));offsets.append(count)
        result.update(b']')
        return replace(self,batches=tuple(blocks),raw_lengths=tuple(lengths),record_offsets=tuple(offsets),record_count=count,result_hash=result.hexdigest(),cost=cost)

    def page(self, offset, limit):
        decoded=[]
        try:
            bounds=self._validated_offsets()
            if offset>=self.record_count:return []
            first=bisect_right(bounds,offset)-1
            last=bisect_left(bounds,min(self.record_count,offset+limit))
            for index in range(first,last):
                values=json.loads(self.raw_block(index))
                if type(values) is not list or len(values)!=bounds[index+1]-bounds[index]:raise ValueError('Block records')
                decoded.extend(values)
        except (ValueError,TypeError,UnicodeError,IndexError):
            raise ProjectionUnavailable('Projection decode failed.') from None
        start=offset-bounds[first]
        return decoded[start:start+limit]


class L2ResultProjections:
    def __init__(self, *, max_bytes=8*1024*1024, max_entries=4, compression_codec='zlib'):
        if type(max_bytes) is not int or not 1<=max_bytes<=64*1024*1024 or type(max_entries) is not int or not 1<=max_entries<=16:
            raise ValueError('Use bounded native projection budgets.')
        if type(compression_codec) is not str or compression_codec not in COMPRESSED_CODECS or (compression_codec=='zstd' and preferred_codec()!='zstd'):
            raise ValueError('Use an available native compression codec.')
        self.compression_codec=compression_codec
        self.max_bytes=max_bytes;self.max_entries=max_entries
        self._entries=OrderedDict();self._bytes=0;self._version=None;self._rebuild_hint=None;self._reused_blocks=0
        self._hits=0;self._misses=0;self._oversized=0;self._version_invalidations=0;self._time_invalidations=0;self._compression_attempts=0;self._decode_failures=0

    def clear(self):
        self._entries.clear();self._bytes=0;self._version=None;self._rebuild_hint=None

    def statistics(self):
        return dict(hits=self._hits,misses=self._misses,oversized=self._oversized,version_invalidations=self._version_invalidations,time_invalidations=self._time_invalidations,entries=len(self._entries),accounted_bytes=self._bytes+(self._rebuild_hint[1].cost if self._rebuild_hint else 0),rebuild_hints=int(self._rebuild_hint is not None),reused_blocks=self._reused_blocks,max_bytes=self.max_bytes,compression_attempts=self._compression_attempts,compressed_entries=sum(entry.codec in COMPRESSED_CODECS for entry in self._entries.values()),decode_failures=self._decode_failures)

    def get(self, key, version, timestamp):
        if self._version is not None and not version.matches_prior(self._version):
            # Retain at most one bounded byte-only rebuild hint, never a hit.
            # New canonical eligibility and encoding must run before reuse.
            prior=self._entries.get(key)
            self._version_invalidations+=1;self.clear()
            if prior is not None and prior.codec in COMPRESSED_CODECS:self._rebuild_hint=(key,prior)
        entry=self._entries.get(key)
        if entry is None:
            self._misses+=1;return None
        if not version.matches_prior(entry.version) or not entry.time_unchanged(timestamp):
            if not entry.time_unchanged(timestamp):self._time_invalidations+=1
            self._bytes-=self._entries.pop(key).cost;self._misses+=1
            return None
        self._entries.move_to_end(key);self._hits+=1
        return entry

    def decode_failed(self, key):
        entry=self._entries.pop(key,None)
        if entry is not None:self._bytes-=entry.cost
        self._decode_failures+=1
        self._hits=max(0,self._hits-1);self._misses+=1

    @staticmethod
    def _cost(data, raw_length):
        return sys.getsizeof(data)+8+sys.getsizeof(raw_length)+8+sys.getsizeof(0)+8

    @staticmethod
    def _template(dictionary,*,codec='zlib'):
        if codec not in COMPRESSED_CODECS:raise ValueError('Unknown compression codec.')
        return zstd_template(dictionary) if codec=='zstd' else zlib.compressobj(_COMPRESSION_LEVEL,zdict=dictionary)

    @staticmethod
    def _compress(data, dictionary, *, template=None,codec='zlib'):
        if codec not in COMPRESSED_CODECS:raise ValueError('Unknown compression codec.')
        if codec=='zstd':return zstd_compress(data,dictionary,template=template)
        # A template belongs only to one put() call and is never fed body data.
        # Copying its pristine dictionary state preserves independent streams.
        try:compressor=template.copy() if template is not None else zlib.compressobj(_COMPRESSION_LEVEL,zdict=dictionary)
        except (zlib.error,ValueError):compressor=zlib.compressobj(_COMPRESSION_LEVEL,zdict=dictionary)
        return compressor.compress(data)+compressor.flush()

    def put(self, key, version, validity, records, *, _block_facts=None):
        iterator=iter(records)
        return self._put_batches(key,version,validity,iter(lambda:list(islice(iterator,64)),[]),_block_facts=_block_facts)

    def _put_batches(self, key, version, validity, batches, *, _block_facts=None):
        """Encode already revalidated records; block boundaries confer no authority."""
        if _block_facts is not None:
            from .read_result_proofs import EncodedBlockFacts
            if type(_block_facts) is not EncodedBlockFacts:raise ValueError('Use the native encoded-facts builder.')
            _block_facts._begin()
        if not version.active():return None
        if self._version is not None and not version.matches_prior(self._version):self.clear()
        hint=self._rebuild_hint[1] if self._rebuild_hint is not None and self._rebuild_hint[0]==key else None
        self._rebuild_hint=None
        def compressed_block(raw, dictionary, index, template):
            if hint is not None and hint.codec==self.compression_codec and hint.dictionary==dictionary and index<len(hint.batches):
                try:
                    if hint.raw_block(index)==raw:
                        self._reused_blocks+=1
                        return hint.batches[index]
                except ProjectionUnavailable:pass
            return self._compress(raw,dictionary,template=template,codec=self.compression_codec)
        encoded=[];lengths=[];offsets=[0];cost=512;count=0;codec='json';dictionary=b'';sources=Counter();template=None
        result=hashlib.sha256();result.update(b'[')
        if cost>self.max_bytes:
            self._oversized+=1;return None
        encoder=json.JSONEncoder(ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False)
        for batch in batches:
            if type(batch) not in (list,tuple) or len(batch)>64:raise ValueError('Use bounded record blocks.')
            if not batch:continue
            from .read_result_encoding import encode_result_batch
            one_pass=_block_facts is not None and _block_facts._encoded_records
            raw=(_block_facts.encode_and_observe(batch,encoder) if one_pass
                 else encode_result_batch(batch,encoder).encode('utf-8'));raw_length=len(raw)
            if raw_length>_MAX_RAW_BLOCK:
                self._oversized+=1;return None
            if _block_facts is not None and not one_pass:_block_facts.observe(raw,batch)
            if count:result.update(b',')
            result.update(raw[1:-1]);count+=len(batch);lengths.append(raw_length);offsets.append(count)
            if codec=='json':
                # Bounded evidence-ID sample, not body text. Most frequent
                # substrings end the dictionary, as required by zlib.
                for record in batch:
                    for ref in record.get('evidence',[]):
                        sid=ref.get('source_id')
                        if isinstance(sid,str) and 0<len(sid)<=200 and (sid in sources or len(sources)<4096):sources[sid]+=1
                encoded.append(raw);cost+=self._cost(raw,raw_length)
                if cost>self.max_bytes:
                    self._compression_attempts+=1;codec=self.compression_codec
                    dictionary=b''.join(encoder.encode(sid).encode('utf-8') for sid in sorted(sources,key=lambda sid:(sources[sid],sid)))[-32768:]
                    template=self._template(dictionary,codec=codec)
                    sources.clear();cost=512+sys.getsizeof(dictionary);compressed=[]
                    for index,(block,size) in enumerate(zip(encoded,lengths)):
                        data=compressed_block(block,dictionary,index,template);cost+=self._cost(data,size)
                        if cost>self.max_bytes:
                            self._oversized+=1;return None
                        compressed.append(data)
                    encoded=compressed
            else:
                data=compressed_block(raw,dictionary,len(encoded),template);cost+=self._cost(data,raw_length)
                if cost>self.max_bytes:
                    self._oversized+=1;return None
                encoded.append(data)
        result.update(b']')
        entry=_Projection(version,validity.evaluated_at,validity.next_transition,tuple(encoded),count,result.hexdigest(),cost,codec,dictionary,tuple(lengths),tuple(offsets))
        if _block_facts is not None:_block_facts._bind(entry)
        if key in self._entries:self._bytes-=self._entries.pop(key).cost
        while self._entries and (len(self._entries)>=self.max_entries or self._bytes+cost>self.max_bytes):
            _,old=self._entries.popitem(last=False);self._bytes-=old.cost
        self._entries[key]=entry;self._bytes+=cost;self._version=version
        return entry
