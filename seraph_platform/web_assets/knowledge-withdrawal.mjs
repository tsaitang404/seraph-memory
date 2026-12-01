// One reviewed plan and one immutable submission survive ambiguous retries.
export async function prepareWithdrawal(call,assertionId,{operationId=crypto.randomUUID()}={}){
 const plan=await call('knowledge_withdraw_preview',{assertion_id:assertionId});
 let payload=null,pending=null;
 return {plan,submit(reason){
  if(plan.already_retracted)throw Error('KNOWLEDGE_ALREADY_RETRACTED');
  if(!payload){if(!reason?.trim())throw Error('请填写撤回原因');payload={assertion_id:assertionId,expected_assertion_revision:plan.assertion_revision,expected_acceptance_revision:plan.acceptance_revision,plan_digest:plan.plan_digest,reason:reason.trim(),operation_id:operationId};}
  // Never change an uncertain operation's input or retry automatically.
  if(!pending)pending=call('knowledge_withdraw_apply',{...payload}).finally(()=>{pending=null;});
  return pending;
 }};
}
