/* Read saved extraction proposals only. Never enqueue, approve or create identities. */
export async function renderExtractionReviews({body,call,element:e,button,active,openKnowledge}){
 const reasons={ENTITY_ID_UNRESOLVED:'实体未解析：模型引用了未提供的实体 ID',NEAR_DUPLICATE:'与已有文本知识近似，等待确认',IDENTITY_AMBIGUOUS:'身份或有效时间与当前知识不一致'};
 body.append(e('p','这里只展示原任务保留的未入库提案。任务完成不等于全部入库；后续是否已人工处理尚未跟踪，原报告不会被改写。'));
 const notice=e('p'),rows=e('div'),more=button('加载更多保留提案',()=>load(false));let after,busy=false;
 body.append(button('刷新保留提案列表',()=>load(true)),notice,rows,more);more.hidden=true;
 const versions=new WeakMap();
 async function read(name,args,parent,validate){if(!active())return;const token=(versions.get(parent)||0)+1;versions.set(parent,token);parent.replaceChildren(e('p','正在读取归档记录。'));
  try{const result=await call(name,args);if(!active()||versions.get(parent)!==token)return;if(!validate(result))throw Error('Mismatched archive');parent.replaceChildren();return result;
  }catch{if(active()&&versions.get(parent)===token)parent.replaceChildren(e('p','记录读取失败或引用不匹配，请重试；旧内容未保留为最新结果。'));}
 }
 async function source(item,parent){const value=await read('source_get',{source_id:item.source_id,source_revision:item.source_revision},parent,r=>r?.source_id===item.source_id&&r.revision===item.source_revision&&typeof r.content==='string');if(value)parent.append(e('p','归档来源原文，不代表当前来源仍然有效或已核实。'),e('pre',value.content));}
 async function report(item,parent){const job=await read('extraction_get',{job_id:item.id},parent,r=>r?.id===item.id&&r.kind==='knowledge.extract'&&r.payload?.source_id===item.source_id&&r.payload.source_revision===item.source_revision&&Array.isArray(r.result?.review));if(!job)return;
  parent.append(e('p','已保存结果；不是当前输入或审核解决状态。'));
  for(const proposal of job.result.review){const section=e('article',undefined,'card'),data=proposal.proposal;
   section.append(e('h4',`提案 ${proposal.ordinal+1} · ${reasons[proposal.reason]||'其他保留原因'}`));
   if(data?.body){section.append(e('pre',data.body.text??''));if(data.body.predicate)section.append(e('p','关系：'+data.body.predicate));}
   if(data?.evidence?.quote)section.append(e('p','原提取引用片段'),e('pre',data.evidence.quote));
   for(const id of proposal.candidate_ids||[])section.append(button('查看近似知识 '+id,()=>{if(active())openKnowledge(id);}));
   parent.append(section);
  }
  if(!job.result.review.length)parent.append(e('p','此保存结果没有保留提案，不代表已批准。'));
 }
 async function load(reset){if(!active()||busy)return;busy=true;more.disabled=true;if(reset){after=undefined;more.hidden=true;rows.replaceChildren();notice.textContent='正在读取保留提案列表。';}
  try{const result=await call('extraction_list',{needs_review:true,state:'succeeded',limit:25,...(after?{after}:{})});if(!active())return;
   for(const item of result.items){const card=e('article',undefined,'card'),detail=e('div');card.append(e('h3',`提取任务 · ${item.id}`),e('p',`已入库 ${item.ingested_count} 条 · 原报告保留 ${item.review_count} 条提案`),e('p',`来源 ${item.source_id} · 第 ${item.source_revision} 版`),button('查看保留提案',()=>report(item,detail)),button('查看对应归档来源',()=>source(item,detail)),detail);rows.append(card);}
   after=result.next_after;more.hidden=!result.has_more;notice.textContent=rows.children.length?'按任务 ID 分页；不是时间排序或当前待办已解决状态。':'没有匹配的已保存保留提案；不代表全部知识已核实。';
  }catch{if(active())notice.textContent='保留提案列表读取失败，请重试；不代表没有待审核内容。';}
  finally{busy=false;if(active())more.disabled=false;}
 }
 await load(true);
}
