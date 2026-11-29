"""Read-only, explicit-polarity conflict candidates; never semantic adjudication."""
import json
from .core import fail,text,digest
from .retrieval import Retrieval


class KnowledgeConflicts:
    def __init__(self,store):self.store=store

    def find(self,session,scope_id,*,layer='L2',entity_id=None,limit=20):
        if layer not in ('L2','L3') or type(limit) is not int or not 1<=limit<=100:
            fail('INPUT_INVALID','Use L2/L3 and a limit from 1 to 100.')
        if entity_id is not None:entity_id=text(entity_id,'entity_id')
        with self.store.transaction():
            self.store._authorize(session,scope_id,'read')
            if entity_id is not None:self.store.get_entity(session,scope_id,entity_id)
            rows=Retrieval(self.store)._eligible(session,scope_id,layer,None)
            groups={};structured=0
            for row in sorted(rows,key=lambda row:(row['assertion_id'],row['revision'])):
                body=row['body']
                if not body.get('subject_id') or not body.get('predicate'):continue
                if entity_id is not None and entity_id not in (body['subject_id'],body.get('object_entity_id')):continue
                structured+=1
                claim={key:body.get(key) for key in ('kind','subject_id','predicate','object_entity_id',
                    'object_value','qualifiers','episode_id')}
                key=digest(claim)
                group=groups.setdefault(key,{'claim':claim,'positive':[],'negative':[]})
                group[body['polarity']].append(row)
            pairs=[]
            # Enumerate only opposite-polarity buckets, capped at limit+1.
            # Different values on a predicate are not implicitly single-valued.
            for key,group in sorted(groups.items()):
                for positive in group['positive']:
                    for negative in group['negative']:
                        pairs.append({'claim':group['claim'],'positive':positive,'negative':negative,
                            'reason':'opposite_polarity_same_structured_claim','verified_contradiction':False})
                        if len(pairs)>limit:break
                    if len(pairs)>limit:break
                if len(pairs)>limit:break
            result={'items':pairs[:limit],'count':min(len(pairs),limit),'truncated':len(pairs)>limit,
                'layer':layer,'method':'explicit_polarity_candidates/1','eligible_structured_assertions':structured,
                'text_only_examined':False,'absence_proves_consistency':False,'automatic_changes':False}
            if len(json.dumps(result,ensure_ascii=False).encode())>750000:
                fail('CONFLICT_RESPONSE_TOO_LARGE','Reduce the result limit; evidence and claims are never silently truncated.')
            return result
