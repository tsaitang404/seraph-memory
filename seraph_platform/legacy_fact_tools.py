"""Scoped legacy fact reads, additive writes and auditable logical withdrawals."""
import json
import math
from .core import fail,text,revision,digest
from .legacy_access import LegacyAccess
from .retrieval import Retrieval,normalized
from .privacy import credential_like
from .review import KnowledgeReview
from .trust import EvidenceTrust


class LegacyFactTools:
    def __init__(self,store):self.store=store

    def _withdrawn(self,scope,instance,fact_id):
        return self.store.db.execute('SELECT 1 FROM legacy_fact_withdrawals WHERE scope_id=? AND instance_id=? AND fact_id=?',(scope,instance,fact_id)).fetchone() is not None

    def _records(self,session,scope,batch,instance):
        for item in self.store.db.execute("SELECT legacy_id,record_json FROM import_items WHERE batch_id=? AND kind='fact' AND status='imported' ORDER BY ordinal",(batch['id'],)).fetchall():
            if self._withdrawn(scope,instance,item['legacy_id']):continue
            refs=self.store.db.execute("SELECT assertion_id,part FROM legacy_refs WHERE batch_id=? AND kind='fact' AND legacy_id=? ORDER BY part",(batch['id'],item['legacy_id'])).fetchall()
            yield (item['legacy_id'],*self._edited_record(session,scope,instance,item['legacy_id'],json.loads(item['record_json']),refs,True))
        for item in self.store.db.execute('SELECT * FROM legacy_tool_facts WHERE scope_id=? AND instance_id=? ORDER BY fact_id',(scope,instance)).fetchall():
            if self._withdrawn(scope,instance,item['fact_id']):continue
            raw=json.loads(item['metadata_json'])
            raw['content']=self.store.get_source(session,scope,item['source_id'],1)['content']
            if digest(raw['content'])!=item['content_hash']:fail('MAPPING_INTEGRITY','Legacy source content differs from its alias.')
            refs=self.store.db.execute('SELECT assertion_id,part FROM legacy_tool_fact_parts WHERE scope_id=? AND instance_id=? AND fact_id=? ORDER BY part',
                (scope,instance,item['fact_id'])).fetchall()
            yield (str(item['fact_id']),*self._edited_record(session,scope,instance,item['fact_id'],raw,refs,False))

    def _edited_record(self,session,scope,instance,fact_id,raw,refs,historical):
        edit=self.store.db.execute('SELECT * FROM legacy_fact_edits WHERE scope_id=? AND instance_id=? AND fact_id=? ORDER BY revision DESC LIMIT 1',
            (scope,instance,fact_id)).fetchone()
        if not edit:return raw,refs,historical
        raw=json.loads(edit['metadata_json'])
        source=self.store.get_source(session,scope,edit['source_id'],1)
        system=self.store.db.execute('SELECT system FROM sources WHERE id=? AND scope_id=?',(edit['source_id'],scope)).fetchone()[0]
        expected=json.loads(source['content']).get('content') if system=='legacy.record/1' else source['content']
        if expected!=raw['content']:fail('MAPPING_INTEGRITY','Edited fact differs from its source.')
        refs=self.store.db.execute('SELECT assertion_id,part FROM legacy_fact_edit_parts WHERE scope_id=? AND instance_id=? AND fact_id=? AND revision=? ORDER BY part',
            (scope,instance,fact_id,edit['revision'])).fetchall()
        return raw,refs,bool(edit['historical'])

    @staticmethod
    def _content(raw,refs,rows):
        original=raw.get('content')
        if not isinstance(original,str):fail('MAPPING_INTEGRITY','Original fact text is unavailable.')
        chunks=[original[start:start+16000] for start in range(0,len(original),16000)]
        if {ref['part'] for ref in refs}!={i for i,chunk in enumerate(chunks) if chunk.strip()}:
            fail('MAPPING_INTEGRITY','Legacy chunk boundaries differ from original evidence.')
        unchanged=all(row['body']['text']==chunks[ref['part']].strip() for ref,row in zip(refs,rows))
        if len(chunks)>1 and not unchanged:
            fail('LEGACY_CHUNK_EDIT_NEEDS_REVIEW','A segmented fact was edited; do not guess its original boundaries.')
        return original if unchanged else rows[0]['body']['text']

    def add(self,session,scope_id,*,instance_id,content,operation_id,category='general',tags='',title=''):
        instance_id=text(instance_id,'instance_id');content=text(content,'content',200000)
        if (len(content.encode())>200000 or category not in ('user_pref','project','tool','general')
                or not isinstance(tags,str) or len(tags)>2000 or not isinstance(title,str) or len(title)>500):
            fail('INPUT_INVALID','Use bounded content, category, tags and title.')
        if credential_like(json.dumps([content,tags,title],ensure_ascii=False)):
            fail('CREDENTIAL_CONTENT','Do not store credentials as legacy facts.')
        title=title.strip() or content[:40]
        payload=dict(instance_id=instance_id,content=content,category=category,tags=tags,title=title)
        def apply():
            batch=LegacyAccess(self.store)._batch(session,scope_id,instance_id)
            def result(fact_id,status,refs):
                eligible={row['assertion_id'] for row in Retrieval(self.store)._eligible(session,scope_id,'L2',None)}
                return {'fact_id':fact_id,'status':status,'promoted':False,
                    'retrieval_eligible_at_write':bool(refs) and all(ref['assertion_id'] in eligible for ref in refs),
                    'fresh_read_required':True}
            reserved=[row[0] for row in self.store.db.execute("SELECT DISTINCT legacy_id FROM import_items WHERE batch_id=? AND kind='fact'",(batch['id'],))]
            reserved += [str(row[0]) for row in self.store.db.execute('SELECT fact_id FROM legacy_tool_facts WHERE scope_id=? AND instance_id=?',(scope_id,instance_id))]
            if any(not key.isascii() or not key.isdecimal() or len(key)>19 or str(int(key))!=key for key in reserved):
                fail('LEGACY_ID_UNREPRESENTABLE','This instance cannot use the integer legacy-tool namespace.')
            # Reserve dangling historical references too. Allocating their
            # integer later must never appear to repair a deleted fact.
            for item in self.store.db.execute('SELECT kind,record_json FROM import_items WHERE batch_id=?',(batch['id'],)):
                raw=json.loads(item['record_json']);references=[]
                if item['kind'] in ('fact_entity','note_map','relation'):references.append(raw.get('fact_id'))
                if item['kind']=='note':
                    attributes=raw.get('attributes',[])
                    if not isinstance(attributes,list) or any(not isinstance(attr,dict) for attr in attributes):
                        fail('LEGACY_REFERENCE_REVIEW_REQUIRED','Resolve malformed historical note attributes before allocating IDs.')
                    references.extend(attr.get('value') for attr in attributes
                        if attr.get('type')=='label' and attr.get('name') in ('factId','syncKey','entityId'))
                for value in references:
                    if type(value) not in (str,int):continue
                    key=str(value).strip()
                    if key.isascii() and key.isdecimal() and len(key)<=19 and int(key)<=9223372036854775807:
                        reserved.append(str(int(key)))
            for key,raw,refs,_ in self._records(session,scope_id,batch,instance_id):
                if refs:
                    rows=[self.store.get_assertion(session,scope_id,ref['assertion_id']) for ref in refs]
                    if self._content(raw,refs,rows)==content:
                        return result(int(key),'existing',refs)
            next_id=max([0,*(int(key) for key in reserved)])+1
            if next_id>9223372036854775807:fail('LEGACY_ID_EXHAUSTED','Legacy integer IDs are exhausted.')
            source=self.store.record_source(session,scope_id,system='memory.l1/1',
                external_id='legacy-tool:'+digest([instance_id,next_id]),content=content,
                operation_id='legacy-add-source:'+digest(operation_id))
            metadata={'title':title,'tags':tags,'category':category,'trust_score':None}
            self.store.db.execute('INSERT INTO legacy_tool_facts VALUES (?,?,?,?,?,?,?,?,?)',
                (scope_id,instance_id,next_id,source['source_id'],json.dumps(metadata),digest(content),session.principal_id,operation_id,self.store.clock()))
            for part,start in enumerate(range(0,len(content),16000)):
                chunk=content[start:start+16000]
                if not chunk.strip():continue
                assertion=self.store.create_assertion(session,scope_id,body={'text':chunk},source_id=source['source_id'],
                    source_revision=1,operation_id='legacy-add-part:'+digest([operation_id,part]))
                self.store.db.execute('INSERT INTO legacy_tool_fact_parts VALUES (?,?,?,?,?)',(scope_id,instance_id,next_id,part,assertion['assertion_id']))
            refs=self.store.db.execute('SELECT assertion_id FROM legacy_tool_fact_parts WHERE scope_id=? AND instance_id=? AND fact_id=?',
                (scope_id,instance_id,next_id)).fetchall()
            return result(next_id,'added',refs)
        return self.store._command(session,scope_id,'write',operation_id,'legacy.fact_add',payload,apply)

    def _origins(self,scope,instance_id,fact_id,batch):
        source=self.store.db.execute('SELECT source_id FROM legacy_tool_facts WHERE scope_id=? AND instance_id=? AND fact_id=?',
            (scope,instance_id,fact_id)).fetchone()
        if source:source_id=source[0]
        else:
            from .importer import checksum
            source=self.store.db.execute("SELECT id FROM sources WHERE scope_id=? AND system='legacy.record/1' AND external_id=?",
                (scope,checksum([instance_id,'fact',str(fact_id)]))).fetchone()
            if not source:fail('MAPPING_INTEGRITY','Original fact source is unavailable.')
            source_id=source[0]
        current=self.store.db.execute('SELECT current_revision FROM sources WHERE scope_id=? AND id=?',(scope,source_id)).fetchone()
        if current[0]!=1:fail('REVISION_CONFLICT','Original source changed; review it before withdrawal.')
        origins={source_id}
        from .importer import checksum,legacy_id
        for item in self.store.db.execute("SELECT legacy_id,record_json FROM import_items WHERE batch_id=? AND kind='relation' AND status='imported'",(batch['id'],)).fetchall():
            raw=json.loads(item['record_json'])
            if raw.get('fact_id') in (None,0,'0') or legacy_id(raw['fact_id'])!=str(fact_id):continue
            origin=self.store.db.execute("SELECT id,current_revision FROM sources WHERE scope_id=? AND system='legacy.record/1' AND external_id=?",
                (scope,checksum([instance_id,'relation',item['legacy_id']]))).fetchone()
            if not origin:fail('MAPPING_INTEGRITY','Dependent relation source is unavailable.')
            if origin['current_revision']!=1:fail('REVISION_CONFLICT','Dependent relation source changed; review before withdrawal.')
            origins.add(origin['id'])
        for row in self.store.db.execute('SELECT e.source_id,s.current_revision FROM legacy_fact_edits e JOIN sources s ON s.id=e.source_id AND s.scope_id=e.scope_id WHERE e.scope_id=? AND e.instance_id=? AND e.fact_id=?',(scope,instance_id,fact_id)):
            if row['current_revision']!=1:fail('REVISION_CONFLICT','An edited source changed outside its alias history.')
            origins.add(row['source_id'])
        return source_id,origins

    def _hold_invalid(self,session,scope_id,origins,operation_id):
        trust=EvidenceTrust(self.store);groups={}
        # Consider all revisions, including accepted historical revisions and
        # claims derived through archives. Never retract an independently
        # supported assertion just because one alias was removed.
        for evidence in self.store.db.execute("""SELECT e.*,s.current_revision FROM active_assertion_evidence e JOIN sources s ON s.id=e.source_id AND s.scope_id=e.scope_id WHERE e.scope_id=?""",(scope_id,)).fetchall():
            lineage=trust.lineage(scope_id,evidence['source_id'],evidence['source_revision'])
            state=groups.setdefault((evidence['assertion_id'],evidence['assertion_revision']),[False,False])
            state[0]=state[0] or bool(origins & lineage['visited'])
            state[1]=state[1] or Retrieval(self.store)._source_eligible(scope_id,evidence['source_id'],evidence['source_revision'],evidence['current_revision'],trust)
        held=0;review=KnowledgeReview(self.store)
        for (assertion,version),(affected,has_evidence) in sorted(groups.items()):
            if not affected or has_evidence:continue
            prior=self.store.db.execute('SELECT status FROM review_revisions WHERE scope_id=? AND assertion_id=? AND assertion_revision=? ORDER BY revision DESC LIMIT 1',
                (scope_id,assertion,version)).fetchone()
            if prior and prior[0] in ('needs_review','rejected'):continue
            review._write(session,scope_id,assertion,version,'needs_review',None,
                'Legacy fact source withdrawn; no remaining valid evidence.',[],operation_id)
            held+=1
        return held

    def update(self,session,scope_id,*,instance_id,fact_id,expected_revisions,operation_id,
               expected_fact_revision=1,content=None,tags=None,category=None):
        instance_id=text(instance_id,'instance_id');revision(expected_fact_revision)
        if type(fact_id) is not int or not 0<=fact_id<=9223372036854775807:
            fail('INPUT_INVALID','Use one existing integer fact ID.')
        if (not isinstance(expected_revisions,dict) or not 1<=len(expected_revisions)<=1000
                or any(not isinstance(key,str) or len(key)!=36 for key in expected_revisions)):
            fail('INPUT_INVALID','Supply the complete native revisions returned by a fresh read.')
        expected_revisions={key:revision(value) for key,value in expected_revisions.items()}
        if content is not None:
            content=text(content,'content',200000)
            if len(content.encode())>200000:fail('INPUT_INVALID','Content exceeds 200 KB.')
        if tags is not None and (not isinstance(tags,str) or len(tags)>2000):fail('INPUT_INVALID','Use bounded text tags.')
        if category is not None and category not in ('user_pref','project','tool','general'):fail('INPUT_INVALID','Unknown category.')
        if content is None and tags is None and category is None:fail('INPUT_INVALID','Supply content, tags or category; confidence changes use review tools.')
        if credential_like(json.dumps([content,tags,category],ensure_ascii=False)):fail('CREDENTIAL_CONTENT','Do not store credentials as facts.')
        payload=dict(instance_id=instance_id,fact_id=fact_id,expected_revisions=expected_revisions,
            expected_fact_revision=expected_fact_revision,content=content,tags=tags,category=category)
        def apply():
            batch=LegacyAccess(self.store)._batch(session,scope_id,instance_id)
            if self._withdrawn(scope_id,instance_id,fact_id):fail('LEGACY_FACT_WITHDRAWN','Withdrawn identities cannot be edited.')
            resolved=LegacyAccess(self.store).resolve(session,scope_id,instance_id=instance_id,kind='fact',legacy_id=str(fact_id))
            actual={item['id']:item['revision'] for item in resolved['targets'] if item['kind']=='assertion'}
            if resolved['fact_revision']!=expected_fact_revision or actual!=expected_revisions:
                fail('REVISION_CONFLICT','The fact, metadata or one of its native parts changed.')
            records=list(self._records(session,scope_id,batch,instance_id))
            found=[item for item in records if item[0]==str(fact_id)]
            if len(found)!=1:fail('MAPPING_INTEGRITY','Fact mapping is missing or ambiguous.')
            _,raw,refs,historical=found[0]
            old_content=self._content(raw,refs,[self.store.get_assertion(session,scope_id,ref['assertion_id']) for ref in refs])
            if old_content!=raw['content']:fail('LEGACY_NATIVE_EDIT_REQUIRES_REVIEW','Native content changed independently; reconcile the alias before editing.')
            new_content=old_content if content is None else content
            changed=new_content!=old_content
            metadata={key:raw.get(key) for key in ('category','trust_score')}
            metadata.update(title=raw.get('title',''),tags=raw.get('tags',''))
            metadata['content']=new_content
            if tags is not None:metadata['tags']=tags
            if category is not None:metadata['category']=category
            if not changed and all(metadata.get(key)==raw.get(key) for key in ('tags','category')):
                return {'fact_id':fact_id,'updated':True,'changed':False,'fact_revision':expected_fact_revision,'fresh_read_required':True}
            if changed:
                for key,other,other_refs,_ in records:
                    if key==str(fact_id):continue
                    rows=[self.store.get_assertion(session,scope_id,ref['assertion_id']) for ref in other_refs]
                    if self._content(other,other_refs,rows)==new_content:
                        fail('LEGACY_DUPLICATE_REQUIRES_REVIEW','Another legacy fact already has this complete content; do not merge identities implicitly.')
                metadata['trust_score']=None;historical=False
            base_source,origins=self._origins(scope_id,instance_id,fact_id,batch)
            previous=self.store.db.execute('SELECT source_id FROM legacy_fact_edits WHERE scope_id=? AND instance_id=? AND fact_id=? ORDER BY revision DESC LIMIT 1',
                (scope_id,instance_id,fact_id)).fetchone()
            source_id=previous[0] if previous else base_source
            new_revision=expected_fact_revision+1
            if changed:
                source_id=self.store.record_source(session,scope_id,system='memory.l1/1',
                    external_id='legacy-edit:'+digest([instance_id,fact_id,new_revision]),content=new_content,
                    operation_id='legacy-edit-source:'+digest(operation_id))['source_id']
            self.store.db.execute('INSERT INTO legacy_fact_edits VALUES (?,?,?,?,?,?,?,?,?,?)',
                (scope_id,instance_id,fact_id,new_revision,source_id,json.dumps(metadata,ensure_ascii=False),int(historical),
                    session.principal_id,operation_id,self.store.clock()))
            held=0
            if changed:
                for origin in sorted(origins):
                    prior=self.store.db.execute('SELECT instance_id,fact_id FROM legacy_fact_superseded_sources WHERE scope_id=? AND source_id=?',(scope_id,origin)).fetchone()
                    if prior:
                        if (prior['instance_id'],prior['fact_id'])!=(instance_id,fact_id):fail('MAPPING_INTEGRITY','Superseded source belongs to a different alias.')
                        continue
                    self.store.db.execute('INSERT INTO legacy_fact_superseded_sources VALUES (?,?,?,?,?)',
                        (scope_id,origin,instance_id,fact_id,new_revision))
                held=self._hold_invalid(session,scope_id,origins,operation_id)
                refs=[]
                for part,start in enumerate(range(0,len(new_content),16000)):
                    chunk=new_content[start:start+16000]
                    if not chunk.strip():continue
                    candidate=self.store.create_assertion(session,scope_id,body={'text':chunk},source_id=source_id,source_revision=1,
                        operation_id='legacy-edit-part:'+digest([operation_id,part]))
                    refs.append({'part':part,'assertion_id':candidate['assertion_id']})
            for ref in refs:
                self.store.db.execute('INSERT INTO legacy_fact_edit_parts VALUES (?,?,?,?,?,?)',
                    (scope_id,instance_id,fact_id,new_revision,ref['part'],ref['assertion_id']))
            eligible={item['assertion_id'] for item in Retrieval(self.store)._eligible(session,scope_id,'L2',None)}
            self.store._event(scope_id,'legacy_fact',digest([instance_id,fact_id]),new_revision,'legacy.fact_updated',operation_id)
            return {'fact_id':fact_id,'updated':True,'changed':True,'fact_revision':new_revision,'content_changed':changed,
                'retrieval_eligible_at_write':bool(refs) and all(ref['assertion_id'] in eligible for ref in refs),
                'fresh_read_required':True,'promoted':False,'held_revisions':held,'historical_trust_modified':False,'trust_score_reset':changed}
        return self.store._command(session,scope_id,'write',operation_id,'legacy.fact_update',payload,apply)

    def remove(self,session,scope_id,*,instance_id,fact_id,expected_revisions,operation_id,reason,expected_fact_revision=1):
        revision(expected_fact_revision)
        instance_id=text(instance_id,'instance_id');reason=text(reason,'reason',2000)
        if credential_like(reason):fail('CREDENTIAL_CONTENT','Do not put credentials in withdrawal reasons.')
        if type(fact_id) is not int or not 0<=fact_id<=9223372036854775807:
            fail('INPUT_INVALID','Use one existing integer fact ID.')
        if (not isinstance(expected_revisions,dict) or not 1<=len(expected_revisions)<=1000
                or any(not isinstance(key,str) or len(key)!=36 for key in expected_revisions)):
            fail('INPUT_INVALID','Supply all native revisions returned by the read operation.')
        expected_revisions={key:revision(value) for key,value in expected_revisions.items()}
        payload=dict(instance_id=instance_id,fact_id=fact_id,expected_revisions=expected_revisions,reason=reason,expected_fact_revision=expected_fact_revision)
        def apply():
            batch=LegacyAccess(self.store)._batch(session,scope_id,instance_id)
            if self._withdrawn(scope_id,instance_id,fact_id):
                return {'fact_id':fact_id,'removed':False,'withdrawn':True,'history_preserved':True}
            resolved=LegacyAccess(self.store).resolve(session,scope_id,instance_id=instance_id,kind='fact',legacy_id=str(fact_id))
            actual={target['id']:target['revision'] for target in resolved['targets'] if target['kind']=='assertion'}
            if not actual or actual!=expected_revisions or resolved['fact_revision']!=expected_fact_revision:fail('REVISION_CONFLICT','Fact changed after it was read.')
            source_id,origins=self._origins(scope_id,instance_id,fact_id,batch)
            self.store.db.execute('INSERT INTO legacy_fact_withdrawals VALUES (?,?,?,?,?,?,?,?)',
                (scope_id,instance_id,fact_id,source_id,reason,session.principal_id,operation_id,self.store.clock()))
            for origin in sorted(origins):
                self.store.db.execute('INSERT INTO legacy_fact_withdrawal_sources VALUES (?,?,?,?)',(scope_id,instance_id,fact_id,origin))
            held=self._hold_invalid(session,scope_id,origins,operation_id)
            self.store._event(scope_id,'source',source_id,1,'legacy.fact_withdrawn',operation_id)
            return {'fact_id':fact_id,'removed':True,'withdrawn':True,'history_preserved':True,'held_revisions':held}
        return self.store._command(session,scope_id,'write',operation_id,'legacy.fact_remove',payload,apply)

    def feedback(self,session,scope_id,*,instance_id,fact_id,action,expected_revisions,operation_id,expected_fact_revision=1):
        revision(expected_fact_revision)
        instance_id=text(instance_id,'instance_id')
        if type(fact_id) is not int or not 0<=fact_id<=9223372036854775807 or action not in ('helpful','unhelpful'):
            fail('INPUT_INVALID','Use an imported integer fact ID and helpful/unhelpful feedback.')
        if (not isinstance(expected_revisions,dict) or not 1<=len(expected_revisions)<=1000
                or any(not isinstance(key,str) or len(key)!=36 for key in expected_revisions)):
            fail('INPUT_INVALID','Supply all native revisions returned by the read operation.')
        expected_revisions={key:revision(value) for key,value in expected_revisions.items()}
        payload=dict(instance_id=instance_id,fact_id=fact_id,action=action,expected_revisions=expected_revisions,expected_fact_revision=expected_fact_revision)
        def apply():
            self.store._authorize(session,scope_id,'read')
            if self._withdrawn(scope_id,instance_id,fact_id):fail('LEGACY_FACT_WITHDRAWN','This fact is withdrawn; its identity is historical only.')
            resolved=LegacyAccess(self.store).resolve(session,scope_id,instance_id=instance_id,kind='fact',legacy_id=str(fact_id))
            actual={target['id']:target['revision'] for target in resolved['targets'] if target['kind']=='assertion'}
            if not actual or actual!=expected_revisions or resolved['fact_revision']!=expected_fact_revision:
                fail('REVISION_CONFLICT','The fact or one of its parts changed after it was read.')
            feedback=[]
            for assertion,version in sorted(actual.items()):
                result=KnowledgeReview(self.store).feedback(session,scope_id,assertion,assertion_revision=version,
                    kind='helpful' if action=='helpful' else 'uncertain',
                    reason='Legacy feedback on the exact previously read fact revision.',
                    operation_id='legacy-feedback-part:'+digest([operation_id,assertion]))
                feedback.append(result)
            return {'fact_id':fact_id,'action':action,'results':feedback,
                'confidence_increased':False,'historical_trust_modified':False,'review_required':action=='unhelpful'}
        return self.store._command(session,scope_id,'write',operation_id,'legacy.fact_feedback',payload,apply)

    def read(self,session,scope_id,*,instance_id,action,query=None,entity=None,entities=None,
             category=None,min_trust=None,limit=10):
        instance_id=text(instance_id,'instance_id')
        if action not in ('search','list','probe','related','reason','contradict') or type(limit) is not int or not 1<=limit<=100:
            fail('INPUT_INVALID','Supported legacy read actions: search/list/probe/related/reason/contradict; limit 1–100.')
        if category is not None and category not in ('user_pref','project','tool','general'):
            fail('INPUT_INVALID','Unknown legacy category.')
        if min_trust is not None and (type(min_trust) not in (int,float) or not math.isfinite(min_trust) or not 0<=min_trust<=1):
            fail('INPUT_INVALID','Historical trust filter must be finite and between zero and one.')
        if (action=='search' and (not isinstance(query,str) or not query.strip() or len(query)>500)
                or action!='search' and query is not None):
            fail('INPUT_INVALID','Only search takes a nonempty bounded query.')
        wanted=[]
        if action in ('probe','related'):
            if not isinstance(entity,str) or not entity.strip() or len(entity)>500 or entities is not None:
                fail('INPUT_INVALID','Probe/related requires one exact entity name.')
            wanted=[entity]
        elif action=='reason':
            if (not isinstance(entities,list) or not 1<=len(entities)<=20 or entity is not None
                    or any(not isinstance(value,str) or not value.strip() or len(value)>500 for value in entities)):
                fail('INPUT_INVALID','Reason requires 1–20 exact entity names.')
            wanted=entities
        elif entity is not None or entities is not None:fail('INPUT_INVALID','Entity selection is action-specific.')
        if action=='contradict' and min_trust is not None:
            fail('INPUT_INVALID','Contradict does not accept a historical trust filter.')
        # Keep eligibility, fact assembly and ranking in one snapshot without
        # taking the WAL writer lock for the duration of a legacy scan.
        with self.store.transaction(read_only=True):
            batch=LegacyAccess(self.store)._batch(session,scope_id,instance_id)
            if action=='contradict':
                # The captured target has no HRR values. Preserve the old empty
                # outcome, but make missing analysis explicit. Never substitute
                # lexical/structural heuristics or treat missing vectors as proof.
                archived=0
                for item in self.store.db.execute("SELECT record_json FROM import_items WHERE batch_id=? AND kind='fact' AND status='imported'",(batch['id'],)):
                    raw=json.loads(item['record_json']);archived+=1
                    if raw.get('hrr_vector') is not None:
                        fail('LEGACY_HRR_UNSUPPORTED','Archived HRR values require an explicitly validated compatibility implementation; no substitute algorithm was run.')
                return {'results':[],'count':0,'method':'legacy_hrr_unavailable/1',
                    'analysis_performed':False,'reason':'NO_ARCHIVED_HRR_VECTORS',
                    'archived_fact_rows':archived,'archived_hrr_values':0,
                    'semantic_analysis_performed':False,'absence_proves_consistency':False,
                    'new_or_corrected_facts_examined':False,'automatic_changes':False}
            eligible={row['assertion_id']:row for row in Retrieval(self.store)._eligible(session,scope_id,'L2',None)}
            from .entity_redirects import EntityRedirects
            resolver=EntityRedirects(self.store);resolutions={}
            def canonical(key):
                if key not in resolutions:resolutions[key]=resolver._resolve_in_snapshot(scope_id,key)
                return resolutions[key]['canonical_id']
            targets=set();query_ids=set()
            for name in wanted:
                matches=[row['id'] for row in self.store.db.execute('SELECT e.id,r.name FROM entities e JOIN entity_revisions r ON r.entity_id=e.id AND r.revision=e.current_revision WHERE e.scope_id=?',(scope_id,)) if normalized(row['name'])==normalized(name)]
                canonical_matches={canonical(key) for key in matches}
                if len(canonical_matches)!=1:fail('LEGACY_ENTITY_AMBIGUOUS' if matches else 'NOT_FOUND','Use one unambiguous existing entity.')
                query_ids.update(matches);targets.update(canonical_matches)
            adjacent=set(targets)
            if action=='related':
                # Expand exactly one hop from the original target set. Only
                # currently retrievable relations can support traversal; old
                # imported raw rows and withdrawn evidence are not graph edges.
                for row in eligible.values():
                    body=row['body'];left=body.get('subject_id');right=body.get('object_entity_id')
                    if not left or not right or not body.get('predicate'):continue
                    left,right=canonical(left),canonical(right)
                    if left in targets:adjacent.add(right)
                    if right in targets:adjacent.add(left)
            results=[]
            for key,raw,refs,historical in self._records(session,scope_id,batch,instance_id):
                if not key.isascii() or not key.isdecimal() or len(key)>19 or str(int(key))!=key or int(key)>9223372036854775807:
                    fail('LEGACY_ID_UNREPRESENTABLE','This import has non-integer fact identities.')
                if category is not None and raw.get('category')!=category:continue
                trust=raw.get('trust_score')
                if type(trust) not in (int,float) or not math.isfinite(trust) or not 0<=trust<=1:trust=None
                if historical and min_trust is not None and (trust is None or trust<min_trust):continue
                if not refs or any(ref['assertion_id'] not in eligible for ref in refs):continue
                rows=[eligible[ref['assertion_id']] for ref in refs]
                # Native text fields trim edge whitespace. For unchanged parts
                # the immutable full source proves the exact original spaces,
                # including whitespace-only segments without an assertion.
                content=self._content(raw,refs,rows)
                if credential_like(content):continue
                linked={row[0] for row in self.store.db.execute('SELECT entity_id FROM legacy_fact_entity_links WHERE batch_id=? AND assertion_id IN ('+','.join('?' for _ in refs)+')',
                    (batch['id'],*(ref['assertion_id'] for ref in refs)))} if historical else set()
                for row in rows:linked.update(value for key,value in row['body'].items() if key in ('subject_id','object_entity_id'))
                if wanted:linked={canonical(key) for key in linked}
                if action=='related':
                    if not adjacent.intersection(linked):continue
                elif targets and not targets<=linked:continue
                terms=normalized(query).split() if query is not None else []
                haystack=normalized(content)
                if action!='search' and not all(term in haystack for term in terms):continue
                results.append({'fact_id':int(key),'fact_revision':LegacyAccess(self.store).resolve(session,scope_id,instance_id=instance_id,kind='fact',legacy_id=key)['fact_revision'],'content':content,'title':raw.get('title',''),
                    'category':raw.get('category'),'tags':raw.get('tags',''),'trust_score':trust,
                    'legacy_metadata_only':historical,'native_revisions':{row['assertion_id']:row['revision'] for row in rows},
                    'score':sum(haystack.count(term) for term in terms)})
            if action=='search':
                from .legacy_search import rank_records
                selected,total=rank_records(results,query,limit,include_total=True)
            else:
                results.sort(key=lambda row:(-row['score'],row['fact_id']))
                selected=results[:limit];total=len(results)
            from .retrieval_identity import annotate_page,entity_reviews
            for fact in selected:
                rows=[self.store.get_assertion(session,scope_id,key,rev) for key,rev in fact['native_revisions'].items()]
                annotations=annotate_page(self.store,scope_id,rows,session=session)
                reviews=[{'assertion_id':row['assertion_id'],'revision':row['revision'],'entity_resolution':row['entity_resolution']} for row in annotations if row.get('requires_identity_review')]
                linked={row[0] for row in self.store.db.execute('SELECT entity_id FROM legacy_fact_entity_links WHERE batch_id=? AND assertion_id IN ('+','.join('?' for _ in rows)+')',
                    (batch['id'],*(row['assertion_id'] for row in rows)))} if rows and fact['legacy_metadata_only'] else set()
                entities=entity_reviews(self.store,scope_id,linked)
                if reviews:fact['assertion_identity_reviews']=reviews
                if entities:fact['entity_identity_reviews']=entities
                if reviews or entities:fact['requires_identity_review']=True
            if len(json.dumps(selected,ensure_ascii=False).encode())>750000:
                fail('LEGACY_RESPONSE_TOO_LARGE','Reduce the result limit; complete facts are never truncated.')
            key='facts' if action=='list' else 'results'
            result={key:selected,'count':len(selected),'total':total,
                'method':'structural_one_hop_legacy_projection' if action=='related' else 'lexical_legacy_projection',
                'historical_trust_is_not_confidence':True,'write_compatibility':False}
            query_reviews=[resolutions[key] for key in sorted(query_ids) if resolutions[key]['redirected']]
            if query_reviews:result['query_entity_identity_reviews']=query_reviews
            return result
