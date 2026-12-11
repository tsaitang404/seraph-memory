"""Bounded encoded-record byte facts, never eligibility or snapshot authority.

Only explicitly requested block-fact capture uses this experimental metadata.
Capture compares exact canonical record bytes; consumers still owe current
native authorization, eligibility, full-result hashing and aggregate budgets.
"""
from dataclasses import dataclass, field
import hashlib
import json
import struct
import uuid
from seraph_platform.read_result_encoding import encode_result_batch, PreparedResultBody

# The unchanged 8 MiB raw-block bound fits a three-byte end position.
# Together with uint16 score and UUID bytes this costs 21 bytes per record.
_RECORD = struct.Struct('>3sH16s')
_MAX_RAW = 8 * 1024 * 1024


def _pack_verified_parts(parts):
    """Internal merger encoding receipt, not validation of arbitrary JSON.

    Caller joins these exact canonical byte parts and has already established
    their keys from anchored input slices or the native replacement encoder.
    """
    packed=bytearray();position=1;previous=None
    if not 1<=len(parts)<=64:return None
    for key,value in parts:
        score=-key[0];identifier=key[1]
        if type(score) is not int or not 0<=score<=65535:return None
        try:identity=uuid.UUID(identifier)
        except (ValueError,AttributeError):return None
        if str(identity)!=identifier or previous is not None and key<=previous:return None
        end=position+len(value)
        if end>=_MAX_RAW:return None
        packed.extend(_RECORD.pack(end.to_bytes(3,'big'),score,identity.bytes))
        position=end+1;previous=key
    return bytes(packed)


@dataclass(frozen=True, slots=True)
class PackedRecordSlices:
    metadata: bytes = field(repr=False)
    raw_size: int
    raw_digest: bytes = field(repr=False)
    count: int
    anchor: tuple = field(default=(), repr=False)

    def __post_init__(self):
        if type(self.anchor) is tuple and not self.anchor:
            object.__setattr__(self, 'anchor', (self.metadata, self.raw_size, self.raw_digest, self.count))

    @classmethod
    def capture(cls, raw, records, *, max_metadata_bytes=4096):
        if (type(raw) is not bytes or not 2 <= len(raw) <= _MAX_RAW
                or type(records) not in (list, tuple) or not 1 <= len(records) <= 64
                or type(max_metadata_bytes) is not int or not 0 <= max_metadata_bytes <= 65536):
            raise ValueError('Use one bounded native encoded block and its records.')
        if len(records) * _RECORD.size > max_metadata_bytes:
            return None
        if raw[:1] != b'[' or raw[-1:] != b']':
            return None
        encoder = json.JSONEncoder(ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)
        packed = bytearray()
        position = 1
        previous = None
        seen = set()
        for ordinal, record in enumerate(records):
            if type(record) is not dict:
                return None
            identifier = record.get('assertion_id')
            score = record.get('score')
            if type(identifier) is not str or type(score) is not int or not 0 <= score <= 65535:
                return None
            try:
                identity = uuid.UUID(identifier)
            except (ValueError, AttributeError):
                return None
            if str(identity) != identifier or identifier in seen:
                return None
            if (type(record.get('body')) is PreparedResultBody
                    and any(type(value) not in (str,int,float,bool,type(None))
                            for key,value in record.items() if key<'body')):
                # Avoid materializing an arbitrary prepared body in the
                # encoder's conservative compound-prefix fallback.
                return None
            order = (-score, identifier)
            if previous is not None and order <= previous:
                return None
            previous = order
            seen.add(identifier)
            encoded = encode_result_batch([record], encoder).encode('utf-8')[1:-1]
            end = position + len(encoded)
            if end >= len(raw) or raw[position:end] != encoded:
                return None
            if raw[end:end + 1] != (b']' if ordinal == len(records) - 1 else b','):
                return None
            packed.extend(_RECORD.pack(end.to_bytes(3, 'big'), score, identity.bytes))
            position = end + 1
        if position != len(raw):
            return None
        return cls(bytes(packed), len(raw), hashlib.sha256(raw).digest(), len(records))

    def scan(self, raw):
        for key,start,end,_identity in self._verified(raw):
            yield key,memoryview(raw)[start:end]

    def _scan(self, raw):
        for key,start,end,identity in self._verified(raw):
            yield key,memoryview(raw)[start:end],identity

    def _verified(self, raw):
        if (type(self.anchor) is not tuple or len(self.anchor) != 4 or type(self.metadata) is not bytes
                or self.metadata is not self.anchor[0]
                or type(self.raw_digest) is not bytes or len(self.raw_digest) != 32
                or (self.raw_size, self.raw_digest, self.count) != self.anchor[1:]
                or type(self.count) is not int or not 1 <= self.count <= 64
                or len(self.metadata) != self.count * _RECORD.size
                or type(raw) is not bytes or len(raw) != self.raw_size
                or not 2 <= len(raw) <= _MAX_RAW
                or hashlib.sha256(raw).digest() != self.raw_digest):
            raise ValueError('Encoded record anchor differs.')
        position = 1
        previous = None
        verified = []
        for ordinal, (encoded_end, score, identity) in enumerate(_RECORD.iter_unpack(self.metadata)):
            end = int.from_bytes(encoded_end, 'big')
            if not position < end < len(raw) or raw[position:position + 1] != b'{' or raw[end - 1:end] != b'}':
                raise ValueError('Encoded record boundary differs.')
            if raw[end:end + 1] != (b']' if ordinal == self.count - 1 else b','):
                raise ValueError('Encoded record delimiter differs.')
            h = identity.hex()
            identifier = f'{h[:8]}-{h[8:12]}-{h[12:16]}-{h[16:20]}-{h[20:]}'
            key = (-score, identifier)
            if previous is not None and key <= previous:
                raise ValueError('Encoded record order differs.')
            previous = key
            verified.append((key, position, end, identity))
            position = end + 1
        if position != len(raw):
            raise ValueError('Encoded record count differs.')
        # Validate the entire bounded table before exposing even its first
        # record. Invalid later offsets cannot produce a usable partial scan.
        return verified
