"""Pure sorted result replacement; never publishes a newer snapshot."""
from dataclasses import dataclass,replace
import hashlib,json,sys
from .retrieval_projection import _Projection,ProjectionUnavailable,L2ResultProjections,_MAX_RAW_BLOCK
from .read_result_codec import COMPRESSED_CODECS
from .read_result_encoding import encode_result_batch


@dataclass(frozen=True,slots=True)
class RevalidatedMerge:
    projection: object
    block_proofs: object


class _BudgetExceeded(Exception):pass


def merge_revalidated(prior,selected,records,*,max_bytes,max_work_bytes=16*1024*1024,block_proofs=None,_with_facts=False):
    """Replace all selected IDs, including absent/newly eligible records.

    Caller owes complete impact and native revalidation. Original version/time
    remain unchanged, so this result cannot certify a new database snapshot.
    Input order and digest are checked; output is globally sorted and hashed.
    """
    if (type(_with_facts) is not bool or type(prior) is not _Projection or type(selected) is not tuple or len(selected)>65536
        or any(type(key) is not str or not key or len(key.encode())>800 for key in selected)
        or len(set(selected))!=len(selected) or type(records) not in (tuple,list)
        or len(records)>len(selected) or type(max_bytes) is not int or not 1<=max_bytes<=64*1024*1024
        or type(max_work_bytes) is not int or not 512<=max_work_bytes<=64*1024*1024):
        raise ValueError('Use bounded complete revalidated replacements.')
    def order(row):
        if (type(row) is not dict or type(row.get('assertion_id')) is not str or not row['assertion_id']
            or type(row.get('score')) is not int or row['score']<0):
            raise ProjectionUnavailable('Canonical result ordering is unavailable.')
        return (-row['score'],row['assertion_id'])
    selected_set=set(selected);replacement_ids=set()
    for row in records:
        key=order(row)[1]
        if key not in selected_set or key in replacement_ids:raise ValueError('Replacement IDs must be unique selected IDs.')
        replacement_ids.add(key)
    replacements=sorted(records,key=order)
    work=512+sys.getsizeof(selected_set)+sum(sys.getsizeof(key) for key in selected_set)+sys.getsizeof(replacement_ids)+sys.getsizeof(replacements)
    if work>max_work_bytes:return None
    bounds=prior._validated_offsets()
    if prior.codec not in ('json',*COMPRESSED_CODECS):raise ProjectionUnavailable('Unknown projection codec.')
    from .read_result_proofs import ResultBlockProofs,identifier_fingerprint
    proofs=block_proofs if type(block_proofs) is ResultBlockProofs and block_proofs.matches(prior) else None
    changed_fingerprints={identifier_fingerprint(key) for key in selected} if proofs is not None else set()
    work+=sys.getsizeof(changed_fingerprints)+sum(sys.getsizeof(value) for value in changed_fingerprints)
    if work>max_work_bytes:return None
    if proofs is not None and not replacements and (not changed_fingerprints or all(
            changed_fingerprints.isdisjoint(memoryview(fact.fingerprints).cast('Q')) for fact in proofs.blocks)):
        # No selected old ID and no replacement means byte-for-byte identity.
        # The independent immutable anchor already binds the complete digest;
        # this is not permission to advance a database version or time window.
        # Recount bytes rather than trusting the caller's advisory cost field.
        cost=512+(sys.getsizeof(prior.dictionary) if prior.codec in COMPRESSED_CODECS else 0)
        cost+=sum(L2ResultProjections._cost(data,size) for data,size in zip(prior.batches,prior.raw_lengths))
        if cost>max_bytes:return None
        unchanged=replace(prior,batches=tuple(data for data in prior.batches),cost=cost)
        if not _with_facts:return unchanged
        facts_cost=512+sum(ResultBlockProofs._cost(fact) for fact in proofs.blocks)
        next_facts=ResultBlockProofs(unchanged,proofs.blocks,facts_cost) if facts_cost<=4*1024*1024 else None
        return RevalidatedMerge(unchanged,next_facts)
    output_facts=[] if _with_facts and proofs is not None else None;facts_cost=512
    encoder=json.JSONEncoder(ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False)
    blocks=[];lengths=[];offsets=[0];batch=[];count=0
    cost=512+(sys.getsizeof(prior.dictionary) if prior.codec in COMPRESSED_CODECS else 0)
    digest=hashlib.sha256();digest.update(b'[')
    original_digest=hashlib.sha256();original_digest.update(b'[')
    seen=set();work+=sys.getsizeof(seen);last=None;original_count=0
    template=None
    def append_block(raw,data,size,*,fact=None,rows=None):
        nonlocal count,cost,output_facts,facts_cost
        cost+=L2ResultProjections._cost(data,len(raw))
        if cost>max_bytes:raise _BudgetExceeded()
        if count:digest.update(b',')
        digest.update(raw[1:-1]);count+=size
        blocks.append(data);lengths.append(len(raw));offsets.append(count)
        if output_facts is not None:
            if fact is None:fact=ResultBlockProofs._from_records(data,raw,rows)
            if output_facts and output_facts[-1].last>=fact.first:raise ProjectionUnavailable('Invalid merged global facts order.')
            facts_cost+=ResultBlockProofs._cost(fact)
            if facts_cost>4*1024*1024:output_facts=None
            else:output_facts.append(fact)
    def flush():
        nonlocal template
        if not batch:return
        raw=encode_result_batch(batch,encoder).encode()
        if len(raw)>_MAX_RAW_BLOCK or work+len(raw)>max_work_bytes:raise _BudgetExceeded()
        if prior.codec in COMPRESSED_CODECS:
            if template is None:template=L2ResultProjections._template(prior.dictionary,codec=prior.codec)
            data=L2ResultProjections._compress(raw,prior.dictionary,template=template,codec=prior.codec)
        else:data=raw
        append_block(raw,data,len(batch),rows=batch);batch.clear()
    def emit(row):
        batch.append(row)
        if len(batch)==64:flush()
    try:
        if cost>max_bytes:raise _BudgetExceeded()
        incoming=iter(replacements);next_row=next(incoming,None)
        for index in range(len(prior.batches)):
            raw=prior.raw_block(index)
            if proofs is None:
                if original_count:original_digest.update(b',')
                original_digest.update(raw[1:-1])
            fact=proofs.blocks[index] if proofs is not None else None
            # A matching independent anchor binds the exact immutable bytes,
            # lengths, codec and complete digest verified at capture. Rehashing
            # the identical original is redundant; new output is always hashed.
            if fact is not None and changed_fingerprints.isdisjoint(memoryview(fact.fingerprints).cast('Q')):
                if last is not None and fact.first<=last:raise ProjectionUnavailable('Invalid global result order.')
                first=fact.first;last=fact.last;original_count+=fact.count;changed=False;rows=None
                if work+len(raw)>max_work_bytes:raise _BudgetExceeded()
            else:
                try:rows=json.loads(raw)
                except (ValueError,UnicodeError):raise ProjectionUnavailable('Invalid result block.') from None
                if type(rows) is not list or len(rows)!=bounds[index+1]-bounds[index]:raise ProjectionUnavailable('Invalid result count.')
                changed=False;first=None
                for row in rows:
                    key=order(row);identifier=key[1]
                    if (last is not None and key<=last) or identifier in seen:raise ProjectionUnavailable('Invalid global result order.')
                    previous_size=sys.getsizeof(seen);seen.add(identifier)
                    work+=sys.getsizeof(identifier)+sys.getsizeof(seen)-previous_size
                    if work+len(raw)>max_work_bytes:raise _BudgetExceeded()
                    if first is None:first=key
                    last=key;original_count+=1
                    if identifier in selected_set:changed=True
            # Insertions preceding this block are emitted separately so that
            # unchanged blocks retain their original bytes and boundaries.
            while next_row is not None and order(next_row)<first:
                emit(next_row);next_row=next(incoming,None)
            if not changed and (next_row is None or order(next_row)>last):
                flush();append_block(raw,prior.batches[index],fact.count if rows is None else len(rows),fact=fact,rows=rows)
                continue
            if rows is None:
                try:rows=json.loads(raw)
                except (ValueError,UnicodeError):raise ProjectionUnavailable('Invalid result block.') from None
            for row in rows:
                while next_row is not None and order(next_row)<order(row):
                    emit(next_row);next_row=next(incoming,None)
                if row['assertion_id'] not in selected_set:emit(row)
            flush()
        original_digest.update(b']')
        if original_count!=prior.record_count or proofs is None and original_digest.hexdigest()!=prior.result_hash:raise ProjectionUnavailable('Result digest mismatch.')
        while next_row is not None:
            emit(next_row);next_row=next(incoming,None)
        flush()
    except _BudgetExceeded:return None
    digest.update(b']')
    merged=replace(prior,batches=tuple(blocks),raw_lengths=tuple(lengths),record_offsets=tuple(offsets),
                   record_count=count,result_hash=digest.hexdigest(),cost=cost)

    if not _with_facts:return merged
    # Old facts establish old-ID uniqueness. Every selected old ID was removed
    # (fingerprints have no false negatives); replacements were unique selected
    # IDs. The validated merge preserves global order and computes the entire
    # output digest, so no second decode/uniqueness scan is required here.
    next_facts=ResultBlockProofs(merged,tuple(output_facts),facts_cost) if output_facts is not None else None
    return RevalidatedMerge(merged,next_facts)
