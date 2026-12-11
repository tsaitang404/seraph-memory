"""Immutable, checked suffix boundaries; metadata alone never grants evidence trust."""
import hashlib
from .core import digest,encode,fail,revision,text
from .models import strict_json

SYSTEM='platform.cache-append-spans/1'
SCHEMA='seraph.cache-append-span/1'
FIELDS={'schema','cache_id','source_id','source_revision','parent_source_revision','start','end','fragment_sha256'}


class CacheAppendSpans:
    def __init__(self,store):self.store=store

    def classify(self,session,scope_id,*,source_id,source_revision,start,end):
        from .cache_span_origin import classify
        return classify(self,session,scope_id,source_id=source_id,source_revision=source_revision,start=start,end=end)

    def _record(self,session,scope,*,cache_id,source_id,source_revision,parent_source_revision,fragment,operation_id):
        # Only called inside the cache mutation transaction, after its new revision.
        if not self.store.db.in_transaction or self.store._transaction_token is None:
            fail('INTERPRETATION_CONTEXT','Append boundaries require the cache transaction.')
        for permission in ('read','write'):self.store._authorize(session,scope,permission)
        parent=self.store.get_source(session,scope,source_id,parent_source_revision)['content']
        current=self.store.get_source(session,scope,source_id,source_revision)['content']
        if not fragment or current!=parent+fragment:fail('IMPORT_INTEGRITY','Append boundary differs from exact immutable inputs.')
        document=dict(schema=SCHEMA,cache_id=cache_id,source_id=source_id,source_revision=source_revision,
            parent_source_revision=parent_source_revision,start=len(parent),end=len(current),
            fragment_sha256=hashlib.sha256(fragment.encode()).hexdigest())
        external_id=digest([source_id,source_revision])
        if self.store.db.execute('SELECT 1 FROM sources WHERE scope_id=? AND system=? AND external_id=?',(scope,SYSTEM,external_id)).fetchone():
            fail('IMPORT_INTEGRITY','Append boundaries already exist; replay the cache operation receipt.')
        self.store.record_source(session,scope,system=SYSTEM,external_id=external_id,content=encode(document),
            operation_id='cache-append-span:'+digest(operation_id))
        self.get(session,scope,source_id=source_id,source_revision=source_revision)

    def get(self,session,scope_id,*,source_id,source_revision):
        source_id=text(source_id,'source_id');revision(source_revision)
        with self.store.transaction():
            self.store._authorize(session,scope_id,'read')
            # Source authorization also precedes absence detection and quote access.
            current=self.store.get_source(session,scope_id,source_id,source_revision)['content']
            row=self.store.db.execute('SELECT id,current_revision FROM sources WHERE scope_id=? AND system=? AND external_id=?',
                (scope_id,SYSTEM,digest([source_id,source_revision]))).fetchone()
            if row is None:return None
            if row['current_revision']!=1:fail('IMPORT_INTEGRITY','Append boundary metadata is immutable.')
            content=self.store.get_source(session,scope_id,row['id'],1)['content']
            try:
                if len(content)>4000:raise ValueError()
                value=strict_json(content)
                if (not isinstance(value,dict) or set(value)!=FIELDS or value['schema']!=SCHEMA
                    or value['source_id']!=source_id or value['source_revision']!=source_revision
                    or type(value['source_revision']) is not int
                    or not isinstance(value['cache_id'],str) or not value['cache_id']
                    or any(type(value[key]) is not int for key in ('parent_source_revision','start','end'))
                    or not 1<=value['parent_source_revision']==source_revision-1
                    or not 0<=value['start']<value['end']==len(current)):
                    raise ValueError()
                bound=self.store.db.execute('SELECT 1 FROM cache_revisions WHERE scope_id=? AND cache_id=? AND source_id=? AND source_revision=?',
                    (scope_id,value['cache_id'],source_id,source_revision)).fetchone()
                if not bound:raise ValueError()
                parent=self.store.get_source(session,scope_id,source_id,value['parent_source_revision'])['content']
                quote=current[value['start']:value['end']]
                if current[:value['start']]!=parent or hashlib.sha256(quote.encode()).hexdigest()!=value['fragment_sha256']:
                    raise ValueError()
            except (ValueError,TypeError,KeyError,UnicodeError,RecursionError):
                fail('IMPORT_INTEGRITY','Append boundary metadata does not match its immutable cache inputs.')
            return {**value,'quote':quote,'read_only':True,'independent_evidence':False}
