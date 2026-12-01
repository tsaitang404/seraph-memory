"""Complete bounded stop catalogs and a durable frozen restoration read barrier."""
import json
import re
import uuid
from .core import fail,encode,digest,PlatformError
from .forgetting_requests import ForgettingRequests
from .forgetting_replay import ForgettingReplay
from .maintenance import ScopeMaintenance

SCHEMA='seraph.stop-catalog/1'


def active_gate(store,scope):
    row=store.db.execute('''SELECT r.* FROM forgetting_recovery_heads h JOIN forgetting_recovery_revisions r
        ON r.scope_id=h.scope_id AND r.revision=h.revision WHERE h.scope_id=?''',(scope,)).fetchone()
    return dict(row) if row else None


class ForgettingCatalog:
    def __init__(self,store):self.store=store;self.requests=ForgettingRequests(store);self.replay=ForgettingReplay(self.requests)
    def export(self,session,scope_id,*,max_requests=100):
        if type(max_requests) is not int or not 1<=max_requests<=500:fail('INPUT_INVALID','Use a bounded catalog size from 1 to 500')
        with self.store.transaction():
            principal=self.store._authorize(session,scope_id,'maintenance')
            rows=self.store.db.execute('SELECT request_id FROM forgetting_local_stops WHERE scope_id=? ORDER BY request_id LIMIT ?',(scope_id,max_requests+1)).fetchall()
            count=self.store.db.execute('SELECT count(*) FROM forgetting_local_stops WHERE scope_id=?',(scope_id,)).fetchone()[0]
            entries=[]
            for row in rows[:max_requests]:
                exported=self.replay.export(session,scope_id,request_id=row[0]);entries.append({'request_id':row[0],'journal_digest':exported['journal_digest']})
            catalog={'schema':SCHEMA,'workspace_id':principal['workspace_id'],'scope_id':scope_id,
                'source_stop_watermark':self.store.db.execute("SELECT coalesce(max(sequence),0) FROM outbox WHERE scope_id=? AND event_type='source.use_blocked'",(scope_id,)).fetchone()[0],
                'stop_count':count,'max_requests':max_requests,'complete':count<=max_requests,'entries':entries}
            return {'catalog':catalog,'catalog_digest':digest(catalog),'metadata_only':True,'source_origin_authenticated':False}
    @staticmethod
    def _validate(catalog,pin,scope):
        try:
            if not isinstance(catalog,dict) or len(encode(catalog))>100000 or set(catalog)!={'schema','workspace_id','scope_id','source_stop_watermark','stop_count','max_requests','complete','entries'}:raise ValueError()
            if not isinstance(pin,str) or not re.fullmatch('[0-9a-f]{64}',pin) or digest(catalog)!=pin:raise ValueError()
            if catalog['schema']!=SCHEMA or catalog['scope_id']!=scope or str(uuid.UUID(catalog['workspace_id']))!=catalog['workspace_id']:raise ValueError()
            if type(catalog['max_requests']) is not int or not 1<=catalog['max_requests']<=500 or type(catalog['stop_count']) is not int or catalog['stop_count']<0:raise ValueError()
            if type(catalog['source_stop_watermark']) is not int or not 0<=catalog['source_stop_watermark']<=9223372036854775807:raise ValueError()
            if catalog['complete'] is not True or not isinstance(catalog['entries'],list) or len(catalog['entries'])!=catalog['stop_count'] or len(catalog['entries'])>catalog['max_requests']:raise ValueError()
            ids=set()
            for entry in catalog['entries']:
                if not isinstance(entry,dict) or set(entry)!={'request_id','journal_digest'}:raise ValueError()
                if str(uuid.UUID(entry['request_id']))!=entry['request_id'] or not re.fullmatch('[0-9a-f]{64}',entry['journal_digest']):raise ValueError()
                ids.add(entry['request_id'])
            if len(ids)!=len(catalog['entries']):raise ValueError()
        except (ValueError,TypeError,KeyError,AttributeError,RecursionError):fail('FORGETTING_CATALOG_INVALID','Use the complete unchanged bounded catalog and its independently pinned digest')
    def check(self,session,scope_id,*,catalog,expected_catalog_digest):
        with self.store.transaction():
            principal=self.store._authorize(session,scope_id,'maintenance');self._validate(catalog,expected_catalog_digest,scope_id)
            blockers=[];missing=[];conflicts=[];incomplete=[]
            frozen=ScopeMaintenance(self.store)._read(scope_id)
            if not frozen['frozen']:blockers.append('SCOPE_NOT_FROZEN')
            if principal['workspace_id']!=catalog['workspace_id']:blockers.append('WORKSPACE_MISMATCH')
            expected={e['request_id']:e['journal_digest'] for e in catalog['entries']}
            actual=[r[0] for r in self.store.db.execute('SELECT request_id FROM forgetting_local_stops WHERE scope_id=? ORDER BY request_id LIMIT 501',(scope_id,))]
            extra=sorted(set(actual)-set(expected))
            if len(actual)>500:blockers.append('CURRENT_CATALOG_LIMIT')
            if extra:blockers.append('UNACCOUNTED_CURRENT_STOPS')
            for key,pin in expected.items():
                if key not in actual:missing.append(key);continue
                try:
                    exported=self.replay.export(session,scope_id,request_id=key)
                except PlatformError:
                    conflicts.append(key);continue
                if exported['journal_digest']!=pin:conflicts.append(key);continue
                state=self.replay._state(session,scope_id,exported['journal'],pin)
                if state['blockers']:incomplete.append({'request_id':key,'blockers':state['blockers']})
            if missing:blockers.append('MISSING_STOP_JOURNALS')
            if conflicts:blockers.append('CONFLICTING_STOP_JOURNALS')
            if incomplete:blockers.append('INCOMPLETE_CURRENT_COVERAGE')
            return {'catalog_digest':expected_catalog_digest,'source_stop_count':catalog['stop_count'],
                'ready_for_local_unfreeze':not blockers,'blockers':sorted(set(blockers)),'missing_request_ids':missing,
                'conflicting_request_ids':conflicts,'unaccounted_current_request_ids':extra,'incomplete_current_coverage':incomplete,
                'maintenance_revision':frozen['revision'],'frozen':frozen['frozen'],'source_latest_state_verified':False,'physical_deletion_performed':False}
    def arm(self,session,scope_id,*,catalog,expected_catalog_digest,reason,operation_id,confirm_read_barrier):
        if confirm_read_barrier is not True:fail('RECOVERY_BARRIER_CONFIRMATION','Confirm a persistent ordinary-read barrier until the pinned catalog is satisfied')
        reason,operation_id=self.requests._reason(reason,operation_id)
        self._validate(catalog,expected_catalog_digest,scope_id)
        payload=dict(catalog_digest=expected_catalog_digest,reason=reason,confirm_read_barrier=True)
        def action():
            principal=self.store._principal(session)
            if principal['workspace_id']!=catalog['workspace_id']:fail('RECOVERY_CATALOG_IDENTITY','Catalog identity does not match this restoration')
            frozen=ScopeMaintenance(self.store)._read(scope_id)
            if not frozen['frozen']:fail('SCOPE_NOT_FROZEN','Freeze the restored scope before pinning recovery requirements')
            old=active_gate(self.store,scope_id)
            if old and old['state']=='armed':
                if old['manifest_digest']!=expected_catalog_digest or old['frozen_revision']!=frozen['revision']:fail('RECOVERY_BARRIER_EXISTS','Inspect and reuse the existing pinned barrier; do not replace its requirements')
                return {'revision':old['revision'],'state':'armed','already_armed':True,'catalog_digest':expected_catalog_digest}
            if old:
                previous={e['request_id']:e['journal_digest'] for e in json.loads(old['manifest_json'])['entries']}
                incoming={e['request_id']:e['journal_digest'] for e in catalog['entries']}
                if any(incoming.get(key)!=pin for key,pin in previous.items()):fail('RECOVERY_REQUIREMENTS_WEAKENED','Do not drop or change previously pinned stop requirements')
            rev=old['revision']+1 if old else 1
            self.store.db.execute('INSERT INTO forgetting_recovery_revisions VALUES (?,?,?,?,?,?,?,?,?,?,?)',
                (scope_id,rev,'armed',frozen['revision'],expected_catalog_digest,encode(catalog),'{}',session.principal_id,reason,operation_id,self.store.clock()))
            self.store.db.execute('INSERT INTO forgetting_recovery_heads VALUES (?,?) ON CONFLICT(scope_id) DO UPDATE SET revision=excluded.revision',(scope_id,rev))
            self.store._event(scope_id,'forgetting_recovery_gate',scope_id,rev,'forgetting.recovery_armed',operation_id)
            return {'revision':rev,'state':'armed','already_armed':False,'catalog_digest':expected_catalog_digest}
        with self.store.transaction():
            receipt=self.store._command(session,scope_id,'maintenance',operation_id,'forgetting.recovery.arm',payload,action)
            return {'receipt':receipt,'current':self.status(session,scope_id)}
    def extend(self,session,scope_id,*,catalog,expected_catalog_digest,expected_revision,reason,operation_id,confirm_extension):
        from .core import revision
        revision(expected_revision)
        if confirm_extension is not True:fail('RECOVERY_EXTENSION_CONFIRMATION','Confirm adding requirements without dropping or changing existing journal pins')
        reason,operation_id=self.requests._reason(reason,operation_id);self._validate(catalog,expected_catalog_digest,scope_id)
        payload=dict(catalog_digest=expected_catalog_digest,expected_revision=expected_revision,reason=reason,confirm_extension=True)
        def action():
            old=active_gate(self.store,scope_id);frozen=ScopeMaintenance(self.store)._read(scope_id)
            if not old or old['state']!='armed' or old['revision']!=expected_revision:fail('REVISION_CONFLICT','Read the current armed recovery barrier before extending')
            if not frozen['frozen'] or old['frozen_revision']!=frozen['revision']:fail('RECOVERY_BARRIER_EPOCH','Preserve the current frozen recovery epoch')
            principal=self.store._principal(session)
            if principal['workspace_id']!=catalog['workspace_id']:fail('RECOVERY_CATALOG_IDENTITY','Catalog identity does not match this restoration')
            previous={e['request_id']:e['journal_digest'] for e in json.loads(old['manifest_json'])['entries']}
            incoming={e['request_id']:e['journal_digest'] for e in catalog['entries']}
            if any(incoming.get(key)!=pin for key,pin in previous.items()):fail('RECOVERY_REQUIREMENTS_WEAKENED','Existing required journal pins cannot be dropped or changed')
            if len(incoming)<=len(previous):fail('RECOVERY_NO_EXTENSION','Reuse the original barrier when no requirements are added')
            rev=old['revision']+1
            self.store.db.execute('INSERT INTO forgetting_recovery_revisions VALUES (?,?,?,?,?,?,?,?,?,?,?)',
                (scope_id,rev,'armed',old['frozen_revision'],expected_catalog_digest,encode(catalog),'{}',session.principal_id,reason,operation_id,self.store.clock()))
            self.store.db.execute('UPDATE forgetting_recovery_heads SET revision=? WHERE scope_id=?',(rev,scope_id))
            self.store._event(scope_id,'forgetting_recovery_gate',scope_id,rev,'forgetting.recovery_extended',operation_id)
            return {'revision':rev,'state':'armed','catalog_digest':expected_catalog_digest,'added_requirements':len(incoming)-len(previous)}
        with self.store.transaction():
            receipt=self.store._command(session,scope_id,'maintenance',operation_id,'forgetting.recovery.extend',payload,action)
            return {'receipt':receipt,'current':self.status(session,scope_id)}

    def status(self,session,scope_id):
        with self.store.transaction():
            self.store._authorize(session,scope_id,'maintenance');gate=active_gate(self.store,scope_id)
            if not gate:return {'state':'not_registered','ordinary_reads_blocked':False,'all_history_verified':False}
            result={k:gate[k] for k in ('revision','state','frozen_revision','manifest_digest','principal_id','reason','created_at')}
            result['ordinary_reads_blocked']=gate['state']=='armed';result['all_history_verified']=False
            history=[dict(r) for r in self.store.db.execute('SELECT revision,state,frozen_revision,manifest_digest,principal_id,reason,created_at FROM forgetting_recovery_revisions WHERE scope_id=? ORDER BY revision DESC LIMIT 101',(scope_id,))]
            result['history']=history[:100];result['history_truncated']=len(history)>100
            if gate['state']=='armed':result['current_check']=self.check(session,scope_id,catalog=json.loads(gate['manifest_json']),expected_catalog_digest=gate['manifest_digest'])
            else:result['release_proof']=json.loads(gate['proof_json'])
            return result
    def before_unfreeze(self,session,scope,epoch):
        gate=active_gate(self.store,scope)
        if not gate or gate['state']!='armed':return None
        if gate['frozen_revision']!=epoch:fail('RECOVERY_BARRIER_EPOCH','Recovery barrier and maintenance epoch disagree; preserve the frozen scope')
        check=self.check(session,scope,catalog=json.loads(gate['manifest_json']),expected_catalog_digest=gate['manifest_digest'])
        if not check['ready_for_local_unfreeze']:fail('RECOVERY_MANIFEST_INCOMPLETE','Pinned stop journals are missing, conflicting or incomplete; scope remains frozen')
        return gate,check
    def released(self,session,scope,proof,new_epoch,reason,operation):
        if proof is None:return
        gate,check=proof;rev=gate['revision']+1
        check=dict(check,unfreeze_maintenance_revision=new_epoch,activation_performed=False,backups_erased=False)
        self.store.db.execute('INSERT INTO forgetting_recovery_revisions VALUES (?,?,?,?,?,?,?,?,?,?,?)',
            (scope,rev,'released',gate['frozen_revision'],gate['manifest_digest'],gate['manifest_json'],encode(check),session.principal_id,reason,operation,self.store.clock()))
        self.store.db.execute('UPDATE forgetting_recovery_heads SET revision=? WHERE scope_id=?',(rev,scope))
        self.store._event(scope,'forgetting_recovery_gate',scope,rev,'forgetting.recovery_released',operation)
