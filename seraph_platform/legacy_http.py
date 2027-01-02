"""Opt-in old HTTP envelope over durable L1 sources, not old fact-store writes."""
from collections import Counter
import json
from .core import Session,fail,text,digest
from .legacy_access import LegacyAccess
from .models import ModelConfiguration
from .privacy import credential_like
from .trust import EvidenceTrust


class LegacyHTTP:
    def __init__(self,store,credentials,bindings):
        self.store=store;self.bindings={};known={credential.digest:credential for credential in credentials}
        if not isinstance(bindings,list):raise ValueError('Use explicit legacy HTTP bindings')
        for row in bindings:
            if not isinstance(row,dict) or set(row)!={'credential_sha256','scope_id','instance_id'}:
                raise ValueError('Invalid legacy HTTP binding')
            sha=row['credential_sha256'];scope=row['scope_id'];instance=row['instance_id']
            if (not isinstance(sha,str) or sha not in known or sha in self.bindings
                    or known[sha].agent_memory_channel is not None
                    or not isinstance(scope,str) or scope not in known[sha].scope_ids
                    or not isinstance(instance,str) or not instance.strip()):raise ValueError('Invalid legacy HTTP binding')
            LegacyAccess(store)._batch(Session(known[sha].principal_id),scope,instance)
            self.bindings[sha]=(scope,instance)

    def binding(self,credential):
        if credential.digest not in self.bindings:fail('NOT_FOUND','Legacy HTTP is not enabled for this credential.')
        scope,instance=self.bindings[credential.digest]
        session=Session(credential.principal_id)
        batch=LegacyAccess(self.store)._batch(session,scope,instance)
        return session,scope,instance,batch

    def _head(self,scope,instance,note):
        return self.store.db.execute('''SELECT r.* FROM legacy_http_heads h JOIN legacy_http_revisions r
            ON r.scope_id=h.scope_id AND r.instance_id=h.instance_id AND r.note_id=h.note_id AND r.revision=h.revision
            WHERE h.scope_id=? AND h.instance_id=? AND h.note_id=?''',(scope,instance,note)).fetchone()

    def delegated(self,scope,instance,note):
        return bool(self.store.db.execute("SELECT 1 FROM plugin_runtime_state s,json_each(s.value_json) v WHERE s.scope_id=? AND s.plugin_id='trilium' AND s.key IN ('configuration_note_ids','managed_note_ids') AND v.value=?",(scope,note)).fetchone()
            or self.store.db.execute('SELECT 1 FROM plugin_documents WHERE scope_id=? AND note_id=?',(scope,note)).fetchone()
            or self.store.db.execute('SELECT 1 FROM trilium_sync_maps WHERE scope_id=? AND instance_id=? AND note_id=?',(scope,instance,note)).fetchone())

    def ingest(self,credential,payload,*,idempotency_key=None):
        if not isinstance(payload,dict) or set(payload)-{'note_id','title','content','tags'} or 'note_id' not in payload:
            fail('INPUT_INVALID','Use the legacy note_id/title/content/tags envelope only.')
        note=text(payload['note_id'],'note_id',200)
        if note!=payload['note_id']:fail('INPUT_INVALID','Use an exact note ID without edge whitespace.')
        values={key:payload.get(key,'') for key in ('title','content','tags')}
        if any(not isinstance(value,str) for value in values.values()):
            fail('INPUT_INVALID','Use textual legacy memory fields.')
        try:
            content_bytes=len(values['content'].encode())
            json.dumps([note,values],ensure_ascii=False).encode('utf-8')
        except UnicodeError:fail('INPUT_INVALID','Use valid Unicode legacy memory fields.')
        if (len(values['title'])>1000 or len(values['tags'])>4000 or content_bytes>200000):
            fail('INPUT_INVALID','Use bounded textual legacy memory fields.')
        if credential_like(json.dumps(values,ensure_ascii=False)):fail('CREDENTIAL_CONTENT','Do not ingest credentials as memories.')
        if idempotency_key is not None:
            idempotency_key=text(idempotency_key,'Idempotency-Key',200)
            if not idempotency_key.isascii():fail('INPUT_INVALID','Use a bounded ASCII idempotency key.')
        with self.store.transaction():
            session,scope,instance,batch=self.binding(credential)
            old=self._head(scope,instance,note)
            request=dict(note_id=note,**values)
            fingerprint=digest(request)
            operation=('legacy-http-key:'+digest([credential.digest,scope,instance,idempotency_key]) if idempotency_key is not None
                else 'legacy-http-arrival:'+digest([instance,note,old['revision'] if old else 0,fingerprint]))
            def apply():
                if old:
                    current=self.store.db.execute('SELECT current_revision FROM sources WHERE id=? AND scope_id=?',(old['source_id'],scope)).fetchone()
                    if not current or current[0]!=old['source_revision']:
                        fail('REVISION_CONFLICT','Ingress source changed outside its versioned transport.')
                    source=self.store.get_source(session,scope,old['source_id'],old['source_revision'])
                    if old['payload_digest']==fingerprint:
                        return {'accepted':True,'inserted':False,'note_id':note,'revision':old['revision'],
                            'stored_as':'plugin_notification' if self.delegated(scope,instance,note) else 'L1','processed':False,'processing_status_requires_poll':True}
                version=old['revision']+1 if old else 1
                delegated=self.delegated(scope,instance,note)
                old_meta=None if old is None else self.store.db.execute('SELECT system,external_id FROM sources WHERE id=?',(old['source_id'],)).fetchone()
                old_system=None if old_meta is None else old_meta['system']
                transitioning=delegated and old_system not in (None,'trilium.notification/1')
                if old and source['content']==values['content'] and not transitioning:
                    sid,source_version=old['source_id'],old['source_revision']
                else:
                    system='trilium.notification/1' if delegated else old_system or 'memory.l1/1'
                    external=old_meta['external_id'] if old_meta is not None and old_system==system else ('legacy-notification:' if system=='trilium.notification/1' else 'legacy-http:')+digest([instance,note])
                    previous=self.store.db.execute('SELECT current_revision FROM sources WHERE scope_id=? AND system=? AND external_id=?',(scope,system,external)).fetchone()
                    recorded=self.store.record_source(session,scope,system=system,external_id=external,content=values['content'],
                        expected_revision=previous[0] if previous else 0,external_revision=str(version),
                        operation_id='legacy-http-source:'+digest(operation))
                    sid,source_version=recorded['source_id'],recorded['revision']
                parent=self.store.db.execute('''SELECT n.source_id,s.current_revision FROM trilium_notes n
                    JOIN sources s ON s.id=n.source_id AND s.scope_id=n.scope_id
                    WHERE n.batch_id=? AND n.note_id=?''',(batch['id'],note)).fetchone()
                parent_id=parent['source_id'] if parent else None;parent_version=parent['current_revision'] if parent else None
                if old and sid==old['source_id'] and source_version==old['source_revision']:
                    parent_id,parent_version=old['parent_source_id'],old['parent_source_revision']
                self.store.db.execute('INSERT INTO legacy_http_revisions VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                    (scope,instance,note,version,sid,source_version,fingerprint,values['title'],values['tags'],
                     parent_id,parent_version,
                     session.principal_id,operation,self.store.clock()))
                self.store.db.execute('''INSERT INTO legacy_http_heads VALUES (?,?,?,?)
                    ON CONFLICT(scope_id,instance_id,note_id) DO UPDATE SET revision=excluded.revision''',(scope,instance,note,version))
                self.store._event(scope,'legacy_http',digest([instance,note]),version,'legacy.http_received',operation)
                return {'accepted':True,'inserted':old is None,'note_id':note,'revision':version,
                    'stored_as':'plugin_notification' if self.delegated(scope,instance,note) else 'L1','processed':False,'processing_status_requires_poll':True}
            return self.store._command(session,scope,'write',operation,'legacy.http_ingest',request,apply)

    def status(self,credential):
        with self.store.transaction():
            session,scope,instance,_=self.binding(credential)
            rows=self.store.db.execute('''SELECT r.* FROM legacy_http_heads h JOIN legacy_http_revisions r
                ON r.scope_id=h.scope_id AND r.instance_id=h.instance_id AND r.note_id=h.note_id AND r.revision=h.revision
                WHERE h.scope_id=? AND h.instance_id=? LIMIT 10001''',(scope,instance)).fetchall()
            if len(rows)>10000:fail('LEGACY_STATUS_TOO_LARGE','This compatibility status exceeds its bounded limit; administrator inspection is required.')
            counts=Counter();blocked=Counter();config=ModelConfiguration(self.store).get(session,scope)
            for row in rows:
                source=self.store.get_source(session,scope,row['source_id'],row['source_revision'])
                if self.delegated(scope,instance,row['note_id']):counts['delegated_to_plugin']+=1;continue
                if not source['content'].strip():counts['done']+=1;continue
                if EvidenceTrust(self.store).lineage(scope,row['source_id'],row['source_revision'])['invalid_ancestor']:
                    counts['pending']+=1;blocked['SOURCE_REVIEW_REQUIRED']+=1;continue
                if config['values'] is None:
                    counts['pending']+=1;blocked['MODEL_UNCONFIGURED']+=1;continue
                archive=self.store.db.execute('SELECT archived_source_id FROM l1_archives WHERE scope_id=? AND source_id=? AND source_revision=?',
                    (scope,row['source_id'],row['source_revision'])).fetchone()
                job=None
                if archive:
                    job=self.store.db.execute("SELECT state FROM jobs WHERE scope_id=? AND kind='knowledge.extract' AND json_extract(payload_json,'$.source_id')=? AND json_extract(payload_json,'$.model_revision')=? ORDER BY created_at DESC,id DESC LIMIT 1",
                        (scope,archive[0],config['revision'])).fetchone()
                state=job['state'] if job else 'queued'
                counts['processing' if state=='running' else 'done' if state=='succeeded' else 'failed' if state=='failed' else 'pending']+=1
            return {'queue':dict(counts) if counts else {'pending':0},'blocked':dict(blocked),
                'semantics':'current_note_revisions; done means extraction completed or empty, never L3 acceptance; delegated_to_plugin requires plugin delivery status',
                'background_worker_started':False,'legacy_history_imported_as_tasks':False}
