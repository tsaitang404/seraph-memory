"""A resumption receipt is historical budget approval, never an assessment."""
NAME='verification_resume'
def schemas(obj):
 key={'type':'string','minLength':1};count={'type':'integer','minimum':0,'maximum':100};rev={'type':'integer','minimum':1}
 true={'type':'boolean','enum':[True]};false={'type':'boolean','enum':[False]}
 return {NAME:obj(dict(schema={'type':'string','enum':['seraph.verification-resume/1']},job_id=key,kind={'type':'string','enum':['knowledge.verify','knowledge.adjudicate']},
  state={'type':'string','enum':['queued']},input_digest={'type':'string','pattern':'^[0-9a-f]{64}$'},attempts=count,previous_max_attempts={'type':'integer','minimum':1,'maximum':99},
  max_attempts={'type':'integer','minimum':2,'maximum':100},previous_fencing_token=rev,fencing_token=rev,run_after={'type':'number'},reason={'type':'string','minLength':1,'maxLength':1500},
  previous_error_code={'anyOf':[{'type':'null'},{'type':'string','minLength':1,'maxLength':80}]},
  previous_retry_digest={'anyOf':[{'type':'null'},{'type':'string','pattern':'^[0-9a-f]{64}$'}]},previous_updated_at={'type':'number'},
  resumed=true,attempts_preserved=true,knowledge_changed=false,model_called=false))}
def consistent(value,arguments):
 if not (value['attempts']<=value['previous_max_attempts']<value['max_attempts']<=100 and 1<=value['max_attempts']-value['previous_max_attempts']<=10 and value['fencing_token']==value['previous_fencing_token']+1 and value['previous_fencing_token']>=value['attempts']):return False
 if arguments is None:return True
 return (arguments.get('confirm_resume') is True and value['job_id']==arguments['job_id'].strip() and value['previous_fencing_token']==arguments['expected_fencing_token']
  and value['input_digest']==arguments['expected_input_digest'].strip() and value['reason']==arguments['reason'].strip()
  and value['max_attempts']==value['previous_max_attempts']+arguments.get('additional_attempts',3))
