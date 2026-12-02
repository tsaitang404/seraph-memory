"""Bounded in-process block facts; no database or eligibility certification."""
from array import array
from dataclasses import dataclass,field
import hashlib,json,sys
from .retrieval_projection import _Projection,ProjectionUnavailable


def identifier_fingerprint(value):
    return int.from_bytes(hashlib.blake2b(value.encode(),digest_size=8).digest(),sys.byteorder)


@dataclass(frozen=True,slots=True)
class _BlockFacts:
    data: bytes = field(repr=False)
    raw_size: int
    raw_digest: bytes = field(repr=False)
    first: tuple
    last: tuple
    fingerprints: bytes = field(repr=False)
    count: int


@dataclass(frozen=True,slots=True)
class ResultBlockProofs:
    projection: object = field(repr=False)
    blocks: tuple = field(repr=False)
    accounted_bytes: int
    anchor: tuple = field(default=(),repr=False)

    def __post_init__(self):
        # Snapshot references independently of the projection object. Even a
        # host bypassing frozen dataclass assignment cannot move this anchor by
        # editing projection.__dict__; bytes/tuple contents remain immutable.
        if not self.anchor:
            projection=self.projection
            object.__setattr__(self,'anchor',(projection.batches,projection.raw_lengths,projection.record_offsets,
                                             projection.codec,projection.dictionary,projection.result_hash,projection.record_count))

    def matches(self,projection):
        if type(projection) is not _Projection or len(self.anchor)!=7:return False
        batches,lengths,offsets,codec,dictionary,result_hash,count=self.anchor
        return (type(batches) is tuple and type(lengths) is tuple and type(offsets) is tuple and type(dictionary) is bytes
                and len(self.blocks)==len(projection.batches) and projection.batches is batches
                and projection.raw_lengths is lengths and projection.record_offsets is offsets
                and projection.codec==codec and projection.dictionary==dictionary
                and projection.result_hash==result_hash and projection.record_count==count
                and all(type(data) is bytes and fact.data is data and fact.raw_size==size and fact.count==end-start
                        for fact,data,size,start,end in zip(self.blocks,batches,lengths,offsets,offsets[1:])))


    @classmethod
    def capture(cls,projection,*,previous=None,max_bytes=4*1024*1024,max_work_bytes=16*1024*1024):
        if (type(projection) is not _Projection or type(max_bytes) is not int or not 512<=max_bytes<=16*1024*1024
            or type(max_work_bytes) is not int or not 512<=max_work_bytes<=64*1024*1024
            or previous is not None and type(previous) is not cls):raise ValueError('Use bounded native result block facts.')
        if (type(projection.batches) is not tuple or type(projection.raw_lengths) is not tuple
            or type(projection.dictionary) is not bytes or any(type(data) is not bytes for data in projection.batches)):return None
        bounds=projection._validated_offsets();blocks=[];cost=512;seen=set();work=512+sys.getsizeof(seen);seen_size=sys.getsizeof(seen)
        reusable={id(fact.data):fact for fact in previous.blocks} if previous is not None and previous.anchor[3]==projection.codec and previous.anchor[4]==projection.dictionary else {}
        digest=hashlib.sha256();digest.update(b'[');count=0;last=None
        for index,data in enumerate(projection.batches):
            raw=projection.raw_block(index);raw_digest=hashlib.sha256(raw).digest();fact=reusable.get(id(data))
            if count:digest.update(b',')
            digest.update(raw[1:-1])
            if fact is not None and fact.data is data and fact.raw_size==len(raw) and fact.raw_digest==raw_digest and fact.count==bounds[index+1]-bounds[index]:
                values=memoryview(fact.fingerprints).cast('Q')
            else:
                try:rows=json.loads(raw)
                except (ValueError,UnicodeError):raise ProjectionUnavailable('Invalid result facts block.') from None
                if type(rows) is not list or len(rows)!=bounds[index+1]-bounds[index]:raise ProjectionUnavailable('Invalid result facts count.')
                values=array('Q');first=None;local_last=None
                for row in rows:
                    if (type(row) is not dict or type(row.get('assertion_id')) is not str or not row['assertion_id']
                        or type(row.get('score')) is not int or row['score']<0):raise ProjectionUnavailable('Invalid result facts order.')
                    key=(-row['score'],row['assertion_id'])
                    if local_last is not None and key<=local_last:raise ProjectionUnavailable('Invalid result facts order.')
                    if first is None:first=key
                    local_last=key;values.append(identifier_fingerprint(key[1]))
                fact=_BlockFacts(data,len(raw),raw_digest,first,local_last,values.tobytes(),len(rows))
            if last is not None and fact.first<=last:raise ProjectionUnavailable('Invalid global result facts order.')
            last=fact.last
            for value in values:
                # A 64-bit collision conservatively disables this optional index.
                # A duplicated actual ID necessarily collides, so none can hide.
                if value in seen:return None
                seen.add(value);new_size=sys.getsizeof(seen);work+=sys.getsizeof(value)+new_size-seen_size;seen_size=new_size
                if work+len(raw)>max_work_bytes:return None
            cost+=sys.getsizeof(fact)+sys.getsizeof(fact.raw_digest)+sys.getsizeof(fact.fingerprints)+8
            for key in (fact.first,fact.last):cost+=sys.getsizeof(key)+sum(sys.getsizeof(value) for value in key)
            if cost>max_bytes:return None
            blocks.append(fact);count+=fact.count
        digest.update(b']')
        if count!=projection.record_count or digest.hexdigest()!=projection.result_hash:raise ProjectionUnavailable('Result facts digest mismatch.')
        return cls(projection,tuple(blocks),cost)

    @staticmethod
    def _cost(fact):
        cost=sys.getsizeof(fact)+sys.getsizeof(fact.raw_digest)+sys.getsizeof(fact.fingerprints)+8
        for key in (fact.first,fact.last):cost+=sys.getsizeof(key)+sum(sys.getsizeof(value) for value in key)
        return cost

    @staticmethod
    def _from_records(data,raw,rows):
        # Only the merger calls this after native revalidation/old-block checks.
        first=None;last=None;values=array('Q')
        for row in rows:
            if (type(row) is not dict or type(row.get('assertion_id')) is not str or not row['assertion_id']
                or type(row.get('score')) is not int or row['score']<0):raise ProjectionUnavailable('Invalid merged facts order.')
            key=(-row['score'],row['assertion_id'])
            if last is not None and key<=last:raise ProjectionUnavailable('Invalid merged facts order.')
            if first is None:first=key
            last=key;values.append(identifier_fingerprint(key[1]))
        return _BlockFacts(data,len(raw),hashlib.sha256(raw).digest(),first,last,values.tobytes(),len(rows))


class EncodedBlockFacts:
    """Single-use facts from native records and their actual canonical encoding.

    The encoder computes the whole digest; this builder checks ordering and ID
    uniqueness without decoding the same body again. Not an eligibility proof.
    """
    def __init__(self,*,max_bytes=4*1024*1024,max_work_bytes=16*1024*1024):
        if (type(max_bytes) is not int or not 512<=max_bytes<=16*1024*1024
            or type(max_work_bytes) is not int or not 512<=max_work_bytes<=64*1024*1024):raise ValueError('Use bounded encoded block facts.')
        self.max_bytes=max_bytes;self.max_work_bytes=max_work_bytes;self._facts=[];self._seen=set();self._cost=512
        self._work=512+sys.getsizeof(self._seen);self._seen_size=sys.getsizeof(self._seen);self._closed=False;self._started=False;self._projection=None

    def _disable(self):self._facts=None;self._seen=None

    def _begin(self):
        if self._started or self._closed:raise ValueError('Encoded block facts are single-use.')
        self._started=True

    def _bind(self,projection):
        if not self._started or self._closed or self._projection is not None:raise ValueError('Bind facts to one encoder result.')
        self._projection=projection

    def observe(self,raw,records):
        if self._closed or not self._started or self._projection is not None:raise ValueError('Encoded block facts are single-use.')
        if self._facts is None:return
        try:fact=ResultBlockProofs._from_records(b'',raw,records)
        except (ProjectionUnavailable,ValueError,TypeError):self._disable();return
        if self._facts and self._facts[-1].last>=fact.first:self._disable();return
        for value in memoryview(fact.fingerprints).cast('Q'):
            if value in self._seen:self._disable();return
            self._seen.add(value);size=sys.getsizeof(self._seen)
            self._work+=sys.getsizeof(value)+size-self._seen_size;self._seen_size=size
            if self._work+len(raw)>self.max_work_bytes:self._disable();return
        self._cost+=ResultBlockProofs._cost(fact)
        if self._cost>self.max_bytes:self._disable();return
        self._facts.append(fact)

    def finish(self,projection):
        if self._closed:raise ValueError('Encoded block facts are single-use.')
        self._closed=True;self._seen=None
        if self._facts is None or type(projection) is not _Projection or projection is not self._projection:return None
        bounds=projection._validated_offsets()
        if len(self._facts)!=len(projection.batches):return None
        from dataclasses import replace
        facts=[]
        for index,(fact,data) in enumerate(zip(self._facts,projection.batches)):
            if type(data) is not bytes or fact.raw_size!=projection.raw_lengths[index] or fact.count!=bounds[index+1]-bounds[index]:return None
            facts.append(replace(fact,data=data))
        return ResultBlockProofs(projection,tuple(facts),self._cost)
