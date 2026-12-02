// One reviewed plan and one immutable submission survive ambiguous retries.
export async function prepareWithdrawal(call,assertionId,{operationId=crypto.randomUUID()}={}){
 const plan=await call('knowledge_withdraw_preview',{assertion_id:assertionId});
 const positive=v=>Number.isSafeInteger(v)&&v>0;
 if(plan?.schema!=='seraph.knowledge-withdrawal/1'||plan.assertion_id!==assertionId||!positive(plan.assertion_revision)||!Number.isSafeInteger(plan.acceptance_revision)||plan.acceptance_revision<0||!positive(plan.target_assertion_revision)||plan.target_assertion_revision>plan.assertion_revision||typeof plan.already_retracted!=='boolean'||!/^[0-9a-f]{64}$/.test(plan.plan_digest)||plan.network_request_made!==false||plan.physical_deletion_performed!==false||plan.source_and_history_preserved!==true)throw Error('CLIENT_RESPONSE_INVALID');
 const impact=plan.impact;
 if(!impact||!['known_evidence_refs','related_entities','stored_vectors'].every(k=>Number.isSafeInteger(impact[k])&&impact[k]>=0)||!impact.active_jobs||typeof impact.active_jobs!=='object'||Array.isArray(impact.active_jobs)||!Object.values(impact.active_jobs).every(v=>Number.isSafeInteger(v)&&v>=0))throw Error('CLIENT_RESPONSE_INVALID');
 let payload=null,pending=null;
 return {plan,submit(reason){
  if(plan.already_retracted)throw Error('KNOWLEDGE_ALREADY_RETRACTED');
  if(!payload){if(!reason?.trim())throw Error('请填写撤回原因');payload={assertion_id:assertionId,expected_assertion_revision:plan.assertion_revision,expected_acceptance_revision:plan.acceptance_revision,plan_digest:plan.plan_digest,reason:reason.trim(),operation_id:operationId};}
  // Never change an uncertain operation's input or retry automatically.
  if(!pending)pending=call('knowledge_withdraw_apply',{...payload}).then(result=>{
   const a=result?.receipt?.acceptance,c=result?.current;
   if(a?.assertion_id!==assertionId||a.accepted_revision!==plan.target_assertion_revision||a.acceptance_revision!==plan.acceptance_revision+1||a.status!=='retracted'||c?.assertion_id!==assertionId||!positive(c.assertion_revision)||c.assertion_revision<plan.assertion_revision||!Number.isSafeInteger(c.acceptance_revision)||c.acceptance_revision<a.acceptance_revision||!['accepted','disputed','retracted'].includes(c.acceptance_status)||typeof result.current_state_is_retracted!=='boolean'||result.current_state_is_retracted!==(c.acceptance_status==='retracted'))throw Error('CLIENT_RESPONSE_INVALID');
   return result;
  }).finally(()=>{pending=null;});
  return pending;
 }};
}
