"""Pure sorted result replacement; never publishes a newer snapshot."""
from dataclasses import replace
import hashlib,json,sys,zlib
from .retrieval_projection import _Projection,ProjectionUnavailable,L2ResultProjections,_MAX_RAW_BLOCK,_COMPRESSION_LEVEL
from .read_result_encoding import encode_result_batch


class _BudgetExceeded(Exception):pass


def merge_revalidated(prior,selected,records,*,max_bytes,max_work_bytes=16*1024*1024):
    """Replace all selected IDs, including absent/newly eligible records.

    Caller owes complete impact and native revalidation. Original version/time
    remain unchanged, so this result cannot certify a new database snapshot.
    Input order and digest are checked; output is globally sorted and hashed.
    """
    if (type(prior) is not _Projection or type(selected) is not tuple or len(selected)>65536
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
    if prior.codec not in ('json','zlib'):raise ProjectionUnavailable('Unknown projection codec.')
    encoder=json.JSONEncoder(ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False)
    def original():
        nonlocal work
        seen=set();work+=sys.getsizeof(seen);last=None;count=0;digest=hashlib.sha256();digest.update(b'[')
        for index in range(len(prior.batches)):
            raw=prior.raw_block(index)
            if count:digest.update(b',')
            digest.update(raw[1:-1])
            try:rows=json.loads(raw)
            except (ValueError,UnicodeError):raise ProjectionUnavailable('Invalid result block.') from None
            if type(rows) is not list or len(rows)!=bounds[index+1]-bounds[index]:raise ProjectionUnavailable('Invalid result count.')
            for row in rows:
                key=order(row);identifier=key[1]
                if (last is not None and key<=last) or identifier in seen:raise ProjectionUnavailable('Invalid global result order.')
                previous_size=sys.getsizeof(seen);seen.add(identifier)
                work+=sys.getsizeof(identifier)+sys.getsizeof(seen)-previous_size
                if work+len(raw)>max_work_bytes:raise _BudgetExceeded()
                last=key;count+=1
                if identifier not in selected_set:yield row
        digest.update(b']')
        if count!=prior.record_count or digest.hexdigest()!=prior.result_hash:raise ProjectionUnavailable('Result digest mismatch.')
    blocks=[];lengths=[];offsets=[0];batch=[];count=0
    cost=512+(sys.getsizeof(prior.dictionary) if prior.codec=='zlib' else 0)
    digest=hashlib.sha256();digest.update(b'[')
    template=zlib.compressobj(_COMPRESSION_LEVEL,zdict=prior.dictionary) if prior.codec=='zlib' else None
    def flush():
        nonlocal count,cost
        raw=encode_result_batch(batch,encoder).encode()
        if len(raw)>_MAX_RAW_BLOCK or work+len(raw)>max_work_bytes:raise _BudgetExceeded()
        data=L2ResultProjections._compress(raw,prior.dictionary,template=template) if template is not None else raw
        cost+=L2ResultProjections._cost(data,len(raw))
        if cost>max_bytes:raise _BudgetExceeded()
        if count:digest.update(b',')
        digest.update(raw[1:-1]);count+=len(batch)
        blocks.append(data);lengths.append(len(raw));offsets.append(count);batch.clear()
    try:
        if cost>max_bytes:raise _BudgetExceeded()
        incoming=iter(replacements);next_row=next(incoming,None)
        for row in original():
            while next_row is not None and order(next_row)<order(row):
                batch.append(next_row);next_row=next(incoming,None)
                if len(batch)==64:flush()
            batch.append(row)
            if len(batch)==64:flush()
        while next_row is not None:
            batch.append(next_row);next_row=next(incoming,None)
            if len(batch)==64:flush()
        if batch:flush()
    except _BudgetExceeded:return None
    digest.update(b']')
    return replace(prior,batches=tuple(blocks),raw_lengths=tuple(lengths),record_offsets=tuple(offsets),
                   record_count=count,result_hash=digest.hexdigest(),cost=cost)
