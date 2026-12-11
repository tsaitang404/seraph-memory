READ='evidence_source_review_history'
def schemas(obj):
 key={'type':'string','minLength':1};false={'type':'boolean','enum':[False]};integer={'type':'integer','minimum':0}
 return {READ:obj({'schema':{'type':'string','enum':['seraph.source-review-history/1']},'scope_id':key,'extension_id':key,'items':{'type':'array','maxItems':100,'items':obj({'job_id':key,'state':{'type':'string','enum':['queued','running','retry_wait','succeeded','failed','cancelled','superseded']},'sequence':{'type':'integer','minimum':1}})},'scanned':{'type':'integer','minimum':0,'maximum':100},'through_sequence':integer,'next_after':{'anyOf':[{'type':'null'},integer]},'has_more':{'type':'boolean'},'read_only':{'type':'boolean','enum':[True]},'current_state_checked':false,'model_called':false})}
def consistent(v,args):
 if args is not None and (v['scope_id'],v['extension_id'])!=(args['scope_id'],args['extension_id']):return False
 after=0 if args is None else args.get('after_sequence',0);seen=set();previous=after
 if v['has_more']!=(v['next_after'] is not None) or v['scanned']<len(v['items']):return False
 if args is not None and args.get('through_sequence') is not None and v['through_sequence']!=args['through_sequence']:return False
 for item in v['items']:
  if item['job_id'] in seen or not previous<item['sequence']<=v['through_sequence']:return False
  seen.add(item['job_id']);previous=item['sequence']
 return not v['has_more'] or after<v['next_after']<=v['through_sequence'] and v['scanned']>0 and previous<=v['next_after']
