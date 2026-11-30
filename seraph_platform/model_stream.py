"""Bounded Responses SSE decoding; deltas never substitute for a final response."""
import time
from .core import fail


def read_completed_response(response, *, timeout, decode):
    deadline=time.monotonic()+timeout
    pending=b''; data=[]; event_name=''; total=events=0
    final=None; identity=None; event_bytes=0

    def dispatch():
        nonlocal data,event_name,events,final,identity,event_bytes
        event_bytes=0
        if not data:
            event_name='';return
        events+=1
        if events>10000: fail('MODEL_RESPONSE_LIMIT','Too many model stream events.')
        raw='\n'.join(data);data=[];name=event_name;event_name=''
        if raw=='[DONE]':
            if final is None: fail('MODEL_RESPONSE_INVALID','Stream ended without a completed response.')
            return
        item=decode(raw)
        if not isinstance(item,dict) or not isinstance(item.get('type'),str): raise ValueError()
        kind=item['type']
        if name and name!=kind: raise ValueError()
        if final is not None: raise ValueError()
        if kind in ('error','response.failed','response.incomplete'): raise ValueError()
        if kind in ('response.created','response.in_progress','response.completed'):
            value=item.get('response')
            if not isinstance(value,dict) or not isinstance(value.get('id'),str) or not value['id']: raise ValueError()
            if identity is not None and identity!=value['id']: raise ValueError()
            identity=value['id']
            if kind=='response.completed':
                if value.get('status')!='completed': raise ValueError()
                final=value

    while True:
        if time.monotonic()>deadline: fail('MODEL_UNAVAILABLE','Model stream exceeded the request deadline.')
        chunk=response.read1(8192)
        if time.monotonic()>deadline: fail('MODEL_UNAVAILABLE','Model stream exceeded the request deadline.')
        if not chunk: break
        total+=len(chunk)
        if total>4194304: fail('MODEL_RESPONSE_LIMIT','Model response is too large.')
        pending+=chunk
        while b'\n' in pending:
            line,pending=pending.split(b'\n',1)
            event_bytes+=len(line)+1
            if event_bytes>1048576: fail('MODEL_RESPONSE_LIMIT','Model stream event is too large.')
            line=line.removesuffix(b'\r').decode('utf-8')
            if not line: dispatch()
            elif line.startswith('data:'): data.append(line[5:].removeprefix(' '))
            elif line.startswith('event:'): event_name=line[6:].removeprefix(' ')
    # An unclosed event is truncated, even when it contains a terminal object.
    if pending or data or event_name or final is None: raise ValueError()
    return final
