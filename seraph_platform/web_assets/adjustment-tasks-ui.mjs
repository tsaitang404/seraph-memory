/* Read-only planning plus per-hop assessment and execution inspection. */
import {renderAdjustmentStages} from './adjustment-stages-ui.mjs';
import {renderAdjustmentScans} from './adjustment-scans-ui.mjs';
const states={queued:'排队中',running:'领取处理中',retry_wait:'等待重试',succeeded:'规划已完成',failed:'规划失败',cancelled:'已取消',superseded:'旧任务已失效'};
const inputs={current:'当前输入仍有效',stale:'输入已变化，仅作历史查看',unavailable:'当前输入无法核实',unsupported:'历史格式暂不支持'};
const plans={available:'保存的提案可读',not_saved:'尚无保存提案',suppressed:'来源受保护，提案内容不显示',unavailable:'保存结果暂不可核实',unsupported:'历史结果格式暂不支持'};
const patchLabels={name:'名称',description:'实体说明',type_key:'实体类型',add_aliases:'拟追加的名称别名',add_tags:'拟追加的标签',merge_into_id:'拟合并至实体',split_into_ids:'拟拆分至实体',kind:'知识类型',text:'知识内容',subject_id:'主体实体',predicate:'关系类型',object_entity_id:'目标实体',object_value:'属性值',polarity:'正反极性',qualifiers:'附加条件',episode_id:'事件身份',valid_from:'开始生效时间',valid_until:'结束生效时间'};
const integer=v=>Number.isSafeInteger(v)&&v>=0;
function task(v,scope){return v&&typeof v.id==='string'&&v.id&&v.scope_id===scope&&v.kind==='knowledge.adjust-plan'&&Object.hasOwn(states,v.state)&&integer(v.attempts)&&integer(v.max_attempts)&&v.max_attempts>0&&typeof v.stored_result_present==='boolean';}
function listing(v,scope,after,state){
 if(v?.schema!=='seraph.adjustment-task-list/1'||v.read_only!==true||v.automatic_write_authorized!==false||v.current_inputs_checked!==false||v.ordering!=='id_ascending'||!Array.isArray(v.items)||v.items.length>25||typeof v.has_more!=='boolean'||v.has_more!==(v.next_after!==null))return false;
 let previous=after||'';
 for(const item of v.items){if(!task(item,scope)||item.id<=previous||(state&&item.state!==state))return false;previous=item.id;}
 return !v.has_more||(v.items.length===25&&v.next_after===previous);
}
function detail(v,scope,id){
 if(v?.schema!=='seraph.adjustment-task-detail/1'||v.read_only!==true||v.proposal_only!==true||v.automatic_write_authorized!==false||!task(v.task,scope)||v.task.id!==id||!Object.hasOwn(inputs,v.current_inputs?.state)||!Object.hasOwn(plans,v.plan_state)||!Array.isArray(v.targets)||v.targets.length>20||!Array.isArray(v.evidence)||v.evidence.length>10)return false;
 if(v.targets.some(t=>!['entity','assertion'].includes(t.kind)||typeof t.id!=='string'||!integer(t.revision)||t.revision<1))return false;
 if(v.current_inputs.reason!==({current:null,stale:'INPUTS_CHANGED',unavailable:'INPUT_STATUS_UNAVAILABLE',unsupported:'FORMAT_UNSUPPORTED'})[v.current_inputs.state])return false;
 if(![null,'FORMAT_UNSUPPORTED','SOURCE_STOPPED','SOURCE_CONTEXT_UNAVAILABLE','PLAN_INTEGRITY','RECORD_BUDGET'].includes(v.detail_reason)||((v.plan_state==='available'||v.plan_state==='not_saved')!==(v.detail_reason===null)))return false;
 if(v.plan_state!=='available')return v.plan===null&&v.plan_digest===null&&v.evidence.length===0;
 const p=v.plan,proposal=p?.proposal;
 return v.detail_reason===null&&/^[a-f0-9]{64}$/.test(v.plan_digest)&&v.task.state==='succeeded'&&v.task.stored_result_present===true&&p?.schema==='seraph.adjustment-plan/2'&&p.scope_id===scope&&p.proposal_only===true&&p.knowledge_changed===false&&p.model_called===true&&p.commit_time_recheck_required===true&&proposal?.schema==='seraph.adjustment-proposal/1'&&proposal.proposal_only===true&&proposal.knowledge_changed===false&&proposal.model_confidence_is_authority===false&&Array.isArray(proposal.changes)&&proposal.changes.length<=50&&proposal.changes.every(c=>v.targets.some(t=>t.kind===c.target?.kind&&t.id===c.target.id&&t.revision===c.target.revision)&&c.automatic_write_authorized===false&&typeof c.reason==='string'&&c.patch&&typeof c.patch==='object'&&!Array.isArray(c.patch));
}
export async function renderAdjustmentTasks({body,call,element:e,button,scopeId,targetKind,targetId,active=()=>true}){
 if(!active())return;
 if(typeof scopeId!=='string'||!scopeId||(targetKind!==undefined||targetId!==undefined)&&(!['entity','assertion'].includes(targetKind)||typeof targetId!=='string'||!targetId)){body.append(e('p','任务目标或空间无法核实，请重新打开。'));return;}
 const filterArgs=targetKind?{target_kind:targetKind,target_id:targetId}:{};
 body.append(e('p','从规划逐级查看独立复核和执行记录。保存引用须另读原生结果核对，不代表完整处理链。“规划完成”不表示知识已修改；查看不会领取任务、调用模型、重试或采信知识。','muted'));
 if(!targetKind){
  const scans=e('section',undefined,'card');let scanGeneration=0;
  body.append(button('查看扫描与追补',async()=>{if(!active())return;const ticket=++scanGeneration;scans.replaceChildren(button('收起扫描与追补',()=>{scanGeneration++;scans.replaceChildren();}));await renderAdjustmentScans({body:scans,call,element:e,button,scopeId,active:()=>active()&&ticket===scanGeneration});}),scans);
 }
 if(targetKind)body.append(e('p',`按${targetKind==='entity'?'实体':'知识'}稳定 ID 筛选：${targetId}`));
 const label=e('label','任务状态'),select=e('select');select.setAttribute('aria-label','调整提案任务状态');
 for(const [value,text] of Object.entries({'':'全部状态',...states})){const option=e('option',text);option.value=value;select.append(option);}select.value='';label.append(select);body.append(label);
 const notice=e('p'),rows=e('div'),details=e('section',undefined,'card');let generation=0,epoch=0,detailRequest=0,busy=false,after=null;
 const refresh=button('刷新提案任务',()=>load(true)),more=button('加载下一页提案任务',()=>load(false));more.hidden=true;body.append(refresh,notice,rows,more,details);
 select.addEventListener('change',()=>load(true));
 async function load(reset){
  if(!active()||(!reset&&(busy||after===null)))return;
  if(reset){epoch++;after=null;more.hidden=true;rows.replaceChildren();}
  const g=++generation,filterEpoch=epoch,cursor=after,state=select.value;detailRequest++;details.replaceChildren();busy=true;more.disabled=true;notice.textContent='正在读取任务元数据。';
  try{
   const value=await call('adjustment_task_list',{...filterArgs,limit:25,...(state?{state}:{}),...(cursor?{after:cursor}:{})});
   if(!active()||g!==generation)return;
   if(!listing(value,scopeId,cursor,state))throw Error('CLIENT_RESPONSE_INVALID');
   for(const item of value.items){const card=e('article',undefined,'card');card.append(e('h3',states[item.state]),e('p',`任务 ${item.id} · 尝试 ${item.attempts} / ${item.max_attempts}`),e('p',item.stored_result_present?'有保存结果记录，内容资格请在详情核对。':'尚无保存结果记录。'));
    if(item.error_code)card.append(e('p','错误状态：'+(/^[A-Z][A-Z0-9_]{0,79}$/.test(item.error_code)?item.error_code:'存在错误记录，详情未公开')));
    card.append(button('查看提案任务 '+item.id,()=>{if(active()&&epoch===filterEpoch)return inspect(item.id);}));rows.append(card);
   }
   after=value.next_after;more.hidden=!value.has_more;notice.textContent=value.items.length?'已读取本页任务；当前输入状态请在详情中核对。':'此页没有匹配任务，不代表后台在线或处理已经完成。';
  }catch{if(active()&&g===generation)notice.textContent='任务列表读取失败或分页引用不匹配，不能据此判断没有任务；请刷新重试。';}
  finally{if(active()&&g===generation){busy=false;more.disabled=false;}}
 }
 async function inspect(id){
  if(!active())return;const g=generation,r=++detailRequest;details.replaceChildren(e('p','正在核对原任务及当前输入。'));
  try{
   const value=await call('adjustment_task_get',{job_id:id});
   if(!active()||g!==generation||r!==detailRequest)return;
   if(!detail(value,scopeId,id))throw Error('CLIENT_RESPONSE_INVALID');
   if(targetKind&&value.current_inputs.state!=='unsupported'&&!value.targets.some(t=>t.kind===targetKind&&t.id===targetId))throw Error('CLIENT_RESPONSE_INVALID');
   details.replaceChildren(e('h3',`提案任务 ${id}`),e('p',`任务状态：${states[value.task.state]}`),e('p',inputs[value.current_inputs.state]),e('p',plans[value.plan_state]));
   for(const t of value.targets)details.append(e('p',`${t.kind==='entity'?'实体':'知识'} ${t.id} · 原第 ${t.revision} 版`));
   let stageTicket=0;const stageBody=e('section');details.append(button('查看独立复核任务',()=>{if(!active()||g!==generation||r!==detailRequest)return;const n=++stageTicket;stageBody.replaceChildren();return renderAdjustmentStages({body:stageBody,call,element:e,button,scopeId,parentKind:'plan',parentJobId:id,rootPlanId:id,active:()=>active()&&g===generation&&r===detailRequest&&n===stageTicket});}),stageBody);
   if(value.plan_state!=='available')return;
   details.append(e('p','以下是历史模型提案，尚不代表执行、事实置信度或批准；任何提交仍须当前证据、策略、人工锁和权限检查。','muted'));
   for(const change of value.plan.proposal.changes){const card=e('article',undefined,'card');card.append(e('h4',`拟调整 ${change.target.id} · 原第 ${change.target.revision} 版`),e('p',change.reason));
    if(change.state==='high_impact_proposal')card.append(e('p','高影响建议，仍需原生身份或语义审核。'));
    for(const [field,value] of Object.entries(change.patch))card.append(e('p',patchLabels[field]||'待核对字段：'+field),e('pre',typeof value==='string'?value:JSON.stringify(value,null,2)));
    details.append(card);
   }
   if(!value.plan.proposal.changes.length)details.append(e('p','该保存提案没有建议变更。'));
  }catch{if(active()&&g===generation&&r===detailRequest)details.replaceChildren(e('p','任务详情读取失败或身份不匹配，未显示保存提案，请重新读取。'));}
 }
 await load(true);
}
