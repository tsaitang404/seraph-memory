"""Versioned per-cache compression budgets; configuration is never knowledge evidence."""
import math
from .core import fail,text,revision,digest,encode,PlatformError
from .privacy import credential_like
from .models import strict_json

SYSTEM='platform.cache-compression-policy/1'
SCHEMA='seraph.cache-compression-policy/1'
DEFAULTS={'target_ratio':.4,'cooldown_seconds':300,'min_growth_chars':0}


class CompressionPolicy:
    def __init__(self,store):self.store=store

    def _values(self,values):
        if not isinstance(values,dict) or set(values)!=set(DEFAULTS):fail('INPUT_INVALID','Use the complete compression budget policy.')
        ratio=values['target_ratio'];cooldown=values['cooldown_seconds'];growth=values['min_growth_chars']
        if (type(ratio) not in (int,float) or not .1<=ratio<=.9 or not math.isfinite(ratio) or
            type(cooldown) is not int or not 0<=cooldown<=86400 or type(growth) is not int or not 0<=growth<=100000):
            fail('INPUT_INVALID','Use a target ratio 0.1..0.9, cooldown 0..86400 seconds and minimum growth 0..100000 characters.')
        return dict(target_ratio=float(ratio),cooldown_seconds=cooldown,min_growth_chars=growth)

    def _cache(self,session,scope,cache):
        key=text(cache,'cache_id')
        self.store._authorize(session,scope,'read')
        if not self.store.db.execute('SELECT 1 FROM memory_caches WHERE scope_id=? AND id=?',(scope,key)).fetchone():fail('NOT_FOUND','Cache policy is unavailable.')
        return key

    def get(self,session,scope_id,*,cache_id,policy_revision=None):
        if policy_revision is not None:revision(policy_revision)
        with self.store.transaction():
            key=self._cache(session,scope_id,cache_id)
            row=self.store.db.execute('SELECT id,current_revision FROM sources WHERE scope_id=? AND system=? AND external_id=?',(scope_id,SYSTEM,key)).fetchone()
            if row is None:
                if policy_revision is not None:fail('NOT_FOUND','Cache policy revision is unavailable.')
                return dict(schema=SCHEMA,cache_id=key,revision=0,values=dict(DEFAULTS),reason=None,read_only=True)
            selected=row['current_revision'] if policy_revision is None else policy_revision
            source=self.store.get_source(session,scope_id,row['id'],selected)
            try:
                document=strict_json(source['content'])
                if not isinstance(document,dict) or set(document)!={'schema','cache_id','values','reason'} or document['schema']!=SCHEMA or document['cache_id']!=key:raise ValueError()
                values=self._values(document['values']);reason=text(document['reason'],'reason',1500)
                if credential_like(reason):raise ValueError()
            except (ValueError,TypeError,PlatformError):fail('IMPORT_INTEGRITY','Stored compression policy is invalid; inspect its recorded revision.')
            return dict(schema=SCHEMA,cache_id=key,revision=selected,values=values,reason=reason,read_only=True)

    def configure(self,session,scope_id,*,cache_id,values,expected_revision,reason,operation_id):
        revision(expected_revision,zero=True);values=self._values(values);reason=text(reason,'reason',1500)
        if credential_like(reason):fail('CREDENTIAL_CONTENT','Do not put credentials in compression policy reasons.')
        key=text(cache_id,'cache_id');payload=dict(cache_id=key,values=values,expected_revision=expected_revision,reason=reason)
        def action():
            old=self.get(session,scope_id,cache_id=key)
            if old['revision']!=expected_revision:fail('REVISION_CONFLICT','Compression policy changed; read its current revision.')
            document=dict(schema=SCHEMA,cache_id=key,values=values,reason=reason)
            self.store.record_source(session,scope_id,system=SYSTEM,external_id=key,content=encode(document),expected_revision=expected_revision,operation_id='cache-compression-policy:'+digest(operation_id))
            current=self.get(session,scope_id,cache_id=key)
            return {name:value for name,value in current.items() if name!='read_only'}|dict(policy_recorded=True,cache_content_changed=False,model_called=False)
        return self.store._command(session,scope_id,'write',operation_id,'cache.compression_policy',payload,action)

    def plan(self,session,scope_id,*,head,force=False):
        if type(force) is not bool:fail('INPUT_INVALID','Force selection must be boolean.')
        policy=self.get(session,scope_id,cache_id=head['cache_id']);values=policy['values']
        target=max(1,int(min(values['target_ratio'],head['compress_at']*.75)*head['capacity_chars']))
        result=dict(policy=dict(revision=policy['revision'],values=values),target_chars=target,run_after=None,decision=None)
        if force or len(head['content'])>=head['capacity_chars']:return result
        last=self.store.db.execute('''SELECT r.source_id,r.source_revision,r.created_at FROM cache_compressions c
          JOIN cache_revisions r ON r.cache_id=c.cache_id AND r.scope_id=c.scope_id AND r.revision=c.to_revision
          WHERE c.scope_id=? AND c.cache_id=? ORDER BY c.to_revision DESC LIMIT 1''',(scope_id,head['cache_id'])).fetchone()
        if last is None:return result
        if values['min_growth_chars']:
            try:baseline=self.store.get_source(session,scope_id,last['source_id'],last['source_revision'])['content']
            except PlatformError as error:
                if error.code not in ('SOURCE_USE_BLOCKED','NOT_FOUND'):raise
                result['decision']=dict(state='blocked',reason='COMPRESSION_BASELINE_UNAVAILABLE');return result
            growth=max(0,len(head['content'])-len(baseline))
            if growth<values['min_growth_chars']:
                result['decision']=dict(state='deferred',reason='COMPRESSION_MIN_GROWTH',policy_revision=policy['revision'],required_growth_chars=values['min_growth_chars'],observed_growth_chars=growth)
                return result
        deadline=last['created_at']+values['cooldown_seconds']
        if values['cooldown_seconds'] and deadline>self.store.clock():result['run_after']=deadline
        return result
