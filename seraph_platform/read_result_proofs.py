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
    encoded_records: object = field(default=None,repr=False)


@dataclass(frozen=True,slots=True)
class ResultBlockProofs:
    projection: object = field(repr=False)
    blocks: tuple = field(repr=False)
    accounted_bytes: int
    anchor: tuple = field(default=(),repr=False)
    record_anchors: tuple = field(default=(),repr=False)

    def __post_init__(self):
        # Snapshot references independently of the projection object. Even a
        # host bypassing frozen dataclass assignment cannot move this anchor by
        # editing projection.__dict__; bytes/tuple contents remain immutable.
        if not self.anchor:
            projection=self.projection
            object.__setattr__(self,'anchor',(projection.batches,projection.raw_lengths,projection.record_offsets,
                                             projection.codec,projection.dictionary,projection.result_hash,projection.record_count))
        if type(self.record_anchors) is tuple and not self.record_anchors and any(fact.encoded_records is not None for fact in self.blocks):
            object.__setattr__(self,'record_anchors',tuple(fact.encoded_records for fact in self.blocks))

    def matches(self,projection):
        if (type(projection) is not _Projection or len(self.anchor)!=7
            or type(self.record_anchors) is not tuple or len(self.record_anchors) not in (0,len(self.blocks))):return False
        batches,lengths,offsets,codec,dictionary,result_hash,count=self.anchor
        return (type(batches) is tuple and type(lengths) is tuple and type(offsets) is tuple and type(dictionary) is bytes
                and len(self.blocks)==len(projection.batches) and projection.batches is batches
                and projection.raw_lengths is lengths and projection.record_offsets is offsets
                and projection.codec==codec and projection.dictionary==dictionary
                and projection.result_hash==result_hash and projection.record_count==count
                and all(type(data) is bytes and fact.data is data and fact.raw_size==size and fact.count==end-start
                        and (fact.encoded_records is None or type(fact.encoded_records) is bytes)
                        and fact.encoded_records is (self.record_anchors[index] if self.record_anchors else None)
                        for index,(fact,data,size,start,end) in enumerate(zip(self.blocks,batches,lengths,offsets,offsets[1:]))))

    def record_views(self,projection,index,raw):
        """Metadata inspection only, not permission to skip native read gates."""
        if not self.matches(projection):raise ProjectionUnavailable('Encoded record anchor differs.')
        if type(index) is not int or not 0<=index<len(self.blocks):raise ValueError('Use a valid block index.')
        return self._record_views(self.blocks[index],raw)

    @staticmethod
    def _record_views(fact,raw):
        # Internal consumer already matched the complete independent anchor
        # once. Do not repeat its whole-block-array scan for every dirty block.
        if fact.encoded_records is None:return None
        from .read_encoded_records import PackedRecordSlices
        try:
            # Only the compact bytes are retained. The digest/count/size are
            # borrowed from the existing immutable native block fact.
            records=PackedRecordSlices(fact.encoded_records,fact.raw_size,fact.raw_digest,fact.count)
            return tuple(records.scan(raw))
        except (ValueError,TypeError):raise ProjectionUnavailable('Encoded record bytes differ.') from None

    @staticmethod
    def _record_atoms(fact,raw):
        """Native anchored identities/fingerprints, transient to one raw block."""
        from .read_encoded_records import PackedRecordSlices
        if type(fact.fingerprints) is not bytes or len(fact.fingerprints)!=8*fact.count:
            raise ProjectionUnavailable('Encoded record fingerprints differ.')
        try:
            records=PackedRecordSlices(fact.encoded_records,fact.raw_size,fact.raw_digest,fact.count)
            return tuple((key,view,identity,fact.fingerprints[index*8:index*8+8])
                         for index,(key,view,identity) in enumerate(records._scan(raw)))
        except (ValueError,TypeError):raise ProjectionUnavailable('Encoded record bytes differ.') from None

    @staticmethod
    def _from_verified_atoms(data,raw,atoms):
        """Internal merger only: exact joined parts from anchored/native bytes.

        Identity and fingerprint pairs come from _record_atoms or the native
        replacement encoder; callers cannot supply an unverified byte witness.
        All output bytes are still hashed, and ordering/boundaries rechecked.
        """
        from .read_encoded_records import _RECORD,_MAX_RAW
        if not 1<=len(atoms)<=64:raise ProjectionUnavailable('Invalid merged atom count.')
        position=1;metadata=bytearray();fingerprints=[];first=None;last=None
        for key,value,identity,fingerprint in atoms:
            if (type(key) is not tuple or len(key)!=2 or type(key[0]) is not int or not -65535<=key[0]<=0
                or type(key[1]) is not str or type(identity) is not bytes or len(identity)!=16
                or type(fingerprint) is not bytes or len(fingerprint)!=8
                or last is not None and key<=last):raise ProjectionUnavailable('Invalid merged atom identity/order.')
            end=position+len(value)
            if end>=_MAX_RAW:raise ProjectionUnavailable('Invalid merged atom boundary.')
            metadata.extend(_RECORD.pack(end.to_bytes(3,'big'),-key[0],identity));position=end+1
            fingerprints.append(fingerprint)
            if first is None:first=key
            last=key
        if position!=len(raw) or raw[:1]!=b'[' or raw[-1:]!=b']':raise ProjectionUnavailable('Invalid merged atom bytes.')
        return _BlockFacts(data,len(raw),hashlib.sha256(raw).digest(),first,last,b''.join(fingerprints),len(atoms),bytes(metadata))


    @classmethod
    def capture(cls,projection,*,previous=None,max_bytes=4*1024*1024,max_work_bytes=16*1024*1024):
        if (type(projection) is not _Projection or type(max_bytes) is not int or not 512<=max_bytes<=16*1024*1024
            or type(max_work_bytes) is not int or not 512<=max_work_bytes<=64*1024*1024
            or previous is not None and type(previous) is not cls):raise ValueError('Use bounded native result block facts.')
        if (type(projection.batches) is not tuple or type(projection.raw_lengths) is not tuple
            or type(projection.dictionary) is not bytes or any(type(data) is not bytes for data in projection.batches)):return None
        bounds=projection._validated_offsets();blocks=[];cost=512;seen=set();work=512+sys.getsizeof(seen);seen_size=sys.getsizeof(seen)
        reusable={id(fact.data):fact for fact in previous.blocks} if (previous is not None
            and previous.matches(previous.projection)
            and previous.anchor[3]==projection.codec and previous.anchor[4]==projection.dictionary) else {}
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
            cost+=cls._cost(fact)
            if cost>max_bytes:return None
            blocks.append(fact);count+=fact.count
        digest.update(b']')
        if count!=projection.record_count or digest.hexdigest()!=projection.result_hash:raise ProjectionUnavailable('Result facts digest mismatch.')
        return cls(projection,tuple(blocks),cost)

    @staticmethod
    def _cost(fact):
        # Reserve both tuple references even when optional record facts are
        # absent; aggregate admission never relies on advisory metadata size.
        cost=sys.getsizeof(fact)+sys.getsizeof(fact.raw_digest)+sys.getsizeof(fact.fingerprints)+16
        if fact.encoded_records is not None:cost+=sys.getsizeof(fact.encoded_records)
        for key in (fact.first,fact.last):cost+=sys.getsizeof(key)+sum(sys.getsizeof(value) for value in key)
        return cost

    @staticmethod
    def _from_records(data,raw,rows,*,encoded_records=False):
        # Only the merger calls this after native revalidation/old-block checks.
        first=None;last=None;values=array('Q')
        for row in rows:
            if (type(row) is not dict or type(row.get('assertion_id')) is not str or not row['assertion_id']
                or type(row.get('score')) is not int or row['score']<0):raise ProjectionUnavailable('Invalid merged facts order.')
            key=(-row['score'],row['assertion_id'])
            if last is not None and key<=last:raise ProjectionUnavailable('Invalid merged facts order.')
            if first is None:first=key
            last=key;values.append(identifier_fingerprint(key[1]))
        packed=None
        if encoded_records:
            from .read_encoded_records import PackedRecordSlices
            try:table=PackedRecordSlices.capture(raw,rows)
            except (ValueError,TypeError,UnicodeError):table=None
            if table is not None:packed=table.metadata
        return _BlockFacts(data,len(raw),hashlib.sha256(raw).digest(),first,last,values.tobytes(),len(rows),packed)


class EncodedBlockFacts:
    """Single-use facts from native records and their actual canonical encoding.

    The encoder computes the whole digest; this builder checks ordering and ID
    uniqueness without decoding the same body again. Not an eligibility proof.
    """
    def __init__(self,*,max_bytes=4*1024*1024,max_work_bytes=16*1024*1024,encoded_records=False):
        if (type(max_bytes) is not int or not 512<=max_bytes<=16*1024*1024
            or type(max_work_bytes) is not int or not 512<=max_work_bytes<=64*1024*1024
            or type(encoded_records) is not bool):raise ValueError('Use bounded encoded block facts.')
        self.max_bytes=max_bytes;self.max_work_bytes=max_work_bytes;self._facts=[];self._seen=set();self._cost=512
        self._encoded_records=encoded_records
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
        # Canonical comparison may temporarily encode a Unicode record. Reserve
        # copies and bounded per-record bookkeeping inside the original work
        # allowance; decline optional metadata rather than widening that limit.
        try:
            record_work=(self._work+32*len(raw)+len(records)*1024+4096) if self._encoded_records else None
            use_records=self._encoded_records and record_work<=self.max_work_bytes
            fact=(ResultBlockProofs._from_records(b'',raw,records,encoded_records=True) if use_records
                  else ResultBlockProofs._from_records(b'',raw,records))
        except (ProjectionUnavailable,ValueError,TypeError):self._disable();return
        self._admit(fact,raw)

    def encode_and_observe(self,records,encoder):
        """Native one-pass encoding; no caller-supplied boundary witness.

        Only bytes produced here may use the internal verified-parts packer.
        Ordinary observe remains independently validating for arbitrary bytes.
        """
        if self._closed or not self._started or self._projection is not None:raise ValueError('Encoded block facts are single-use.')
        if (type(records) not in (list,tuple) or not 1<=len(records)<=64
            or encoder.ensure_ascii or not encoder.sort_keys or encoder.allow_nan
            or encoder.item_separator!=',' or encoder.key_separator!=':'):
            raise ValueError('Use bounded records and the canonical native encoder.')
        from .read_result_encoding import encode_result_batch
        from .retrieval_projection import _MAX_RAW_BLOCK
        def ordinary():
            raw=encode_result_batch(records,encoder).encode('utf-8')
            if len(raw)<=_MAX_RAW_BLOCK:self.observe(raw,records)
            return raw
        if not self._encoded_records or self._facts is None:return ordinary()
        parts=[];size=2
        for row in records:
            value=encode_result_batch([row],encoder).encode('utf-8')[1:-1]
            size+=len(value)+1
            if size>_MAX_RAW_BLOCK or self._work+32*size+len(records)*1024+4096>self.max_work_bytes:
                # Discard partial encoding before using the bounded ordinary
                # path. Optional capture never widens the native work budget.
                parts.clear();value=None
                return ordinary()
            parts.append(value)
        raw=b'['+b','.join(parts)+b']'
        try:
            fact=ResultBlockProofs._from_records(b'',raw,records)
            from .read_encoded_records import _pack_verified_parts
            from dataclasses import replace
            table=_pack_verified_parts(tuple(zip(((-row['score'],row['assertion_id']) for row in records),parts)))
            if table is not None:fact=replace(fact,encoded_records=table)
        except (ProjectionUnavailable,ValueError,TypeError):self._disable();return raw
        self._admit(fact,raw)
        return raw

    def _admit(self,fact,raw):
        # Both entry points arrive here only after complete canonical encoding
        # or independent byte comparison, and retain the same budget checks.
        if self._facts and self._facts[-1].last>=fact.first:self._disable();return
        for value in memoryview(fact.fingerprints).cast('Q'):
            if value in self._seen:self._disable();return
            self._seen.add(value);size=sys.getsizeof(self._seen)
            self._work+=sys.getsizeof(value)+size-self._seen_size;self._seen_size=size
            if self._work+len(raw)>self.max_work_bytes:self._disable();return
        cost=ResultBlockProofs._cost(fact)
        if self._cost+cost>self.max_bytes and fact.encoded_records is not None:
            # Optional record slices cannot evict otherwise valid block facts.
            from dataclasses import replace
            fact=replace(fact,encoded_records=None);cost=ResultBlockProofs._cost(fact)
        self._cost+=cost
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
