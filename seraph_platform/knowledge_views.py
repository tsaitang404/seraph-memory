"""Scoped production L2/L3 inspection and editing, using the existing core IDs.

Tags and personal graph views are separate versioned source aggregates. They
never create knowledge, count as evidence or trigger extraction/promotion.
"""
import json
import hashlib
import math
import unicodedata
from .core import fail,text,revision,digest,encode
from .models import strict_json
from .review import KnowledgeReview
from .retrieval import Retrieval
from .migration_quarantine import source_held
from .privacy import credential_like,mask_credential_lines

TAG_SYSTEM='platform.entity-tags/1'
VIEW_SYSTEM='platform.graph-view/1'


def decode_tags(source):
    try:
        raw=source['content']
        if len(raw.encode())>262144 or hashlib.sha256(raw.encode()).hexdigest()!=source['content_hash']:raise ValueError()
        tags=strict_json(raw)
        # Historical writers cap input at 64 characters before Unicode
        # normalization; compatibility expansion may produce longer tags.
        if (not isinstance(tags,list) or len(tags)>32
            or any(not isinstance(t,str) or not t or len(t)>4096 or unicodedata.normalize('NFD',t)!=unicodedata.normalize('NFD',unicodedata.normalize('NFKC',t).casefold()) for t in tags)
            or tags!=sorted(set(tags)) or credential_like(encode(tags))):raise ValueError()
    except (ValueError,TypeError,KeyError,RecursionError,UnicodeError):fail('IMPORT_INTEGRITY','Stored tags differ from canonical versioned label data; do not assume empty.')
    return tags


def normalize_tag_additions(tags):
    if not isinstance(tags,list) or not 1<=len(tags)<=32:fail('INPUT_INVALID','Append 1 to 32 labels.')
    result=sorted(set(unicodedata.normalize('NFKC',text(tag,'tag',64)).casefold() for tag in tags))
    if credential_like(encode(result)):fail('CREDENTIAL_CONTENT','Labels cannot contain credentials.')
    return result


def plan_tag_append(entity_id,current,proposed):
    equivalent=lambda value:unicodedata.normalize('NFD',unicodedata.normalize('NFKC',value).casefold())
    known={equivalent(value) for value in current['tags']};added=[]
    for value in proposed:
        token=equivalent(value)
        if token not in known:known.add(token);added.append(value)
    result=sorted(current['tags']+added)
    if len(result)>32 or len(encode(result).encode())>262144:fail('INPUT_INVALID','The union exceeds bounded label capacity; no old labels were removed.')
    return dict(entity_id=entity_id,revision=current['revision']+int(bool(added)),tags=result,previous_revision=current['revision'],previous_tags=current['tags'],added_tags=added,changed=bool(added))


class KnowledgeViews:
    def __init__(self,store):self.store=store;self.review=KnowledgeReview(store)

    def _metadata(self,session,scope,system,key):
        self.store._authorize(session,scope,'read')
        row=self.store.db.execute('SELECT id,current_revision FROM sources WHERE scope_id=? AND system=? AND external_id=?',(scope,system,key)).fetchone()
        if not row:return {'revision':0,'value':None}
        value=self.store.get_source(session,scope,row['id'],row['current_revision'])
        return {'revision':row['current_revision'],'value':json.loads(value['content'])}

    def tags_get(self,session,scope_id,*,entity_id,tags_revision=None):
        with self.store.transaction(read_only=True):
            self.store.get_entity(session,scope_id,entity_id)
            if tags_revision is not None:
                revision(tags_revision,zero=True)
                if tags_revision>=2**63:fail('INPUT_INVALID','Use a native tag revision.')
            row=self.store.db.execute('SELECT id,current_revision FROM sources WHERE scope_id=? AND system=? AND external_id=?',(scope_id,TAG_SYSTEM,entity_id)).fetchone()
            if tags_revision==0 or row is None:
                if tags_revision not in (None,0):fail('NOT_FOUND','Tag revision is unavailable.')
                return dict(entity_id=entity_id,revision=0,tags=[])
            selected=row['current_revision'] if tags_revision is None else tags_revision
            source=self.store.get_source(session,scope_id,row['id'],selected)
            return dict(entity_id=entity_id,revision=selected,tags=decode_tags(source))

    def _visible_tag_receipt(self,session,scope,value):
        # A historical append receipt contains labels the retry caller may not
        # have supplied. Retaining the audit must not bypass source stop rules.
        if value['revision']>0:
            actual=self.tags_get(session,scope,entity_id=value['entity_id'],tags_revision=value['revision'])
            if actual['tags']!=value['tags']:fail('IMPORT_INTEGRITY','Tag receipt differs from its native historical version.')
        if value.get('previous_revision',0)>0:
            previous=self.tags_get(session,scope,entity_id=value['entity_id'],tags_revision=value['previous_revision'])
            if previous['tags']!=value['previous_tags']:fail('IMPORT_INTEGRITY','Tag append baseline differs from its historical version.')
        return value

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
        return self._visible_tag_receipt(session,scope_id,self.store._command(session,scope_id,'write',operation_id,'graph.tags_set',payload,action))

    def tags_append(self,session,scope_id,*,entity_id,tags,expected_revision,reason,operation_id):
        revision(expected_revision,zero=True);reason=text(reason,'reason',2000)
        proposed=normalize_tag_additions(tags)
        if credential_like(reason):fail('CREDENTIAL_CONTENT','Label reasons cannot contain credentials.')
        payload=dict(entity_id=entity_id,tags=proposed,expected_revision=expected_revision,reason=reason)
        with self.store.transaction():
            self.store.get_entity(session,scope_id,entity_id)
            def action():
                current=self.tags_get(session,scope_id,entity_id=entity_id)
                if current['revision']!=expected_revision:fail('REVISION_CONFLICT','Labels changed; read their independent current revision.')
                result=plan_tag_append(entity_id,current,proposed)
                if result['changed']:
                    source=self.store.record_source(session,scope_id,system=TAG_SYSTEM,external_id=entity_id,content=encode(result['tags']),expected_revision=current['revision'],operation_id='tag-append-source:'+digest(operation_id))
                    if source['revision']!=result['revision']:fail('IMPORT_INTEGRITY','Label source revision differs from its native append plan.')
                return result
            return self._visible_tag_receipt(session,scope_id,self.store._command(session,scope_id,'write',operation_id,'graph.tags_append',payload,action))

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
        if not isinstance(document,dict) or set(document)!={'version','layout','regions','positions','viewport'} or type(document['version']) is not int or document['version']!=1 or document['layout'] not in ('auto','manual'):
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

    def _endpoint_dependencies(self,session,scope,record,protected):
        if protected:return None
        from .endpoint_review_dependencies import check
        return dict(schema='seraph.endpoint-review-dependencies/1',assertion_id=record['assertion_id'],assertion_revision=record['revision'],
            **check(self.store,session,scope,record['assertion_id'],record['revision']))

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
                items.append(dict(assertion_id=row['id'],revision=row['current_revision'],body=preview,protected_content=protected,text_truncated=len(body['text'])>1000,review=review,evidence_count=len(record['evidence']),held=self._held(scope_id,record),indexed=indexed,acceptance_status=row['acceptance_status'],accepted_revision=row['accepted_revision'],acceptance_revision=row['acceptance_revision'] or 0,endpoint_dependencies=self._endpoint_dependencies(session,scope_id,record,protected)))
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
            from .assertion_interpretation import AssertionInterpretation
            interpretation = None if protected else AssertionInterpretation(self.store)._read(session,scope_id,assertion_id,record['revision'])
            from .interpretation_decision import inspect as inspect_endpoint_review
            endpoint_review=None if protected else inspect_endpoint_review(self.store,session,scope_id,assertion_id,record['revision'])
            return {'identity_interpretation':interpretation,'endpoint_review':endpoint_review,
                'endpoint_dependencies':self._endpoint_dependencies(session,scope_id,record,protected),'record':record,'protected_content':protected,'review':self.review.get(session,scope_id,assertion_id,assertion_revision=record['revision']),'acceptance':dict(accepted) if accepted else None,'evidence':evidence,'history':history,'acceptance_history':acceptance_history,'held':self._held(scope_id,record)}

    def edit(self,session,scope_id,*,assertion_id,body,evidence_text,expected_assertion_revision,expected_acceptance_revision,layer,reason,operation_id,expected_entity_ids=None):
        if layer not in ('L2','L3'):fail('INPUT_INVALID','Choose L2 or L3 explicitly.')
        evidence_text=text(evidence_text,'evidence_text',20000);reason=text(reason,'reason',2000)
        if credential_like(encode([body,evidence_text,reason])):fail('CREDENTIAL_CONTENT','Do not put credentials into knowledge.')
        payload=dict(assertion_id=assertion_id,body=body,evidence_text=evidence_text,expected_assertion_revision=expected_assertion_revision,expected_acceptance_revision=expected_acceptance_revision,layer=layer,reason=reason)
        if expected_entity_ids is not None:
            if not isinstance(body,dict):fail('INPUT_INVALID','Use an assertion body object.')
            endpoints={key for key in ('subject_id','object_entity_id') if key in body}
            if not isinstance(expected_entity_ids,dict) or set(expected_entity_ids)!=endpoints or any(not isinstance(v,str) or not v for v in expected_entity_ids.values()):fail('INPUT_INVALID','Supply exact expected canonical endpoint IDs.')
            payload['expected_entity_ids']=expected_entity_ids
        def action():
            current=self.store.get_assertion(session,scope_id,assertion_id)
            if current.get('content_suppressed'):fail('SOURCE_USE_BLOCKED','Do not edit a suppressed display as knowledge')
            if current['current_revision']!=expected_assertion_revision:fail('REVISION_CONFLICT','Knowledge changed; reload the editor.')
            if expected_entity_ids is not None:
                from .interpretation_revision import prepare
                prepared=prepare(self.store,session,scope_id,assertion_id,current['revision'],body)
                for field,expected in expected_entity_ids.items():
                    if prepared.identity_body.get(field)!=expected:fail('REVISION_CONFLICT','Effective entity identity changed; reopen before saving.')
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
            # Display canonical nodes while retaining exact assertion endpoints below.
            from .entity_redirects import EntityRedirects
            resolver=EntityRedirects(self.store);canonical={};node_rows={};aliases={}
            has_redirects=self.store.db.execute("SELECT 1 FROM entity_redirect_heads WHERE scope_id=? LIMIT 1",(scope_id,)).fetchone() is not None
            for row in rows[:10000]:
                key=resolver._resolve_in_snapshot(scope_id,row['id'])['canonical_id'] if has_redirects else row['id']
                canonical[row['id']]=key
                if key!=row['id']:aliases.setdefault(key,[]).append(row['id'])
                if key not in node_rows:
                    if key==row['id']:node_rows[key]=row
                    else:
                        target=self.store.get_entity(session,scope_id,key)
                        node_rows[key]=dict(id=key,type_key=target['type_key'],name=target['name'],description=target['description'],current_revision=target['current_revision'])
            nodes=[dict(id=r['id'],name=mask_credential_lines(r['name']) or '[受保护名称]',type=r['type_key'],description=mask_credential_lines(r['description'])[:500],revision=r['current_revision'],tags=sorted(set(['类型:'+r['type_key']]+self.tags_get(session,scope_id,entity_id=r['id'])['tags']))) for _,r in sorted(node_rows.items())];ids={n['id'] for n in nodes}
            for node in nodes:
                if node['id'] in aliases:node['alias_entity_ids']=sorted(aliases[node['id']])
            pinned_nodes={};nodes_by_id={n['id']:n for n in nodes};interpretation_truncated=False
            def retain_node(key):
                nonlocal interpretation_truncated
                if key not in ids:
                    if len(nodes)>=10000:
                        interpretation_truncated=True;return False
                    entity=self.store.get_entity(session,scope_id,key)
                    nodes.append(dict(id=key,name=mask_credential_lines(entity['name']) or '[受保护名称]',type=entity['type_key'],
                        description=mask_credential_lines(entity['description'])[:500],revision=entity['current_revision'],
                        tags=sorted(set(['类型:'+entity['type_key']]+self.tags_get(session,scope_id,entity_id=key)['tags']))))
                    ids.add(key)
                    nodes_by_id[key]=nodes[-1]
                if key not in pinned_nodes:
                    node=nodes_by_id[key]
                    node['has_revision_bound_references']=True
                    live=canonical.get(key)
                    if live is None:live=resolver._resolve_in_snapshot(scope_id,key)['canonical_id']
                    if live!=key:node['current_canonical_id']=live
                    pinned_nodes[key]=node
                return True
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
                    record=self.store.get_assertion(session,scope_id,row['id'],ver);b=record['body']
                    if credential_like(encode(b)):continue
                    original_subject=b.get('subject_id');original_target=b.get('object_entity_id')
                    subject=canonical.get(original_subject,original_subject);target=canonical.get(original_target,original_target)
                    meaning=None
                    if self.store.db.execute('SELECT 1 FROM assertion_interpretations WHERE scope_id=? AND assertion_id=? AND assertion_revision=? LIMIT 1',
                            (scope_id,row['id'],ver)).fetchone():
                        from .assertion_interpretation import AssertionInterpretation
                        meaning=AssertionInterpretation(self.store)._read(session,scope_id,row['id'],ver)
                        for field in ('subject_id','object_entity_id'):
                            endpoint=meaning['endpoints'].get(field)
                            if endpoint and endpoint['pinned']:
                                key=endpoint['interpreted_entity_id']
                                retain_node(key)
                                if field=='subject_id':subject=key
                                else:target=key
                    if subject not in ids or target not in ids:continue
                    edge=dict(id=row['id']+':'+str(ver),assertion_id=row['id'],revision=ver,layer='L3' if confirmed else 'L2',subject=subject,target=target,predicate=b['predicate'],text=b['text'][:500],status='confirmed' if confirmed else 'candidate',
                        endpoint_dependencies=self._endpoint_dependencies(session,scope_id,record,False))
                    if (subject,target)!=(original_subject,original_target):
                        edge.update(original_subject=original_subject,original_target=original_target,endpoint_projection='canonical-id/1',confirmation_scope='original_assertion_revision',identity_verification_transferred=False,canonical_self_relation=subject==target and original_subject!=original_target)
                    if meaning:
                        edge.update(identity_interpretation=meaning,endpoint_projection='revision-bound/1',
                            confirmation_scope='original_assertion_revision',identity_verification_transferred=False)
                    edges.append(edge)
            # A retained endpoint can be a separately displayed historical ID.
            # Do not also advertise that same displayed ID as a hidden alias;
            # consumers otherwise see two incompatible node owners.
            for node in nodes:
                if node.get('alias_entity_ids'):
                    displayed=[key for key in node['alias_entity_ids'] if key in ids]
                    if displayed:
                        node['displayed_alias_entity_ids']=displayed
                        node['alias_entity_ids']=[key for key in node['alias_entity_ids'] if key not in ids]
            return {'nodes':nodes,'edges':edges,'truncated':len(rows)>10000 or len(assertions)>20000 or interpretation_truncated,'candidate_visibility':include_candidates,'accepted_relationships':sum(e['layer']=='L3' for e in edges)}
