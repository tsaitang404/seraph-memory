"""Read-only, versioned Agent context composition; no model or host delivery."""
from .core import fail, text, digest
from .cache import MemoryCache
from .profiles import Profiles
from .retrieval import Retrieval
from .privacy import mask_credential_lines


class MemoryContext:
    def __init__(self,store,*,candidate_index=None):
        self.store=store;self.retrieval=Retrieval(store,candidate_index=candidate_index)

    def build(self,session,scope_id,*,task,cache_ids=None,budget_chars=8000,include_profile=True,include_l2=False,include_pins=True,include_resident_summary=False,knowledge_limit=20):
        task=text(task,'task',500)
        if type(budget_chars) is not int or not 64<=budget_chars<=100000:fail('INPUT_INVALID','Use a character budget from 64 to 100000.')
        if type(include_profile) is not bool or type(include_l2) is not bool or type(include_pins) is not bool or type(include_resident_summary) is not bool:fail('INPUT_INVALID','Context switches must be boolean.')
        if type(knowledge_limit) is not int or not 1<=knowledge_limit<=50:fail('INPUT_INVALID','Use at most 50 knowledge candidates per layer.')
        cache_ids=[] if cache_ids is None else cache_ids
        if not isinstance(cache_ids,list) or len(cache_ids)>20:fail('INPUT_INVALID','Select at most 20 existing caches.')
        cache_ids=[text(key,'cache_id') for key in cache_ids]
        if len(set(cache_ids))!=len(cache_ids):fail('INPUT_INVALID','Select each cache once.')
        with self.store.transaction():
            self.store._authorize(session,scope_id,'read')
            from .retrieval_identity import identity_epoch,annotate_page
            has_identity=identity_epoch(self.store,scope_id) is not None
            items=[];omitted=[];used=0;searches=[];seen=set()
            def append(section,content,ref,**metadata):
                nonlocal used
                safe=mask_credential_lines(content)
                if used+len(safe)>budget_chars:
                    omitted.append({'section':section,'ref':ref,'reason':'CHARACTER_BUDGET'})
                    return False
                used+=len(safe)
                items.append({'section':section,'ref':ref,'content':safe,'characters':len(safe),
                    'credential_lines_masked':safe!=content,'untrusted_content':True,**metadata})
                return True
            profile=None
            if include_profile:
                selected=Profiles(self.store).context(session,scope_id)
                profile={'selection':selected['selection'],'preset':None if selected['preset'] is None else
                    {k:selected['preset'][k] for k in ('preset_id','revision')}}
                for file in selected['files']:
                    append('profile',file['content'],{'file_id':file['file_id'],'revision':file['revision']},
                        path=file['path'],authority='user_configuration',truth_assessed=False)
            def knowledge(layer,record,pinned=False):
                key=(record['assertion_id'],record['revision'])
                if key in seen:return
                seen.add(key)
                if has_identity:record=annotate_page(self.store,scope_id,[record],session=session)[0]
                identity_metadata={'entity_resolution':record['entity_resolution'],'requires_identity_review':True} if record.get('requires_identity_review') else {}
                append(layer,record['body']['text'],{'assertion_id':key[0],'revision':key[1]},
                    authority='accepted_knowledge' if layer=='L3' else 'candidate_knowledge',pinned=pinned,
                    acceptance_revision=record['acceptance_revision'] if layer=='L3' else None,
                    current_revision=record['current_revision'],review_status=record['review_status'],
                    confidence=record['confidence'],evidence=record['evidence'][:20],
                    evidence_count=len(record['evidence']),evidence_refs_truncated=len(record['evidence'])>20,
                    needs_verification=layer=='L2' or record.get('requires_identity_review',False),**identity_metadata)
            pins=None;resident={'state':'disabled','used':False}
            if include_pins:
                from .context_pins import ContextPins
                resolved=ContextPins(self.store).resolve(session,scope_id)
                if has_identity:resolved={**resolved,'items':annotate_page(self.store,scope_id,resolved['items'],session=session)}
                pins={'revision':resolved['revision'],'current_eligibility_checked':True}
                omitted.extend(resolved['omitted'])
                if include_resident_summary:
                    from .resident_summary import ResidentSummary
                    summary=ResidentSummary(self.store).get(session,scope_id)
                    resident={'state':summary['state'],'used':False}
                    if summary['state']=='ready':
                        available={(r['assertion_id'],r['revision'],r['acceptance_revision']):r for r in resolved['items']}
                        cited={}
                        if summary['pin_revision']!=resolved['revision']:fail('RESIDENT_SUMMARY_INTEGRITY','Resident summary selection differs.')
                        for item in summary['report']['items']:
                            for evidence in item['evidence']:
                                ref=evidence['knowledge_reference'];key=(ref['assertion_id'],ref['assertion_revision'],ref['acceptance_revision'])
                                if key not in available:fail('RESIDENT_SUMMARY_INTEGRITY','Resident citation is not currently selected.')
                                cited[key]=ref
                        if not cited:fail('RESIDENT_SUMMARY_INTEGRITY','Resident summary has no attributed knowledge.')
                        identity_reviews=[{'knowledge_reference':ref,'entity_resolution':available[key]['entity_resolution']} for key,ref in cited.items() if available[key].get('requires_identity_review')]
                        summary_identity={'identity_reviews':identity_reviews,'requires_identity_review':True,'needs_verification':True} if identity_reviews else {}
                        if used+len(mask_credential_lines(summary['content']))<=budget_chars:
                            append('resident_summary',summary['content'],{'job_id':summary['job_id'],'revision':summary['generation']},
                                authority='model_candidate',origin='model_candidate',independent_evidence=False,truth_assessed=False,
                                knowledge_references=list(cited.values()),input_reference_count=len(available),semantic_coverage_verified=False,
                                model_revision=summary['model_revision'],skill=summary['skill'],**summary_identity)
                            seen.update((key[0],key[1]) for key in cited)
                            resident.update(used=True,cited_reference_count=len(cited),input_reference_count=len(available),semantic_coverage_verified=False)
                        else:resident['reason']='CHARACTER_BUDGET'
                for record in resolved['items']:knowledge('L3',record,pinned=True)
            caches=MemoryCache(self.store)
            for key in cache_ids:
                cache=caches.get(session,scope_id,key)
                ref={'cache_id':key,'revision':cache['revision'],'source_id':cache['source_id'],'source_revision':cache['source_revision']}
                if cache['configuration_managed']:
                    omitted.append({'section':'L1','ref':ref,'reason':'PROFILE_CONFIGURATION'});continue
                append('L1',cache['content'],ref,name=cache['name'],authority='working_memory',
                    content_origin=cache['content_origin'],truth_assessed=False)
            retrieval=self.retrieval
            for layer in (['L3','L2'] if include_l2 else ['L3']):
                result=retrieval.search(session,scope_id,query=task,layer=layer,limit=knowledge_limit)
                searches.append({'layer':layer,'method':result['method'],'total':result['total'],
                    'selected_candidates':len(result['items']),'more_available':result['next_cursor'] is not None})
                for record in result['items']:
                    knowledge(layer,record)
            snapshot={'schema':'seraph.memory-context/2' if include_resident_summary else 'seraph.memory-context/1','scope_id':scope_id,'task_digest':digest(task),
                'budget':{'unit':'unicode_characters','limit':budget_chars,'used':used,'content_only':True},
                'profile':profile,'pins':pins,'items':items,'omitted':omitted,'searches':searches,
                'read_only':True,'model_called':False,'agent_load_confirmed':False,'host_files_changed':False,
                'generated_summary':False,'budget_selection_complete':not omitted and not any(s['more_available'] for s in searches),'selection_order':['profile','pinned_L3','L1','L3','L2'],
                'valid_at':self.store.clock(),'requires_refresh_before_reuse':True}
            if include_resident_summary:
                snapshot['resident_summary']=resident
                snapshot['selection_order']=['profile','resident_summary','pinned_L3','L1','L3','L2']
            return {**snapshot,'context_digest':digest(snapshot)}
