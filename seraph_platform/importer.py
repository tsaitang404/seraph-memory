"""Offline, single-snapshot importer into a dedicated empty scope.

All source rows and Trilium metadata are retained in a per-batch ledger. Core
records remain candidates. Rollback withdraws the isolated scope, never deletes
immutable history or overwrites subsequent work. No SSH, HTTP, provider or sync.
"""
from collections import Counter, defaultdict
import base64
import hashlib
import json
from pathlib import Path
import sqlite3

from .core import PlatformStore, Session, PlatformError, fail, identifier, text


def dump(value):
    try:
        return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)
    except (TypeError, ValueError):
        fail('IMPORT_FORMAT', 'Export must be finite JSON.')


def checksum(value):
    return hashlib.sha256(dump(value).encode()).hexdigest()


def legacy_id(value):
    if type(value) not in (str, int) or not str(value).strip():
        fail('IMPORT_FORMAT', 'A stable legacy identifier is required.')
    return str(value)


def read_legacy_sqlite(path, notes=None):
    """Read an existing LOCAL source DB inside a consistent read transaction."""
    path=Path(path).absolute()
    db=sqlite3.connect(path.as_uri()+'?mode=ro', uri=True)
    db.row_factory=sqlite3.Row
    try:
        db.execute('PRAGMA query_only=ON')
        db.execute('BEGIN')
        tables={r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not {'facts','entities'} <= tables:
            fail('IMPORT_FORMAT','Source is not a supported legacy memory database.')
        from .legacy_queue_audit import inspect_connection,require_drained
        require_drained(inspect_connection(db,tables))
        result={}
        for source,target in [('facts','facts'),('entities','entities'),('entity_relations','relations'),
                              ('fact_entities','fact_entities'),('note_map','note_map')]:
            result[target]=[{k:({'encoding':'base64','bytes':base64.b64encode(v).decode()} if isinstance(v,bytes) else v)
                             for k,v in dict(row).items()} for row in db.execute(f'SELECT * FROM {source}')] if source in tables else []
        result['notes']=[] if notes is None else notes
        return result
    finally:
        db.rollback()
        db.close()


class OfflineImporter:
    def __init__(self, store: PlatformStore):
        self.store=store

    def _rows(self, data):
        if not isinstance(data,dict) or not {'facts','entities'} <= set(data):
            fail('IMPORT_FORMAT','Use a raw legacy export with facts and entities, not a prototype snapshot.')
        if 'pending_extractions' in data:
            from .legacy_queue_audit import summarize_rows,require_drained
            require_drained(summarize_rows(data['pending_extractions']))
        groups=[('entity','entities','entity_id'),('fact','facts','fact_id'),
                ('relation','relations','relation_id'),('fact_entity','fact_entities',None),
                ('note_map','note_map',None),('note','notes','noteId')]
        rows=[];seen={}
        for kind,key,id_field in groups:
            values=data.get(key,[])
            if key=='notes' and isinstance(values,dict):
                if any(not isinstance(v,dict) or ('noteId' in v and str(v['noteId'])!=str(k)) for k,v in values.items()):
                    fail('IMPORT_FORMAT','Note dictionary keys and noteId values must agree.')
                values=[{**v,'noteId':k} for k,v in values.items()]
            if not isinstance(values,list):fail('IMPORT_FORMAT',f'{key} must be a list or supported note dictionary.')
            for row in values:
                if not isinstance(row,dict):fail('IMPORT_FORMAT','Every exported row must be an object.')
                raw=dump(row)
                if len(raw.encode())>1_000_000:fail('IMPORT_TOO_LARGE','One export row exceeds the 1 MB archival limit.')
                if kind=='fact_entity':key_id=dump([legacy_id(row.get('fact_id')),legacy_id(row.get('entity_id'))])
                elif kind=='note_map':key_id=dump([legacy_id(row.get('note_id')),legacy_id(row.get('fact_id'))])
                else:key_id=legacy_id(row.get(id_field))
                compared={k:v for k,v in row.items() if k not in ('parentNoteIds','paths','path','branches')} if kind=='note' else row
                fp=checksum(compared);previous=seen.get((kind,key_id));duplicate=previous is not None
                if duplicate and previous!=fp:fail('IMPORT_DUPLICATE_CONFLICT','Same legacy ID has conflicting source rows; target was not changed.')
                seen[kind,key_id]=fp
                rows.append((kind,key_id,row,duplicate))
        return rows

    def _note_roles(self,data):
        config=data.get('trilium_roles',{})
        if not isinstance(config,dict) or set(config)-{'fact_roots','entity_roots'}:
            fail('IMPORT_ROLE_FORMAT','Invalid explicit directory roles.')
        if not config:return {}
        notes=data.get('notes',[])
        if isinstance(notes,dict):notes=[{**v,'noteId':k} for k,v in notes.items()]
        ids={legacy_id(n.get('noteId')) for n in notes};children=defaultdict(set)
        for n in notes:
            key=legacy_id(n['noteId'])
            if not isinstance(n.get('childNoteIds',[]),list) or not isinstance(n.get('parentNoteIds',[]),list):
                fail('IMPORT_ROLE_FORMAT','Directory hierarchy fields must be arrays.')
            for child in n.get('childNoteIds',[]):
                if str(child) in ids:children[key].add(str(child))
            for parent in n.get('parentNoteIds',[]):
                if str(parent) in ids:children[str(parent)].add(key)
        roots=defaultdict(set)
        for field,role in [('fact_roots','fact'),('entity_roots','entity')]:
            values=config.get(field,[])
            if not isinstance(values,list):fail('IMPORT_ROLE_FORMAT','Directory roots must be lists of note IDs.')
            for root in values:
                root=legacy_id(root)
                if root not in ids:fail('IMPORT_ROLE_ROOT_MISSING','A declared directory root was not exported.')
                roots[root].add(role)
        result=defaultdict(set)
        for root,roles in roots.items():
            todo=[root];seen=set()
            while todo:
                note=todo.pop()
                if note in seen:continue
                seen.add(note)
                if note!=root and note in roots:continue
                result[note].update(roles)
                todo.extend(children[note])
        return result

    def _admin_batch(self, session, batch_id):
        p=self.store._admin(session)
        b=self.store.db.execute('SELECT * FROM import_batches WHERE id=? AND workspace_id=?',(batch_id,p['workspace_id'])).fetchone()
        if not b:fail('NOT_FOUND','Import batch is unavailable.')
        return b

    def _ref(self,batch,kind,key):
        return [dict(r) for r in self.store.db.execute('SELECT * FROM legacy_refs WHERE batch_id=? AND kind=? AND legacy_id=? ORDER BY part',(batch,kind,legacy_id(key)))]

    def _link(self,batch,scope,kind,key,column,target,part=0):
        assert column in ('entity_id','assertion_id','source_id')
        self.store.db.execute(f'INSERT INTO legacy_refs(batch_id,scope_id,kind,legacy_id,part,{column}) VALUES (?,?,?,?,?,?)',(batch,scope,kind,key,part,target))

    def _bind(self,batch,scope,note_id,kind,target):
        column={'entity':'entity_id','assertion':'assertion_id'}[kind]
        if kind=='entity' and self.store.db.execute("SELECT 1 FROM trilium_bindings WHERE batch_id=? AND note_id=? AND target_kind='entity' AND target_id!=?",(batch,note_id,target)).fetchone():
            fail('AMBIGUOUS_NOTE_BINDING','One note cannot silently bind different entities.')
        self.store.db.execute(f'INSERT OR IGNORE INTO trilium_bindings(batch_id,note_id,scope_id,target_kind,target_id,{column}) VALUES (?,?,?,?,?,?)',(batch,note_id,scope,kind,target,target))

    def _data_digest(self,scope):
        # All domain changes emit outbox records; include immutable contents and
        # direct reference links as well. Queue dispatch is deliberately excluded.
        content={}
        for table in ('sources','source_revisions','entities','entity_keys','entity_revisions',
                      'assertions','assertion_keys','assertion_revisions','assertion_evidence',
                      'acceptances','acceptance_history','outbox','legacy_refs','trilium_notes','trilium_bindings','legacy_fact_entity_links'):
            query=f'SELECT * FROM {table} WHERE scope_id=?'
            if table=='outbox':query+=" AND event_type!='scope.maintenance_changed'"
            content[table]=sorted((dict(r) for r in self.store.db.execute(query,(scope,))),key=dump)
        return checksum(content)

    def import_data(self,session,scope_id,*,instance_id,data):
        instance_id=text(instance_id,'instance_id')
        # Detach caller-owned structures; row order is part of this immutable snapshot.
        data=json.loads(dump(data));rows=self._rows(data);note_roles=self._note_roles(data)
        metadata={k:v for k,v in data.items() if k not in ('entities','facts','relations','fact_entities','note_map','notes')}
        input_digest=checksum({'metadata':metadata,'records':sorted([(k,i,r) for k,i,r,_ in rows],key=dump)})
        with self.store.transaction():
            principal=self.store._admin(session)
            scope=self.store.db.execute('SELECT 1 FROM scopes WHERE id=? AND workspace_id=?',(scope_id,principal['workspace_id'])).fetchone()
            if not scope:fail('NOT_FOUND','Import scope is unavailable.')
            old=self.store.db.execute('SELECT * FROM import_batches WHERE workspace_id=? AND instance_id=?',(principal['workspace_id'],instance_id)).fetchone()
            if old:
                if old['scope_id']!=scope_id:fail('IMPORT_INSTANCE_BOUND','Source instance already maps to a different scope.')
                if old['input_digest']!=input_digest:fail('IMPORT_SOURCE_CHANGED','Snapshot changed; incremental migration is not implemented. Existing mapping was preserved.')
                if old['state']=='rolled_back':fail('IMPORT_ROLLED_BACK','Do not reactivate a withdrawn import by retrying it.')
                self.store._authorize(session,scope_id,'write')
                return self.reconcile(session,old['id'])
            self.store._authorize(session,scope_id,'write')
            for table in ('sources','entities','assertions','jobs','outbox','import_batches'):
                if self.store.db.execute(f'SELECT 1 FROM {table} WHERE scope_id=? LIMIT 1',(scope_id,)).fetchone():
                    fail('IMPORT_SCOPE_NOT_EMPTY','Use an explicitly chosen empty, isolated scope; existing data was not overwritten.')
            batch=identifier()
            self.store.db.execute('INSERT INTO import_batches(id,workspace_id,scope_id,instance_id,input_digest,state,principal_id,created_at,metadata_json) VALUES (?,?,?,?,?,\'committed\',?,?,?)',
                                  (batch,principal['workspace_id'],scope_id,instance_id,input_digest,principal['id'],self.store.clock(),dump(metadata)))
            note_meta=defaultdict(list)
            for kind,key,row,_ in rows:
                if kind=='note':note_meta[key].append(row)
                if kind=='note_map':note_meta[legacy_id(row['note_id'])]
                if kind=='entity' and row.get('noteId'):note_meta[legacy_id(row['noteId'])]
            for note_id,variants in note_meta.items():
                self.store.db.execute('INSERT INTO trilium_notes VALUES (?,?,?,?,?)',(batch,note_id,scope_id,None,dump({'variants':variants,'exported':bool(variants)})))
            ambiguous_note_maps=defaultdict(set)
            for kind,_,row,_ in rows:
                if kind=='note_map':ambiguous_note_maps[legacy_id(row['note_id'])].add(legacy_id(row['fact_id']))
            for ordinal,(kind,key,row,duplicate) in enumerate(rows):
                status,reason='imported',None
                if duplicate:
                    status,reason='excluded','CLONE_PATH' if kind=='note' else 'DUPLICATE_RECORD'
                else:
                    try:
                        with self.store.transaction():
                            pending=self._item(session,scope_id,batch,instance_id,ordinal,kind,key,row,ambiguous_note_maps,note_roles)
                            if pending:status,reason='review',pending
                    except PlatformError as exc:
                        status,reason='review',exc.code
                self.store.db.execute('INSERT INTO import_items VALUES (?,?,?,?,?,?,?,?)',
                    (batch,ordinal,kind,key,checksum(row),dump(row),status,reason))
            report=self._report(batch)
            self.store.db.execute('UPDATE import_batches SET data_digest=?,report_json=? WHERE id=?',(self._data_digest(scope_id),dump(report),batch))
            return self.reconcile(session,batch)

    def _item(self,session,scope,batch,instance,ordinal,kind,key,row,note_maps,note_roles):
        op=lambda label:f'import:{batch}:{ordinal}:{label}'
        source=self.store.record_source(session,scope,system='legacy.record/1',external_id=checksum([instance,kind,key]),
                                         content=dump(row),operation_id=op('source'))
        sid=source['source_id']
        if kind=='entity':
            e=self.store.create_entity(session,scope,namespace='legacy.entity/1',external_key=checksum([instance,key]),
                type_key=row.get('entity_type') or 'unknown',name=row.get('name'),operation_id=op('entity'))
            if row.get('description'):
                self.store.revise_entity(session,scope,e['entity_id'],name=row['name'],description=row['description'],
                    expected_revision=1,reason='Preserved legacy description; not independently verified.',operation_id=op('description'))
            self._link(batch,scope,kind,key,'entity_id',e['entity_id'])
            if row.get('noteId'):self._bind(batch,scope,legacy_id(row['noteId']),'entity',e['entity_id'])
        elif kind=='fact':
            content=row.get('content')
            if not isinstance(content,str) or not content.strip():fail('EMPTY_FACT','Fact has no usable text; raw row retained for review.')
            # Preserve the complete row in the ledger/source; chunking does not discard text.
            for part,start in enumerate(range(0,len(content),16000)):
                body={'text':content[start:start+16000]}
                if not body['text'].strip():continue
                a=self.store.create_assertion(session,scope,body=body,source_id=sid,source_revision=1,operation_id=op(f'fact-{part}'))
                self._link(batch,scope,kind,key,'assertion_id',a['assertion_id'],part)
        elif kind=='relation':
            a=self._ref(batch,'entity',row.get('source_entity'));b=self._ref(batch,'entity',row.get('target_entity'))
            if not a or not b:fail('MISSING_ENTITY','Relation endpoints are unresolved.')
            facts=[]
            if row.get('fact_id') not in (None,0,'0'):
                facts=self._ref(batch,'fact',row['fact_id'])
                if not facts:fail('MISSING_FACT','Relation refers to a missing fact.')
            subject,target=a[0]['entity_id'],b[0]['entity_id']
            predicate=text(row.get('relation'),'relation',100)
            names=[self.store.get_entity(session,scope,x)['name'] for x in (subject,target)]
            body={'text':f'{names[0]} {predicate} {names[1]}','subject_id':subject,'predicate':predicate,'object_entity_id':target}
            result=self.store.create_assertion(session,scope,body=body,source_id=sid,source_revision=1,operation_id=op('relation'))
            self._link(batch,scope,kind,key,'assertion_id',result['assertion_id'])
            if facts:
                fact=self.store.get_assertion(session,scope,facts[0]['assertion_id'])
                self.store.create_assertion(session,scope,body=body,source_id=fact['source_id'],source_revision=fact['source_revision'],operation_id=op('fact-evidence'))
        elif kind=='fact_entity':
            facts=self._ref(batch,'fact',row['fact_id']);entities=self._ref(batch,'entity',row['entity_id'])
            if not facts or not entities:fail('MISSING_REFERENCE','Fact/entity association is unresolved.')
            for f in facts:self.store.db.execute('INSERT OR IGNORE INTO legacy_fact_entity_links VALUES (?,?,?,?)',(batch,scope,f['assertion_id'],entities[0]['entity_id']))
        elif kind=='note_map':
            note_id=legacy_id(row['note_id'])
            if len(note_maps[note_id])!=1:fail('AMBIGUOUS_NOTE_MAP','Note maps to multiple legacy facts; resolve explicitly.')
            facts=self._ref(batch,'fact',row['fact_id'])
            if not facts:fail('MISSING_FACT','Note mapping refers to a missing fact.')
            for f in facts:self._bind(batch,scope,note_id,'assertion',f['assertion_id'])
        elif kind=='note':
            self._link(batch,scope,kind,key,'source_id',sid)
            self.store.db.execute('UPDATE trilium_notes SET source_id=? WHERE batch_id=? AND note_id=?',(sid,batch,key))
            try:
                with self.store.transaction():
                    self._note_bindings(batch,scope,key,row,note_maps,note_roles.get(key,set()))
            except PlatformError as exc:
                return exc.code

    def _note_bindings(self,batch,scope,key,row,note_maps,roles):
        attributes=row.get('attributes',[])
        if not isinstance(attributes,list) or any(not isinstance(a,dict) for a in attributes):
            fail('INVALID_NOTE_ATTRIBUTES','Note attributes need review.')
        attrs={}
        for attribute in attributes:
            if attribute.get('type')!='label':continue
            name,value=attribute.get('name'),attribute.get('value')
            if not isinstance(name,str):fail('INVALID_NOTE_ATTRIBUTES','Attribute names must be strings.')
            if name in attrs and attrs[name]!=value:fail('AMBIGUOUS_NOTE_ATTRIBUTES','Conflicting repeated labels require review.')
            attrs[name]=value
        entity_key=attrs.get('entityId');fact_key=attrs.get('factId')
        if attrs.get('syncKey') and entity_key is None and fact_key is None:
            if len(roles)>1:fail('AMBIGUOUS_NOTE_ROLE','Cloned note belongs to multiple directory roles.')
            if roles=={'fact'} and attrs.get('entityType'):fail('IMPORT_ROLE_CONFLICT','Directory role conflicts with an entity type label.')
            if roles=={'fact'}:fact_key=attrs['syncKey']
            elif roles=={'entity'}:entity_key=attrs['syncKey']
            elif attrs.get('entityType'):entity_key=attrs['syncKey']
            elif note_maps[key]=={legacy_id(attrs['syncKey'])}:fact_key=attrs['syncKey']
            else:fail('UNCLASSIFIED_SYNC_KEY','syncKey needs an explicit entity/fact classification.')
        if entity_key is not None:
            refs=self._ref(batch,'entity',entity_key)
            if not refs:fail('MISSING_ENTITY','Note entity binding is unresolved.')
            self._bind(batch,scope,key,'entity',refs[0]['entity_id'])
        if fact_key is not None:
            if note_maps[key] and note_maps[key]!={legacy_id(fact_key)}:fail('AMBIGUOUS_NOTE_MAP','Export metadata and note_map disagree.')
            refs=self._ref(batch,'fact',fact_key)
            if not refs:fail('MISSING_FACT','Note fact binding is unresolved.')
            for f in refs:self._bind(batch,scope,key,'assertion',f['assertion_id'])
        if 'content' not in row and row.get('type')!='book':
            fail('NOTE_CONTENT_NOT_EXPORTED' if row.get('type','text')=='text' else 'ATTACHMENT_CONTENT_NOT_EXPORTED','Only exported note metadata was preserved; content needs a separate export.')

    def _report(self,batch):
        by_kind={};total=Counter()
        for r in self.store.db.execute('SELECT kind,status,COUNT(*) n FROM import_items WHERE batch_id=? GROUP BY kind,status',(batch,)):
            counts=by_kind.setdefault(r['kind'],{'input':0,'imported':0,'review':0,'excluded':0})
            counts['input']+=r['n'];counts[r['status']]+=r['n'];total['input']+=r['n'];total[r['status']]+=r['n']
        reasons={r['reason_code']:r['n'] for r in self.store.db.execute('SELECT reason_code,COUNT(*) n FROM import_items WHERE batch_id=? AND reason_code IS NOT NULL GROUP BY reason_code',(batch,))}
        return {'batch_id':batch,'local_only':True,'ready_for_cutover':False,'counts':dict(total),'by_kind':by_kind,'review_reasons':reasons,
                'legacy_refs':self.store.db.execute('SELECT COUNT(*) FROM legacy_refs WHERE batch_id=?',(batch,)).fetchone()[0],
                'trilium_notes':self.store.db.execute('SELECT COUNT(*) FROM trilium_notes WHERE batch_id=?',(batch,)).fetchone()[0],
                'trilium_bindings':self.store.db.execute('SELECT COUNT(*) FROM trilium_bindings WHERE batch_id=?',(batch,)).fetchone()[0],
                'notes_without_export':sum(not json.loads(r[0])['exported'] for r in self.store.db.execute('SELECT metadata_json FROM trilium_notes WHERE batch_id=?',(batch,))),
                'unbound_notes':self.store.db.execute('SELECT COUNT(*) FROM trilium_notes n WHERE n.batch_id=? AND NOT EXISTS (SELECT 1 FROM trilium_bindings b WHERE b.batch_id=n.batch_id AND b.note_id=n.note_id)',(batch,)).fetchone()[0]}

    def reconcile(self,session,batch_id):
        with self.store.transaction():
            b=self._admin_batch(session,batch_id);report=self._report(batch_id)
            actual=[(r['kind'],r['legacy_id'],json.loads(r['record_json'])) for r in self.store.db.execute('SELECT * FROM import_items WHERE batch_id=?',(batch_id,))]
            report.update(state=b['state'],foreign_key_violations=len(self.store.db.execute('PRAGMA foreign_key_check').fetchall()),accounted=checksum({'metadata':json.loads(b['metadata_json']),'records':sorted(actual,key=dump)})==b['input_digest'] and all(v['input']==v['imported']+v['review']+v['excluded'] for v in report['by_kind'].values()),
                          unchanged=self._data_digest(b['scope_id'])==b['data_digest'],
                          source_records_verified=all(checksum(json.loads(r['record_json']))==r['record_digest'] for r in self.store.db.execute('SELECT * FROM import_items WHERE batch_id=?',(batch_id,))))
            return report

    def items(self,session,batch_id,*,after=-1,limit=100,include_record=False):
        if type(after) is not int or after < -1 or type(limit) is not int or not 1<=limit<=1000 or type(include_record) is not bool:
            fail('IMPORT_FORMAT','Invalid item page request.')
        with self.store.transaction():
            self._admin_batch(session,batch_id)
            rows=[dict(r) for r in self.store.db.execute('SELECT * FROM import_items WHERE batch_id=? AND ordinal>? ORDER BY ordinal LIMIT ?',(batch_id,after,limit+1))]
            for r in rows:
                raw=r.pop('record_json')
                if include_record:r['record']=json.loads(raw)
            return {'items':rows[:limit],'has_more':len(rows)>limit,'cursor':rows[min(limit,len(rows))-1]['ordinal'] if rows else after}

    def mappings(self,session,batch_id,kind,legacy_key):
        with self.store.transaction():
            b=self._admin_batch(session,batch_id)
            if b['state']!='committed':fail('IMPORT_ROLLED_BACK','Mappings are audit-only after rollback.')
            return self._ref(batch_id,kind,legacy_key)

    def note_mappings(self,session,batch_id,note_id):
        with self.store.transaction():
            b=self._admin_batch(session,batch_id)
            if b['state']!='committed':fail('IMPORT_ROLLED_BACK','Note mappings are audit-only after rollback.')
            return [dict(r) for r in self.store.db.execute('SELECT * FROM trilium_bindings WHERE batch_id=? AND note_id=? ORDER BY target_kind,target_id',(batch_id,note_id))]

    def rollback(self,session,batch_id):
        with self.store.transaction():
            b=self._admin_batch(session,batch_id)
            if b['state']=='rolled_back':return self.reconcile(session,batch_id)
            self.store._authorize(session,b['scope_id'],'write')
            from .maintenance import ScopeMaintenance
            ScopeMaintenance(self.store)._remote_quiet(b['scope_id'])
            checked=self.reconcile(session,batch_id)
            if not checked['accounted'] or not checked['source_records_verified']:
                fail('IMPORT_INTEGRITY','Import ledger changed; nothing was withdrawn.')
            if self._data_digest(b['scope_id'])!=b['data_digest']:fail('ROLLBACK_MODIFIED','Domain data changed after import; nothing was withdrawn.')
            if self.store.db.execute('SELECT 1 FROM jobs WHERE scope_id=? AND attempts>0 LIMIT 1',(b['scope_id'],)).fetchone():
                fail('ROLLBACK_ACTIVITY','Tasks have run; review their effects before rollback.')
            self.store.db.execute("UPDATE jobs SET state='cancelled',fencing_token=fencing_token+1,lease_until=NULL,updated_at=? WHERE scope_id=? AND state IN ('queued','retry_wait','running')",(self.store.clock(),b['scope_id']))
            self.store.db.execute("UPDATE import_batches SET state='rolled_back',rolled_back_at=? WHERE id=?",(self.store.clock(),batch_id))
            return self.reconcile(session,batch_id)
