"""Scoped production L2/L3 inspection and editing, using the existing core IDs.

Tags and personal graph views are separate versioned source aggregates. They
never create knowledge, count as evidence or trigger extraction/promotion.
"""
import json
import math
import unicodedata
from .core import fail,text,revision,digest,encode
from .review import KnowledgeReview
from .retrieval import Retrieval
from .migration_quarantine import source_held
from .privacy import credential_like,mask_credential_lines

TAG_SYSTEM='platform.entity-tags/1'
VIEW_SYSTEM='platform.graph-view/1'


class KnowledgeViews:
    def __init__(self,store):self.store=store;self.review=KnowledgeReview(store)

    def _metadata(self,session,scope,system,key):
        self.store._authorize(session,scope,'read')
        row=self.store.db.execute('SELECT id,current_revision FROM sources WHERE scope_id=? AND system=? AND external_id=?',(scope,system,key)).fetchone()
        if not row:return {'revision':0,'value':None}
        value=self.store.get_source(session,scope,row['id'],row['current_revision'])
        return {'revision':row['current_revision'],'value':json.loads(value['content'])}

    def tags_get(self,session,scope_id,*,entity_id):
        self.store.get_entity(session,scope_id,entity_id)
        value=self._metadata(session,scope_id,TAG_SYSTEM,entity_id)
        return {'entity_id':entity_id,'revision':value['revision'],'tags':value['value'] or []}

    def tags_set(self,session,scope_id,*,entity_id,tags,expected_revision,reason,operation_id):
        self.store.get_entity(session,scope_id,entity_id);revision(expected_revision,zero=True)
        if not isinstance(tags,list) or len(tags)>32:fail('INPUT_INVALID','Use at most 32 labels per entity.')
        result=sorted(set(unicodedata.normalize('NFKC',text(tag,'tag',64)).casefold() for tag in tags))
        if credential_like(encode(result)):fail('CREDENTIAL_CONTENT','Tags cannot contain credentials.')
        payload=dict(entity_id=entity_id,tags=result,expected_revision=expected_revision,reason=text(reason,'reason',2000))
        def action():
            current=self.tags_get(session,scope_id,entity_id=entity_id)
            if current['revision']!=expected_revision:fail('REVISION_CONFLICT','Tags changed.')
            if current['tags']==result:return current
            record=self.store.record_source(session,scope_id,system=TAG_SYSTEM,external_id=entity_id,content=encode(result),expected_revision=expected_revision,operation_id='tag-source:'+digest(operation_id))
            return {'entity_id':entity_id,'tags':result,'revision':record['revision']}
        return self.store._command(session,scope_id,'write',operation_id,'graph.tags_set',payload,action)

    def view_get(self,session,scope_id):return self._metadata(session,scope_id,VIEW_SYSTEM,session.principal_id)

    def entity_edit(self,session,scope_id,*,entity_id,name,description,type_key,tags,expected_revision,expected_tags_revision,reason,operation_id):
        payload=dict(entity_id=entity_id,name=name,description=description,type_key=type_key,tags=tags,expected_revision=expected_revision,expected_tags_revision=expected_tags_revision,reason=reason)
        def action():
            current=self.store.get_entity(session,scope_id,entity_id)
            if current['current_revision']!=expected_revision or self.tags_get(session,scope_id,entity_id=entity_id)['revision']!=expected_tags_revision:fail('REVISION_CONFLICT','Entity or labels changed.')
            if type_key!=current['type_key']:
                self.store.retype_entity(session,scope_id,entity_id,type_key=type_key,expected_revision=current['current_revision'],reason=reason,operation_id='entity-type:'+digest(operation_id))
                current=self.store.get_entity(session,scope_id,entity_id)
            if name!=current['name'] or description!=current['description']:
                self.store.revise_entity(session,scope_id,entity_id,name=name,description=description,expected_revision=current['current_revision'],reason=reason,operation_id='entity-metadata:'+digest(operation_id))
            tag_result=self.tags_set(session,scope_id,entity_id=entity_id,tags=tags,expected_revision=expected_tags_revision,reason=reason,operation_id='entity-tags:'+digest(operation_id))
            return dict(entity=self.store.get_entity(session,scope_id,entity_id),tags=tag_result)
        with self.store.transaction():return self.store._command(session,scope_id,'write',operation_id,'graph.entity_edit',payload,action)

    def view_set(self,session,scope_id,*,document,expected_revision,operation_id):
        revision(expected_revision,zero=True)
        if not isinstance(document,dict) or set(document)!={'version','layout','regions','positions','viewport'} or document['version']!=1 or document['layout'] not in ('auto','manual'):
            fail('INPUT_INVALID','Invalid graph layout.')
        def number(value,low=-100000,high=100000):return type(value) in (int,float) and math.isfinite(value) and low<=value<=high
        if not isinstance(document['positions'],list) or len(document['positions'])>10000 or not isinstance(document['regions'],list) or len(document['regions'])>128:fail('INPUT_INVALID','Layout is too large.')
        seen=set()
        for p in document['positions']:
            if not isinstance(p,dict) or set(p)!={'id','x','y'} or not isinstance(p['id'],str) or p['id'] in seen or not number(p['x']) or not number(p['y']):fail('INPUT_INVALID','Invalid node position.')
            self.store.get_entity(session,scope_id,p['id']);seen.add(p['id'])
        seen=set()
        for r in document['regions']:
            if (not isinstance(r,dict) or set(r)!={'tag','x','y','radius','visible'} or not isinstance(r['tag'],str) or not 1<=len(r['tag'])<=128 or r['tag'] in seen
                    or not number(r['x']) or not number(r['y']) or not number(r['radius'],150,900) or type(r['visible']) is not bool):fail('INPUT_INVALID','Invalid tag region.')
            seen.add(r['tag'])
        v=document['viewport']
        if not isinstance(v,dict) or set(v)!={'zoom','x','y'} or not number(v['zoom'],.35,2.5) or not number(v['x']) or not number(v['y']):fail('INPUT_INVALID','Invalid viewport.')
        content=encode(document)
        if len(content.encode())>200000:fail('INPUT_TOO_LARGE','Use a bounded graph view.')
        def action():
            current=self.view_get(session,scope_id)
            if current['revision']!=expected_revision:fail('REVISION_CONFLICT','Another browser changed the layout; reload before saving.')
            if current['value']==document:return current
            record=self.store.record_source(session,scope_id,system=VIEW_SYSTEM,external_id=session.principal_id,content=content,expected_revision=expected_revision,operation_id='view-source:'+digest(operation_id))
            return {'revision':record['revision'],'value':document}
        return self.store._command(session,scope_id,'write',operation_id,'graph.view_set',dict(document=document,expected_revision=expected_revision),action)

    def _held(self,scope,record):
        from .trust import EvidenceTrust
        return any(source_held(self.store,scope,sid) for ref in record['evidence'] for sid in EvidenceTrust(self.store).lineage(scope,ref['source_id'],ref['source_revision'])['visited'])

    def list(self,session,scope_id,*,query='',kind='all',status='all',min_confidence=None,after='',limit=25):
        if type(limit) is not int or not 1<=limit<=100 or not isinstance(query,str) or len(query)>300 or not isinstance(after,str):fail('INPUT_INVALID','Use bounded list filters.')
        if kind not in ('all','fact','preference','constraint','procedure','decision','hypothesis') or status not in ('all','unassessed','verified','needs_review','rejected'):fail('INPUT_INVALID','Unknown knowledge filter.')
        if min_confidence is not None and (type(min_confidence) not in (int,float) or not math.isfinite(min_confidence) or not 0<=min_confidence<=1):fail('INPUT_INVALID','Invalid confidence threshold.')
        with self.store.transaction():
            self.store._authorize(session,scope_id,'read')
            sql='''FROM assertions a JOIN assertion_revisions r ON r.assertion_id=a.id AND r.revision=a.current_revision
              LEFT JOIN review_revisions v ON v.assertion_id=a.id AND v.assertion_revision=a.current_revision AND v.revision=(SELECT MAX(x.revision) FROM review_revisions x WHERE x.assertion_id=a.id AND x.assertion_revision=a.current_revision)
              LEFT JOIN acceptances c ON c.assertion_id=a.id WHERE a.scope_id=?'''
            params=[scope_id]
            if query:sql+=" AND instr(lower(json_extract(r.body_json,'$.text')),lower(?))>0";params.append(query)
            if kind!='all':sql+=" AND json_extract(r.body_json,'$.kind')=?";params.append(kind)
            if status!='all':sql+=" AND COALESCE(v.status,'unassessed')=?";params.append(status)
            if min_confidence is not None:sql+=' AND v.confidence>=?';params.append(min_confidence)
            total=self.store.db.execute('SELECT count(*) '+sql,params).fetchone()[0]
            rows=self.store.db.execute('SELECT a.id,a.current_revision,r.body_json,v.status review_status,v.confidence,c.status acceptance_status,c.accepted_revision,c.revision acceptance_revision '+sql+' AND a.id>? ORDER BY a.id LIMIT ?',params+[after,limit+1]).fetchall()
            items=[]
            for row in rows[:limit]:
                record=self.store.get_assertion(session,scope_id,row['id']);body=json.loads(row['body_json']);protected=credential_like(encode(body));preview={'kind':body['kind'],'text':'[凭据规则命中，内容已隐藏]'} if protected else dict(body,text=body['text'][:1000]);review=self.review.get(session,scope_id,row['id'])
                if record.get('content_suppressed'):protected=True;preview=record['body']
                indexed=bool(self.store.db.execute('''SELECT 1 FROM assertion_vectors v JOIN model_configuration_heads h ON h.scope_id=v.scope_id
                    JOIN model_configurations m ON m.scope_id=h.scope_id AND m.revision=h.revision
                    WHERE v.scope_id=? AND v.assertion_id=? AND v.assertion_revision=? AND v.embedding_generation=m.embedding_generation''',(scope_id,row['id'],row['current_revision'])).fetchone())
                items.append(dict(assertion_id=row['id'],revision=row['current_revision'],body=preview,protected_content=protected,text_truncated=len(body['text'])>1000,review=review,evidence_count=len(record['evidence']),held=self._held(scope_id,record),indexed=indexed,acceptance_status=row['acceptance_status'],accepted_revision=row['accepted_revision'],acceptance_revision=row['acceptance_revision'] or 0))
            vectors=self.store.db.execute('SELECT count(*) FROM assertion_vectors WHERE scope_id=?',(scope_id,)).fetchone()[0]
            return {'items':items,'total':total,'next_after':rows[limit-1]['id'] if len(rows)>limit else None,'vectors':vectors,'audit_view':True}

    def detail(self,session,scope_id,*,assertion_id,assertion_revision=None):
        with self.store.transaction():
            record=self.store.get_assertion(session,scope_id,assertion_id,assertion_revision)
            accepted=self.store.db.execute('SELECT accepted_revision,revision,status FROM acceptances WHERE scope_id=? AND assertion_id=?',(scope_id,assertion_id)).fetchone()
            history=[dict(r) for r in self.store.db.execute('SELECT revision,reason,recorded_at FROM assertion_revisions WHERE assertion_id=? ORDER BY revision DESC LIMIT 30',(assertion_id,))]
            evidence=[]
            for ref in record['evidence']:
                head=self.store.db.execute('SELECT system,current_revision FROM sources WHERE id=? AND scope_id=?',(ref['source_id'],scope_id)).fetchone()
                from .source_blocks import blocked
                if blocked(self.store,scope_id,ref['source_id'],ref['source_revision']):
                    evidence.append(dict(ref,system=head['system'],current_revision=head['current_revision'],preview='[来源已停止使用]'));continue
                source=self.store.get_source(session,scope_id,ref['source_id'],ref['source_revision'])
                evidence.append(dict(ref,system=head['system'],current_revision=head['current_revision'],preview=mask_credential_lines(source['content'])[:1200]))
            protected=record.get('content_suppressed',False) or credential_like(encode(record['body']))
            if protected and not record.get('content_suppressed'):record=dict(record,body={'kind':record['body']['kind'],'text':'[凭据规则命中，内容已隐藏]'})
            acceptance_history=[dict(r) for r in self.store.db.execute('SELECT revision,accepted_revision,status,reason,recorded_at FROM acceptance_history WHERE scope_id=? AND assertion_id=? ORDER BY revision DESC LIMIT 30',(scope_id,assertion_id))]
            from .source_blocks import assertion_blocked
            for item in acceptance_history:item['reason']='[来源已停止使用]' if assertion_blocked(self.store,scope_id,assertion_id,item['accepted_revision']) else mask_credential_lines(item['reason'])
            for item in history:item['reason']='[来源已停止使用]' if assertion_blocked(self.store,scope_id,assertion_id,item['revision']) else mask_credential_lines(item['reason'])
            return {'record':record,'protected_content':protected,'review':self.review.get(session,scope_id,assertion_id,assertion_revision=record['revision']),'acceptance':dict(accepted) if accepted else None,'evidence':evidence,'history':history,'acceptance_history':acceptance_history,'held':self._held(scope_id,record)}

    def edit(self,session,scope_id,*,assertion_id,body,evidence_text,expected_assertion_revision,expected_acceptance_revision,layer,reason,operation_id):
        if layer not in ('L2','L3'):fail('INPUT_INVALID','Choose L2 or L3 explicitly.')
        evidence_text=text(evidence_text,'evidence_text',20000);reason=text(reason,'reason',2000)
        if credential_like(encode([body,evidence_text,reason])):fail('CREDENTIAL_CONTENT','Do not put credentials into knowledge.')
        payload=dict(assertion_id=assertion_id,body=body,evidence_text=evidence_text,expected_assertion_revision=expected_assertion_revision,expected_acceptance_revision=expected_acceptance_revision,layer=layer,reason=reason)
        def action():
            current=self.store.get_assertion(session,scope_id,assertion_id)
            if current.get('content_suppressed'):fail('SOURCE_USE_BLOCKED','Do not edit a suppressed display as knowledge')
            if current['current_revision']!=expected_assertion_revision:fail('REVISION_CONFLICT','Knowledge changed; reload the editor.')
            if credential_like(encode(current['body'])):fail('CREDENTIAL_CONTENT','Protected content requires explicit source review; never save a redacted display as knowledge.')
            if self._held(scope_id,current):fail('MIGRATION_REVIEW_REQUIRED','Release the explicit migration hold before editing knowledge.')
            if layer=='L3':
                self.store._authorize(session,scope_id,'accept')
                accepted=self.store.db.execute('SELECT * FROM acceptances WHERE scope_id=? AND assertion_id=?',(scope_id,assertion_id)).fetchone()
                if not accepted or accepted['status']!='accepted' or accepted['accepted_revision']!=current['current_revision'] or accepted['revision']!=expected_acceptance_revision:fail('REVISION_CONFLICT','L3 and L2 revisions differ; review them separately.')
            source=self.store.record_source(session,scope_id,system='user.correction/1',external_id=digest([session.principal_id,operation_id]),content=evidence_text,operation_id='correction-source:'+digest(operation_id))
            revised=self.store.revise_assertion(session,scope_id,assertion_id,body=body,source_id=source['source_id'],source_revision=source['revision'],expected_revision=expected_assertion_revision,reason=reason,operation_id='correction-body:'+digest(operation_id))
            if layer=='L3':self.store.accept(session,scope_id,assertion_id,assertion_revision=revised['revision'],expected_assertion_revision=revised['revision'],expected_acceptance_revision=expected_acceptance_revision,reason=reason,operation_id='correction-accept:'+digest(operation_id))
            return {'assertion_id':assertion_id,'revision':revised['revision'],'layer':layer}
        with self.store.transaction():return self.store._command(session,scope_id,'write',operation_id,'knowledge.edit',payload,action)

    def promote(self,session,scope_id,*,assertion_id,expected_assertion_revision,expected_acceptance_revision,operation_id):
        from .promotion import Promotion
        def action():
            record=self.store.get_assertion(session,scope_id,assertion_id)
            old=self.store.db.execute('SELECT revision FROM acceptances WHERE scope_id=? AND assertion_id=?',(scope_id,assertion_id)).fetchone()
            if record['current_revision']!=expected_assertion_revision or (old[0] if old else 0)!=expected_acceptance_revision:fail('REVISION_CONFLICT','Knowledge or L3 acceptance changed.')
            return Promotion(self.store).apply(session,scope_id,assertion_id)
        return self.store._command(session,scope_id,'accept',operation_id,'knowledge.promote',dict(assertion_id=assertion_id,expected_assertion_revision=expected_assertion_revision,expected_acceptance_revision=expected_acceptance_revision),action)

    def graph(self,session,scope_id,*,include_candidates=True):
        if type(include_candidates) is not bool:fail('INPUT_INVALID','Use an explicit candidate visibility flag.')
        with self.store.transaction():
            self.store._authorize(session,scope_id,'read')
            rows=self.store.db.execute('SELECT e.id,e.type_key,r.name,r.description,e.current_revision FROM entities e JOIN entity_revisions r ON r.entity_id=e.id AND r.revision=e.current_revision WHERE e.scope_id=? ORDER BY e.id LIMIT 10001',(scope_id,)).fetchall()
            nodes=[dict(id=r['id'],name=mask_credential_lines(r['name']) or '[受保护名称]',type=r['type_key'],description=mask_credential_lines(r['description'])[:500],revision=r['current_revision'],tags=sorted(set(['类型:'+r['type_key']]+self.tags_get(session,scope_id,entity_id=r['id'])['tags']))) for r in rows[:10000]];ids={n['id'] for n in nodes}
            eligible={r['assertion_id']:r for r in Retrieval(self.store)._eligible(session,scope_id,'L3',None)}
            assertions=self.store.db.execute('SELECT a.id,a.current_revision,r.body_json,c.status acceptance_status FROM assertions a JOIN assertion_revisions r ON r.assertion_id=a.id AND r.revision=a.current_revision LEFT JOIN acceptances c ON c.assertion_id=a.id AND c.scope_id=a.scope_id WHERE a.scope_id=? ORDER BY a.id LIMIT 20001',(scope_id,)).fetchall();edges=[]
            for row in assertions[:20000]:
                if row['acceptance_status']=='retracted':continue
                from .source_blocks import assertion_blocked
                blocked_current=assertion_blocked(self.store,scope_id,row['id'],row['current_revision'])
                revisions=[]
                if row['id'] in eligible:revisions.append((eligible[row['id']]['revision'],True))
                if include_candidates and not blocked_current and (not revisions or revisions[0][0]!=row['current_revision']):revisions.append((row['current_revision'],False))
                for ver,confirmed in revisions:
                    b=self.store.get_assertion(session,scope_id,row['id'],ver)['body']
                    if credential_like(encode(b)):continue
                    if b.get('subject_id') not in ids or b.get('object_entity_id') not in ids:continue
                    edges.append(dict(id=row['id']+':'+str(ver),assertion_id=row['id'],revision=ver,layer='L3' if confirmed else 'L2',subject=b['subject_id'],target=b['object_entity_id'],predicate=b['predicate'],text=b['text'][:500],status='confirmed' if confirmed else 'candidate'))
            return {'nodes':nodes,'edges':edges,'truncated':len(rows)>10000 or len(assertions)>20000,'candidate_visibility':include_candidates,'accepted_relationships':sum(e['layer']=='L3' for e in edges)}
