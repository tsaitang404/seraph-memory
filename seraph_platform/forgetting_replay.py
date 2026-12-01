"""Pinned metadata-only replay into a frozen restored Core. Never activation."""
import hashlib
import hmac
import json
import math
import re
import uuid
from .core import fail,digest,encode,identifier
from .privacy import credential_like
from .maintenance import ScopeMaintenance
from .source_lineage import SourceLineage
from .source_blocks import fence_jobs

SCHEMA='seraph.local-stop-journal/1'
TABLES={
 'request':('forgetting_requests',('id','scope_id','source_id','snapshot_digest','snapshot_json','principal_id','operation_id','created_at')),
 'history':('forgetting_request_revisions',('request_id','scope_id','revision','state','reason','principal_id','operation_id','created_at')),
 'stop':('forgetting_local_stops',('request_id','scope_id','request_revision','principal_id','reason','operation_id','created_at','receipt_json'))}


def _uuid(value):
    if not isinstance(value,str) or str(uuid.UUID(value))!=value:raise ValueError()
    return value


def _number(value):
    if type(value) not in (float,int) or not math.isfinite(value):raise ValueError()


class ForgettingReplay:
    def __init__(self,requests):self.requests=requests;self.store=requests.store;self._key=requests.plans._key
    def export(self,session,scope_id,*,request_id):
        with self.store.transaction():
            current=self.requests.get(session,scope_id,request_id=request_id)
            if not current['local_source_use_blocked']:fail('FORGETTING_STOP_REQUIRED','Export only an existing committed local stop')
            request=dict(self.store.db.execute('SELECT * FROM forgetting_requests WHERE scope_id=? AND id=?',(scope_id,request_id)).fetchone())
            history=[dict(r) for r in self.store.db.execute('SELECT * FROM forgetting_request_revisions WHERE scope_id=? AND request_id=? ORDER BY revision',(scope_id,request_id))]
            stop=dict(self.store.db.execute('SELECT * FROM forgetting_local_stops WHERE scope_id=? AND request_id=?',(scope_id,request_id)).fetchone())
            targets=[dict(r) for r in self.store.db.execute('SELECT source_id,source_revision FROM forgetting_source_blocks WHERE scope_id=? AND request_id=? ORDER BY source_id,source_revision',(scope_id,request_id))]
            if targets!=current['targets']:fail('FORGETTING_JOURNAL_STATE','Stop targets and recorded intent disagree')
            journal={'schema':SCHEMA,'workspace_id':self.store.db.execute('SELECT workspace_id FROM scopes WHERE id=?',(scope_id,)).fetchone()[0],
                'scope_id':scope_id,'request':request,'history':history,'stop':stop,'targets':targets}
            pin=digest(journal);self._validate(journal,pin,scope_id)
            return {'journal':journal,'journal_digest':pin,'metadata_only':True,'source_body_fields_exported':False,'private_operator_metadata_retained':True,'physical_deletion_performed':False}
    def _validate(self,journal,pin,scope):
        try:
            if not isinstance(journal,dict) or len(encode(journal))>750000:raise ValueError()
            if not isinstance(pin,str) or not re.fullmatch('[0-9a-f]{64}',pin) or not hmac.compare_digest(digest(journal),pin):raise ValueError()
            if set(journal)!={'schema','workspace_id','scope_id','request','history','stop','targets'} or journal['schema']!=SCHEMA or journal['scope_id']!=scope:raise ValueError()
            _uuid(journal['workspace_id']);_uuid(scope)
            for name in ('request','stop'):
                if not isinstance(journal[name],dict) or set(journal[name])!=set(TABLES[name][1]):raise ValueError()
            q,s=journal['request'],journal['stop'];key=_uuid(q['id']);_uuid(q['source_id'])
            if q['scope_id']!=scope or s['scope_id']!=scope or s['request_id']!=key or type(s['request_revision']) is not int or s['request_revision']!=1:raise ValueError()
            for row in (q,s):
                _uuid(row['principal_id']);_number(row['created_at'])
                if not isinstance(row['operation_id'],str) or not 1<=len(row['operation_id'])<=2000:raise ValueError()
            if not isinstance(s['reason'],str) or not 1<=len(s['reason'])<=2000:raise ValueError()
            history=journal['history']
            if not isinstance(history,list) or len(history)!=1 or set(history[0])!=set(TABLES['history'][1]):raise ValueError()
            r=history[0]
            if r['request_id']!=key or r['scope_id']!=scope or type(r['revision']) is not int or r['revision']!=1 or r['state']!='recorded':raise ValueError()
            _uuid(r['principal_id']);_number(r['created_at'])
            if any(q[key]!=r[key] for key in ('principal_id','operation_id','created_at')):raise ValueError()
            for field in ('reason','operation_id'):
                if not isinstance(r[field],str) or not 1<=len(r[field])<=2000:raise ValueError()
            targets=journal['targets']
            if not isinstance(targets,list) or not 1<=len(targets)<=100:raise ValueError()
            pairs=set()
            for target in targets:
                if not isinstance(target,dict) or set(target)!={'source_id','source_revision'}:raise ValueError()
                _uuid(target['source_id'])
                if type(target['source_revision']) is not int or not 1<=target['source_revision']<=9223372036854775807:raise ValueError()
                pairs.add((target['source_id'],target['source_revision']))
            if len(pairs)!=len(targets) or not any(p[0]==q['source_id'] for p in pairs):raise ValueError()
            snapshot=json.loads(q['snapshot_json']);receipt=json.loads(s['receipt_json'])
            from .forgetting_journal_metadata import validate
            validate(snapshot)
            if q['snapshot_json']!=encode(snapshot) or s['receipt_json']!=encode(receipt):raise ValueError()
            if digest(snapshot)!=q['snapshot_digest'] or snapshot['scope_id']!=scope or snapshot['source_id']!=q['source_id']:raise ValueError()
            if sorted(snapshot['targets'],key=lambda t:(t['source_id'],t['source_revision']))!=sorted(targets,key=lambda t:(t['source_id'],t['source_revision'])):raise ValueError()
            if snapshot['blockers'] or snapshot['execution_available'] is not False or snapshot['physical_deletion_performed'] is not False:raise ValueError()
            if not isinstance(receipt,dict) or set(receipt)!={'request_id','local_source_use_blocked','source_revisions','jobs_superseded','physical_deletion_performed','external_deletion_performed','in_flight_remote_calls_cancelled','backups_erased'} or type(receipt['jobs_superseded']) is not int or receipt['jobs_superseded']<0:raise ValueError()
            if receipt['request_id']!=key or receipt['local_source_use_blocked'] is not True or type(receipt['source_revisions']) is not int or receipt['source_revisions']!=len(targets):raise ValueError()
            if any(receipt[k] is not False for k in ('physical_deletion_performed','external_deletion_performed','backups_erased','in_flight_remote_calls_cancelled')):raise ValueError()
            if credential_like(encode(journal)):raise ValueError()
        except (ValueError,TypeError,KeyError,AttributeError,RecursionError):fail('FORGETTING_JOURNAL_INVALID','Use the complete unmodified metadata journal and its separately pinned digest')
        return journal
    def _state(self,session,scope,journal,pin):
        self.store._authorize(session,scope,'maintenance');self._validate(journal,pin,scope)
        q,s=journal['request'],journal['stop'];key=q['id'];blocked=[]
        workspace=self.store.db.execute('SELECT workspace_id FROM scopes WHERE id=?',(scope,)).fetchone()[0]
        if workspace!=journal['workspace_id']:blocked.append('WORKSPACE_MISMATCH')
        frozen=ScopeMaintenance(self.store)._read(scope)
        if not frozen['frozen']:blocked.append('SCOPE_NOT_FROZEN')
        missing=[]
        for target in journal['targets']:
            if not self.store.db.execute('SELECT 1 FROM source_revisions WHERE scope_id=? AND source_id=? AND revision=?',(scope,target['source_id'],target['source_revision'])).fetchone():missing.append(target)
        if missing:blocked.append('TARGETS_UNAVAILABLE')
        for principal in {q['principal_id'],s['principal_id'],journal['history'][0]['principal_id']}:
            if not self.store.db.execute('SELECT 1 FROM principals WHERE id=? AND workspace_id=?',(principal,workspace)).fetchone():blocked.append('PRINCIPAL_UNAVAILABLE')
        existing=self.store.db.execute('SELECT * FROM forgetting_requests WHERE scope_id=? AND id=?',(scope,key)).fetchone()
        existing_stop=self.store.db.execute('SELECT * FROM forgetting_local_stops WHERE scope_id=? AND request_id=?',(scope,key)).fetchone()
        if existing:
            head=self.store.db.execute('SELECT revision FROM forgetting_request_heads WHERE scope_id=? AND request_id=?',(scope,key)).fetchone()
            history=[dict(r) for r in self.store.db.execute('SELECT * FROM forgetting_request_revisions WHERE scope_id=? AND request_id=? ORDER BY revision',(scope,key))]
            targets=[dict(r) for r in self.store.db.execute('SELECT source_id,source_revision FROM forgetting_request_targets WHERE scope_id=? AND request_id=? ORDER BY source_id,source_revision',(scope,key))]
            if dict(existing)!=q or not head or head[0]!=1 or history!=journal['history'] or targets!=sorted(journal['targets'],key=lambda t:(t['source_id'],t['source_revision'])):blocked.append('REQUEST_CONFLICT')
        elif self.store.db.execute('SELECT 1 FROM forgetting_requests WHERE id=?',(key,)).fetchone():blocked.append('REQUEST_ID_CONFLICT')
        if existing_stop and dict(existing_stop)!=s:blocked.append('STOP_CONFLICT')
        actual_blocks=[dict(r) for r in self.store.db.execute('SELECT source_id,source_revision FROM forgetting_source_blocks WHERE scope_id=? AND request_id=? ORDER BY source_id,source_revision LIMIT 101',(scope,key))]
        if existing_stop and actual_blocks!=sorted(journal['targets'],key=lambda t:(t['source_id'],t['source_revision'])):blocked.append('PARTIAL_STOP_CONFLICT')
        if (existing_stop or actual_blocks) and not existing:blocked.append('PARTIAL_REQUEST_CONFLICT')
        if actual_blocks and not existing_stop:blocked.append('PARTIAL_STOP_CONFLICT')
        existing_targets=[]
        for target in journal['targets']:
            row=self.store.db.execute('SELECT request_id FROM forgetting_source_blocks WHERE scope_id=? AND source_id=? AND source_revision=?',(scope,target['source_id'],target['source_revision'])).fetchone()
            if row:
                existing_targets.append(target)
                if row[0]!=key:blocked.append('BLOCK_ID_CONFLICT')
        if bool(existing_stop)!=(len(existing_targets)==len(journal['targets'])) or existing_targets and not existing_stop:blocked.append('PARTIAL_STOP_CONFLICT')
        if not missing:
            lineage=SourceLineage(self.store).descendants(session,scope,source_id=q['source_id'])
            if lineage['truncated']:blocked.append('CURRENT_LINEAGE_INCOMPLETE')
            pairs={(t['source_id'],t['source_revision']) for t in journal['targets']}
            if any((t['source_id'],t['source_revision']) not in pairs for t in lineage['nodes']):blocked.append('UNACCOUNTED_CURRENT_DESCENDANTS')
        return {'workspace_id':workspace,'scope_id':scope,'request_id':key,'journal_digest':pin,
            'frozen':frozen['frozen'],'maintenance_revision':frozen['revision'],'scope_event_watermark':self.store.db.execute('SELECT coalesce(max(sequence),0) FROM outbox WHERE scope_id=?',(scope,)).fetchone()[0],
            'request_present':bool(existing),'stop_present':bool(existing_stop),'missing_targets':missing,'blockers':sorted(set(blocked))}
    def _sign(self,review):return hmac.new(self._key,b'local-stop-replay/1:'+encode(review).encode(),hashlib.sha256).hexdigest()
    def preview(self,session,scope_id,*,journal,expected_journal_digest):
        with self.store.transaction():
            state=self._state(session,scope_id,journal,expected_journal_digest);now=self.store.clock()
            review={'schema':'seraph.local-stop-replay-review/1','review_id':identifier(),'principal_id':session.principal_id,
                'observed_at':now,'expires_at':now+300,'state':state,'state_digest':digest(state),'ready':not state['blockers']}
            return dict(review,review_signature=self._sign(review))
    def apply(self,session,scope_id,*,journal,expected_journal_digest,review,reason,operation_id,confirm_local_replay):
        if confirm_local_replay is not True:fail('FORGETTING_REPLAY_CONFIRMATION','Confirm metadata suppression replay into a frozen restoration; no deletion or activation')
        reason,operation_id=self.requests._reason(reason,operation_id)
        self._validate(journal,expected_journal_digest,scope_id)
        try:
            if not isinstance(review,dict) or len(encode(review))>100000:raise ValueError()
            review_digest=digest(review)
        except (ValueError,TypeError,RecursionError):fail('FORGETTING_REPLAY_REVIEW','Use the original replay review')
        payload=dict(journal_digest=expected_journal_digest,review_digest=review_digest,reason=reason,confirm_local_replay=True)
        def action():
            try:
                signed=dict(review);signature=signed.pop('review_signature');ready=signed['ready']
                if not isinstance(signature,str) or not hmac.compare_digest(signature,self._sign(signed)):raise ValueError()
                if signed['schema']!='seraph.local-stop-replay-review/1' or signed['principal_id']!=session.principal_id or ready is not True:raise ValueError()
                if signed['state']['scope_id']!=scope_id or signed['state']['journal_digest']!=expected_journal_digest:raise ValueError()
                if not signed['observed_at']<=self.store.clock()<signed['expires_at'] or signed['expires_at']-signed['observed_at']!=300:raise ValueError()
            except (ValueError,TypeError,KeyError,RecursionError):fail('FORGETTING_REPLAY_REVIEW','Review the current frozen restoration again')
            state=self._state(session,scope_id,journal,expected_journal_digest)
            if state['blockers'] or digest(state)!=signed['state_digest']:fail('REVISION_CONFLICT','Restored metadata or maintenance epoch changed; do not activate')
            q=journal['request'];key=q['id']
            if not state['request_present']:
                self.store.db.execute('INSERT INTO forgetting_requests VALUES (?,?,?,?,?,?,?,?)',tuple(q[k] for k in TABLES['request'][1]))
                for row in journal['history']:self.store.db.execute('INSERT INTO forgetting_request_revisions VALUES (?,?,?,?,?,?,?,?)',tuple(row[k] for k in TABLES['history'][1]))
                self.store.db.execute('INSERT INTO forgetting_request_heads VALUES (?,?,1)',(key,scope_id))
                self.store.db.executemany('INSERT INTO forgetting_request_targets VALUES (?,?,?,?)',[(key,scope_id,t['source_id'],t['source_revision']) for t in journal['targets']])
            if not state['stop_present']:
                s=journal['stop'];self.store.db.execute('INSERT INTO forgetting_local_stops VALUES (?,?,?,?,?,?,?,?)',tuple(s[k] for k in TABLES['stop'][1]))
                for target in journal['targets']:
                    self.store.db.execute('INSERT INTO forgetting_source_blocks VALUES (?,?,?,?)',(scope_id,target['source_id'],target['source_revision'],key))
                    self.store._event(scope_id,'source',target['source_id'],target['source_revision'],'source.use_blocked',operation_id)
            fenced=fence_jobs(self.store,scope_id)
            return {'transition':'forgetting.local_stop.replay','scope_id':scope_id,'replay_actor_id':session.principal_id,'history_origin':'operator_pinned_metadata','request_id':key,'journal_digest':expected_journal_digest,'original_ids_reused':True,'already_present':state['stop_present'],
                'source_revisions':len(journal['targets']),'jobs_superseded':fenced,'scope_unfrozen':False,'physical_deletion_performed':False,'external_deletion_performed':False}
        with self.store.transaction():
            receipt=self.store._command(session,scope_id,'maintenance',operation_id,'forgetting.local_stop.replay',payload,action)
            return {'receipt':receipt,'current':self.requests.get(session,scope_id,request_id=receipt['request_id']),
                'current_scope_frozen':ScopeMaintenance(self.store)._read(scope_id)['frozen']}
