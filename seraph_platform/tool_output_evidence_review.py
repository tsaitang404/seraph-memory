"""Closed read-only source-review metadata; source text uses existing read tools."""
NAMES=frozenset({'evidence_review_list','evidence_review_get','evidence_review_assessment_get'})

def schemas(obj):
 key={'type':'string','minLength':1};rev={'type':'integer','minimum':1};boolean={'type':'boolean'};false={'type':'boolean','enum':[False]};true={'type':'boolean','enum':[True]};null={'type':'null'}
 def nullable(value):return {'anyOf':[null,value]}
 observation=obj({'verdict':{'type':'string','enum':['supports','contradicts','insufficient']},'quotes':{'type':'array','maxItems':10,'items':key},'reason':key})
 assessment=obj({'job_id':key,'state':{'type':'string','enum':['queued','running','retry_wait','succeeded','failed','cancelled','superseded']},'attempts':{'type':'integer','minimum':0},'error_code':nullable(key),'inputs_current':boolean,'stored_result_present':boolean,'observation':nullable(observation),'evidence_approved':false,'read_only':true})
 item=obj({'extension_id':key,'assertion_id':key,'assertion_revision':rev,'source_id':key,'source_revision':rev,'state':{'type':'string','enum':['pending']},'source_current':boolean,'accepted_support':false})
 return {'evidence_review_list':obj({'items':{'type':'array','maxItems':100,'items':item},'has_more':boolean,'next_after':nullable(key),'read_only':true,'current_state_checked':false}),'evidence_review_assessment_get':assessment,'evidence_review_get':obj({'extension_id':key,'assertion_id':key,'assertion_revision':rev,'adoption_id':key,'source_id':key,'source_revision':rev,'state':{'type':'string','enum':['active_support','pending_evidence','held']},'source_current':boolean,'source_lineage_usable':boolean,'content_suppressed':boolean,'routing_current':boolean,'source_support_active':boolean,'assessment':nullable(assessment),'blocker':nullable(key),'knowledge_accepted':false,'read_only':true})}

def consistent(name,value,arguments):
 if name=='evidence_review_assessment_get':
  if arguments is not None and value['job_id']!=arguments['job_id']:return False
  return value['observation'] is None or (value['inputs_current'] and value['state']=='succeeded' and value['stored_result_present'])
 if name=='evidence_review_list':return len({r['extension_id'] for r in value['items']})==len(value['items']) and value['has_more']==(value['next_after'] is not None) and (not value['has_more'] or bool(value['items']) and value['next_after']==value['items'][-1]['extension_id'])
 if arguments is not None and value['extension_id']!=arguments['extension_id']:return False
 if value['source_support_active']!=(value['state']=='active_support'):return False
 if value['state']!='held' and (not value['routing_current'] or not value['source_lineage_usable'] or value['content_suppressed']):return False
 if value['content_suppressed'] and value['assessment'] is not None:return False
 return value['assessment'] is None or consistent('evidence_review_assessment_get',value['assessment'],None)
