"""Read-only explicit-polarity and declared-cardinality conflict candidates."""
import json
from .core import fail,text,digest
from .retrieval import Retrieval
from .relation_rules import context as relation_context,target as relation_target,conflict_reason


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
            from .predicate_policy import PredicatePolicy
            policy=PredicatePolicy(self.store)._read(scope_id)
            def touches(row):return entity_id is None or entity_id in (row['body'].get('subject_id'),row['body'].get('object_entity_id'))
            groups={};singles={};structured=0
            for row in sorted(rows,key=lambda row:(row['assertion_id'],row['revision'])):
                body=row['body']
                if not body.get('subject_id') or not body.get('predicate'):continue
                structured+=int(touches(row))
                claim={key:body.get(key) for key in ('kind','subject_id','predicate','object_entity_id',
                    'object_value','qualifiers','episode_id')}
                key=digest(claim)
                group=groups.setdefault(key,{'claim':claim,'positive':[],'negative':[]})
                group[body['polarity']].append(row)
                if body['polarity']=='positive' and policy['values']['predicates'].get(body['predicate'])=='single':
                    context=relation_context(body)
                    target=relation_target(body)
                    bucket=singles.setdefault(digest(context),{'claim':context,'targets':{}})
                    bucket['targets'].setdefault(digest(target),[]).append(row)
            pairs=[]
            # Enumerate only opposite-polarity buckets, capped at limit+1.
            # Different values on a predicate are not implicitly single-valued.
            for key,group in sorted(groups.items()):
                for positive in group['positive']:
                    for negative in group['negative']:
                        if not (touches(positive) or touches(negative)):continue
                        pairs.append({'claim':group['claim'],'positive':positive,'negative':negative,
                            'left':positive,'right':negative,'reason':conflict_reason(positive['body'],negative['body'],None),'verified_contradiction':False})
                        if len(pairs)>limit:break
                    if len(pairs)>limit:break
                if len(pairs)>limit:break
            if len(pairs)<=limit:
                for _,group in sorted(singles.items()):
                    buckets=[rows for _,rows in sorted(group['targets'].items())]
                    related=[i for i,rows in enumerate(buckets) if touches(rows[0])];related_set=set(related)
                    for i,first in enumerate(buckets):
                        candidates=range(i+1,len(buckets)) if i in related_set else (j for j in related if j>i)
                        for j in candidates:
                            second=buckets[j]
                            for left in first:
                                for right in second:
                                    if not (touches(left) or touches(right)):continue
                                    pairs.append({'claim':group['claim'],'left':left,'right':right,
                                        'reason':conflict_reason(left['body'],right['body'],'single'),'verified_contradiction':False})
                                    if len(pairs)>limit:break
                                if len(pairs)>limit:break
                            if len(pairs)>limit:break
                        if len(pairs)>limit:break
                    if len(pairs)>limit:break
            result={'items':pairs[:limit],'count':min(len(pairs),limit),'truncated':len(pairs)>limit,
                'layer':layer,'method':'declared_cardinality_candidates/2','predicate_policy_revision':policy['revision'],'predicate_policy_origin':policy['origin'],'temporal_scope':'current_eligible_only','eligible_structured_assertions':structured,
                'text_only_examined':False,'absence_proves_consistency':False,'automatic_changes':False}
            if len(json.dumps(result,ensure_ascii=False).encode())>750000:
                fail('CONFLICT_RESPONSE_TOO_LARGE','Reduce the result limit; evidence and claims are never silently truncated.')
            return result
