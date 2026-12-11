/* Metadata-only scan inspection, never a dispatch or execution control. */
const phases={planning:['规划扫描','knowledge.adjust-scan','seraph.adjustment-scan/1'],assessment:['复核追补','knowledge.adjust-assessment-scan','seraph.adjustment-assessment-scan/2'],execution:['执行追补','knowledge.adjust-execution-scan','seraph.adjustment-execution-scan/1']};
const states={queued:'排队中',running:'领取处理中',retry_wait:'等待重试',succeeded:'阶段任务完成（存储状态）',failed:'失败',cancelled:'已取消',superseded:'已失效'};
const status={current:'当前扫描输入仍有效，不代表可执行',stale:'扫描输入已变化，仅作历史查看',unavailable:'扫描输入无法核实',unsupported:'历史格式暂不支持'};
const reason={current:[null],stale:['INPUTS_CHANGED'],unsupported:['FORMAT_UNSUPPORTED'],unavailable:['RECORD_BUDGET','SCAN_INTEGRITY','INPUT_STATUS_UNAVAILABLE']};
function common(v,scope,phase){return v&&v.scope_id===scope&&v.phase===phase&&v.report_verified===false&&v.complete_graph_proven===false&&v.read_only===true&&v.automatic_write_authorized===false;}
function meta(v,scope,phase){return v&&typeof v.id==='string'&&v.id&&v.scope_id===scope&&v.kind===phases[phase][1]&&[null,phases[phase][2]].includes(v.format)&&Object.hasOwn(states,v.state)&&Number.isSafeInteger(v.attempts)&&v.attempts>=0&&Number.isSafeInteger(v.max_attempts)&&v.max_attempts>0&&typeof v.stored_result_present==='boolean';}
function listing(v,scope,phase,after,state){
 if(!common(v,scope,phase)||v.schema!=='seraph.adjustment-scan-list/1'||v.ordering!=='id_ascending'||v.current_inputs_checked!==false||!Array.isArray(v.items)||v.items.length>25||typeof v.has_more!=='boolean'||v.has_more!==(v.next_after!==null))return false;
 let previous=after||'';
 for(const item of v.items){if(!meta(item,scope,phase)||item.id<=previous||(state&&item.state!==state))return false;previous=item.id;}
 return !v.has_more||(v.items.length===25&&v.next_after===previous);
}
function detail(v,scope,phase,id){return common(v,scope,phase)&&v.schema==='seraph.adjustment-scan-detail/1'&&meta(v.task,scope,phase)&&v.task.id===id&&Object.hasOwn(status,v.input_status)&&reason[v.input_status].includes(v.reason)&&v.model_called===false&&v.knowledge_changed===false&&v.report_state===(v.task.stored_result_present?'stored_unverified':'not_saved')&&(!['current','stale'].includes(v.input_status)||v.task.format===phases[phase][2]);}
export async function renderAdjustmentScans({body,call,element:e,button,scopeId,active=()=>true}){
 if(!active())return;
 if(typeof scopeId!=='string'||!scopeId){body.append(e('p','空间无法核实，请重新打开。'));return;}
 body.append(e('h3','扫描与追补'),e('p','扫描只分发候选；任务完成不代表下游处理完成或知识已修改。保存报告未经独立验证，空列表不证明后台健康或扫描完整。查看不会调度、重试、调用模型或改写知识。','muted'));
 function select(label,values){const l=e('label',label),s=e('select');s.setAttribute('aria-label',label);for(const [value,text] of Object.entries(values)){const o=e('option',text);o.value=value;s.append(o);}l.append(s);body.append(l);return s;}
 const phase=select('扫描阶段',Object.fromEntries(Object.entries(phases).map(([k,v])=>[k,v[0]]))),state=select('扫描任务状态',{'':'全部状态',...states});phase.value='planning';state.value='';
 const notice=e('p'),rows=e('div'),details=e('section',undefined,'card');let generation=0,epoch=0,selection=0,after=null,busy=false;
 const refresh=button('刷新扫描任务',()=>load(true)),more=button('加载下一页扫描任务',()=>load(false));more.hidden=true;body.append(refresh,notice,rows,more,details);
 phase.addEventListener('change',()=>load(true));state.addEventListener('change',()=>load(true));
 async function load(reset){
  if(!active()||(!reset&&(busy||after===null)))return;
  if(reset){epoch++;after=null;rows.replaceChildren();more.hidden=true;}
  const g=++generation,ep=epoch,p=phase.value,s=state.value,cursor=after;selection++;details.replaceChildren();busy=true;more.disabled=true;notice.textContent='正在读取扫描元数据。';
  try{
   const value=await call('adjustment_scan_list',{phase:p,limit:25,...(s?{state:s}:{}),...(cursor?{after:cursor}:{})});
   if(!active()||g!==generation)return;
   if(!listing(value,scopeId,p,cursor,s))throw Error('INVALID');
   for(const item of value.items){const card=e('article',undefined,'card');card.append(e('h4',states[item.state]),e('p',`扫描任务 ${item.id} · 尝试 ${item.attempts} / ${item.max_attempts}`),button('查看扫描任务 '+item.id,()=>inspect(item.id,p,ep)));rows.append(card);}
   after=value.next_after;more.hidden=!value.has_more;notice.textContent=value.items.length?'已读取本页元数据，未核实报告及完整分页链。':'本页没有匹配任务，不代表后台健康或完整扫描。';
  }catch{if(active()&&g===generation){after=null;more.hidden=true;notice.textContent='扫描列表读取失败或身份不匹配，不能据此判断没有任务；请刷新重试。';}}
  finally{if(active()&&g===generation){busy=false;more.disabled=false;}}
 }
 async function inspect(id,p,ep){
  if(!active()||ep!==epoch)return;
  const ticket=++selection,g=generation;details.replaceChildren(e('p','正在读取扫描详情。'));
  try{
   const value=await call('adjustment_scan_get',{phase:p,job_id:id});if(!active()||g!==generation||ticket!==selection)return;
   if(!detail(value,scopeId,p,id))throw Error('INVALID');
   const reportNote=e('p',value.report_state==='stored_unverified'?'有保存报告，但报告内容及下游关联未经独立验证。':'尚无保存报告。'),proof=e('section');let proofRequest=0;
   details.replaceChildren(e('h4','扫描任务 '+id),e('p',states[value.task.state]),e('p',status[value.input_status]),reportNote,e('p','本次仅查看；不证明历史知识效果、完整分页链或现在的执行资格。'));
   details.append(button('核实扫描报告',async()=>{
    if(!active()||g!==generation||ticket!==selection)return;
    const request=++proofRequest;reportNote.textContent='正在核对原生报告回执，先前结果不作为本次验证。';proof.replaceChildren(e('p','正在核对原生报告回执。'));
    try{
     const v=await call('adjustment_scan_report_get',{phase:p,job_id:id});
     if(!active()||g!==generation||ticket!==selection||request!==proofRequest)return;
     const labels={verified:'原生扫描报告已核实',not_saved:'尚无保存报告',legacy_unverified:'缺少原生回执，历史报告未验证',unavailable:'报告证明无法核实',unsupported:'历史报告格式暂不支持'};
     const verified=v?.report_state==='verified',summary=v?.summary;
     if(v?.schema!=='seraph.adjustment-scan-report/1'||v.scope_id!==scopeId||v.phase!==p||v.job_id!==id||!Object.hasOwn(labels,v.report_state)||v.report_verified!==verified||v.complete_graph_proven!==false||v.read_only!==true||v.model_called!==false||v.knowledge_changed!==false||v.automatic_write_authorized!==false||verified!==(summary!==null))throw Error('INVALID');
     if(verified&&(!summary||!['processed','task_count','held_count'].every(k=>Number.isSafeInteger(summary[k])&&summary[k]>=0&&summary[k]<=25)||summary.processed!==summary.task_count+summary.held_count||typeof summary.has_next_reference!=='boolean'))throw Error('INVALID');
     reportNote.textContent=labels[v.report_state];proof.replaceChildren(e('h4',labels[v.report_state]));
     if(verified)proof.append(e('p',`当时检查 ${summary.processed} 项 · 分发或复用任务 ${summary.task_count} 项 · 保留处理 ${summary.held_count} 项`),e('p',summary.has_next_reference?'报告保存了下一页引用，尚未验证下一页及整条分页链。':'报告未保存下一页引用，不代表全库处理完成。'));
     proof.append(e('p','核实只证明这份历史分发报告，不证明下游完成、知识已修改或当前可执行。'));
    }catch{if(active()&&g===generation&&ticket===selection&&request===proofRequest){reportNote.textContent='报告未验证。';proof.replaceChildren(e('p','报告核实失败或返回身份不匹配，不能据此采纳统计。'));}}
   }),proof);
  }catch{if(active()&&g===generation&&ticket===selection)details.replaceChildren(e('p','扫描详情读取失败或身份不匹配，未显示报告，请重新读取。'));}
 }
 await load(true);
}
