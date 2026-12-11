/* Historical proposals and explicit commands; all authority remains server-side. */
export async function renderHistoricalReviews({body,call,element:e,button,active,assertionId,operationId=()=>crypto.randomUUID()}){
 const rows=e('div'),notice=e('p');let after,epoch=0,busy=false;
 const states={queued:'待领取',running:'处理中',succeeded:'报告已保存',superseded:'输入已失效',failed:'任务失败',retry_wait:'等待重试',cancelled:'已取消'};
 const outcomes={verified:'报告已核实',rejected:'报告否决',uncertain:'证据不足'};
 const blockers={REPORT_UNAVAILABLE:'尚无可用报告',SOURCE_USE_BLOCKED:'相关来源已停止使用',HISTORICAL_INPUTS_CHANGED:'历史复核依据已变化',INDEPENDENT_RESOLUTION_REQUIRED:'需要独立审核',VERIFIED_HISTORICAL_RESOLUTION_REQUIRED:'缺少有效的独立审核通过记录',RESOLUTION_INPUTS_CHANGED:'审核后的证据或版本已变化',DISPUTED_HISTORICAL_ACCEPTANCE_REQUIRED:'该旧修订没有可恢复的暂停采信',RECONCILIATION_NOT_REQUIRED:'历史审核状态已变化',HISTORICAL_INTERPRETATION_REQUIRED:'尚未固定历史端点解释',MIGRATION_REVIEW_REQUIRED:'来源仍在迁移待审核区',NOT_FOUND:'相关记录已不可用'};
 const explain=values=>(values||[]).map(key=>blockers[key]||'其他条件尚未满足，请重新核对记录').join('、');
 body.append(e('p','历史报告是提案。独立审核只改变指定旧修订的审核；恢复采信还需单独检查和确认，不改写当前 L2。'),notice,rows);
 const more=button('加载更多历史复核',()=>load(false));more.hidden=true;
 body.append(button('刷新历史复核',()=>load(true)),more);
 async function load(reset){
  if(!active()||busy)return;busy=true;const token=++epoch;more.disabled=true;
  if(reset){rows.replaceChildren();after=undefined;more.hidden=true;}
  notice.textContent='正在读取历史复核。';
  try{
   const result=await call('historical_review_list',{limit:25,...(assertionId?{assertion_id:assertionId}:{}),...(after?{after}:{})});
   if(!active()||token!==epoch)return;
   for(const item of result.items){
    const card=e('article',undefined,'card'),detail=e('div');let request=0;
    const owns=serial=>active()&&token===epoch&&request===serial;
    async function read(name){if(!active()||token!==epoch)return;const serial=++request;detail.replaceChildren(e('p','正在读取；先前结果不作为本次依据。'));
     try{const value=await call(name,{job_id:item.job_id});return owns(serial)?{value,serial}:undefined;}
     catch{if(owns(serial))detail.replaceChildren(e('p','读取失败，请重试；不能据此判断没有记录或已经处理。'));}
    }
    function field(parent,label,tag='input'){const wrap=e('label',label),input=e(tag);input.setAttribute('aria-label',label);wrap.append(input);parent.append(wrap);return input;}
    function command(parent,name,parameters,inputs,valid,serial,label){
     const status=e('p');let frozen=null,inFlight=false;
     const submit=button(label,async()=>{
      if(!owns(serial)||inFlight)return;
      if(!frozen){try{valid();frozen={...parameters(),operation_id:operationId()};}catch(error){status.textContent=error.message;return;}for(const input of inputs)input.disabled=true;}
      inFlight=true;submit.disabled=true;status.textContent='正在提交；不要将请求发出视为成功。';
      try{const receipt=await call(name,{job_id:item.job_id,...frozen});if(!owns(serial))return;
       if(receipt?.job_id!==item.job_id||receipt.current_l2_changed!==false||
         (name==='historical_review_resolve'?(receipt.assessment_applied!==true||receipt.assertion_id!==item.assertion_id||receipt.assertion_revision!==item.assertion_revision||receipt.acceptance_restored!==false):
          (receipt.acceptance_restored!==true||receipt.acceptance?.assertion_id!==item.assertion_id||receipt.acceptance?.accepted_revision!==item.assertion_revision||receipt.acceptance?.status!=='accepted')))throw Error('CLIENT_RESPONSE_INVALID');
       const audit=e('details');audit.append(e('summary','查看审计回执'),e('pre',JSON.stringify(receipt,null,2)));
       parent.replaceChildren(e('p',name==='historical_review_resolve'?`历史第 ${item.assertion_revision} 版审核已记录；采信未自动恢复。`:`历史第 ${item.assertion_revision} 版采信已恢复；当前 L2 保持独立。`),e('p','已取得本次操作的历史回执，请重新预览核对当前状态。'),audit);
      }catch{if(owns(serial)){status.textContent='未取得成功回执。可原样重试；修改内容前请重新打开预览。权限不足或版本变化也可能导致拒绝。';submit.textContent='原样重试本次提交';}}
      finally{inFlight=false;if(owns(serial))submit.disabled=false;}
     });parent.append(status,submit);
    }
    async function report(){const loaded=await read('historical_review_get');if(!loaded)return;const {value}=loaded;detail.replaceChildren();
     if(value.result?.content_suppressed){detail.append(e('p','报告来源已停止使用，内容已隐藏。'));return;}
     const proposal=value.result?.submission;
     if(!proposal){detail.append(e('p','没有可展示的历史报告；任务状态不等于知识已核实。'));return;}
     detail.append(e('p',`${outcomes[proposal.outcome]||'未知结论'} · 报告评分 ${proposal.confidence}，仅为提案。`),e('p',proposal.reason));
     for(const cite of proposal.citations||[])detail.append(e('p',`${cite.source_id} · 第 ${cite.source_revision} 版`),e('blockquote',cite.quote));
    }
    async function assess(){const loaded=await read('historical_review_resolution_preview');if(!loaded)return;const {value:preview,serial}=loaded;detail.replaceChildren();
     detail.append(e('p','须由报告作者以外、具备审核权限的身份核实原文后提交。报告评分不会自动填入审核置信度。'));
     if(preview.blockers?.length!==1||preview.blockers[0]!=='INDEPENDENT_RESOLUTION_REQUIRED'){
      detail.append(e('p','当前不能审核：'+explain(preview.blockers)));return;
     }
     let context;try{context=await call('historical_review_context',{job_id:item.job_id});}catch{if(owns(serial))detail.append(e('p','历史正文读取失败，未开放提交。'));return;}
     if(!owns(serial))return;
     if(context.assertion?.assertion_id!==item.assertion_id||context.assertion?.revision!==item.assertion_revision||!context.task_versions_current){detail.replaceChildren(e('p','历史版本不匹配或输入已变化，请重新复核。'));return;}
     const interpretation=e('details');interpretation.append(e('summary','查看端点解释与版本依据'),e('pre',JSON.stringify(context.assertion,null,2)));
     detail.append(e('h4',`审核历史第 ${item.assertion_revision} 版`),e('pre',context.assertion.body?.text||'该记录没有可展示的正文。'),interpretation);
     const status=field(detail,'独立审核结论','select');for(const [key,label] of [['','请选择'],['verified','已核实'],['rejected','否决']]){const option=e('option',label);option.value=key;status.append(option);}status.value='';
     const score=field(detail,'独立审核置信度');score.type='number';score.min=0;score.max=1;score.step=.01;
     const reason=field(detail,'审核依据（不要填写凭据）','textarea');const picks=[];
     for(const ref of context.assertion.evidence||[]){const pick=field(detail,`采用证据 ${ref.source_id} 第 ${ref.source_revision} 版`);pick.type='checkbox';picks.push({pick,ref});
      const sourceBox=e('div');let sourceRead=0;
      detail.append(button(`查看来源原文 ${ref.source_id} 第 ${ref.source_revision} 版`,async()=>{
       if(!owns(serial))return;const n=++sourceRead;sourceBox.replaceChildren(e('p','正在读取来源。'));
       try{const source=await call('source_get',{source_id:ref.source_id,source_revision:ref.source_revision});if(!owns(serial)||n!==sourceRead)return;
        sourceBox.replaceChildren(source.source_id===ref.source_id&&source.revision===ref.source_revision&&typeof source.content==='string'?e('pre',source.content):e('p','来源版本不匹配，未展示正文。'));
       }catch{if(owns(serial)&&n===sourceRead)sourceBox.replaceChildren(e('p','来源读取失败，请重新核实。'));}
      }),sourceBox);
     }
     const confirm=field(detail,'已核对历史正文、端点解释和来源原文');confirm.type='checkbox';
     command(detail,'historical_review_resolve',()=>({preview_digest:preview.preview_digest,status:status.value,confidence:Number(score.value),
      evidence:picks.filter(v=>v.pick.checked).map(v=>({source_id:v.ref.source_id,source_revision:v.ref.source_revision})),reason:reason.value.trim()}),
      [status,score,reason,confirm,...picks.map(v=>v.pick)],()=>{
       if(!confirm.checked||!['verified','rejected'].includes(status.value)||!score.value?.trim()||!Number.isFinite(Number(score.value))||Number(score.value)<0||Number(score.value)>1||!reason.value?.trim()||!picks.some(v=>v.pick.checked))throw Error('请明确填写结论、0–1 置信度、依据，选择证据并确认核对。');
      },serial,'提交独立历史审核');
    }
    async function restore(){const loaded=await read('historical_acceptance_preview');if(!loaded)return;const {value:preview,serial}=loaded;detail.replaceChildren();
     if(preview.ready!==true){detail.append(e('p','尚不能恢复采信：'+explain(preview.blockers)));return;}
     detail.append(e('p',`仅恢复历史第 ${item.assertion_revision} 版的暂停采信，不晋升当前 L2。`));
     const reason=field(detail,'恢复采信依据（不要填写凭据）','textarea'),confirm=field(detail,'确认恢复该旧修订的采信');confirm.type='checkbox';
     command(detail,'historical_acceptance_restore',()=>({preview_digest:preview.preview_digest,reason:reason.value.trim()}),[reason,confirm],()=>{
      if(!confirm.checked||!reason.value?.trim())throw Error('请填写恢复依据并确认旧修订。');
     },serial,'确认恢复历史采信');
    }
    card.append(e('h3',`${item.assertion_id||'未知知识'} · 历史第 ${item.assertion_revision??'?'} 版`),e('p',states[item.state]||'未知状态'));
    if(item.task_payload_valid)card.append(button('查看历史报告',report),button('独立审核历史提案',assess),button('预览历史采信恢复',restore));
    else card.append(e('p','任务数据不完整，不能按正常历史提案处理。'));
    card.append(detail);rows.append(card);
   }
   after=result.next_after;more.hidden=!result.has_more;notice.textContent=rows.children.length?'按任务 ID 分页；保存状态不代表仍可采信。':'没有历史复核任务。';
  }catch{if(active()&&token===epoch)notice.textContent='历史任务读取失败，请重试；不代表没有任务。';}
  finally{busy=false;if(active())more.disabled=false;}
 }
 await load(true);
}
