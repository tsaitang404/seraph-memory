/* Read-only Agent context preview. No browser persistence or implicit delivery. */
export async function renderMemoryContext({body,call,element:e,button,active,scopeId}){
 const field=(label,value,type='text')=>{const l=e('label',label),n=e('input');n.type=type;n.value=value;n.setAttribute('aria-label',label);l.append(n);body.append(l);return n;};
 const check=(parent,label,checked=false)=>{const l=e('label',label),n=e('input');n.type='checkbox';n.checked=checked;n.setAttribute('aria-label',label);l.append(n);parent.append(l);return n;};
 body.append(e('p','组合当前账号的画像、所选工作缓存与相关知识。这里只读预览，不生成摘要、不写文件，也不表示 Agent 已加载。'));
 const task=field('当前任务或查找关键词',''),budget=field('内容预算（字符）',8000,'number');task.maxLength=500;budget.min=64;budget.max=100000;
 const profile=check(body,'包含当前账号选中的画像',true),candidate=check(body,'包含 L2 候选知识（待查实）');
 const pins=check(body,'包含固定加载知识',true),resident=check(body,'优先使用已有常驻摘要（模型草稿）',true);
 pins.addEventListener('input',()=>{resident.disabled=!pins.checked;});
 const limit=field('每层知识候选上限',20,'number');limit.min=1;limit.max=50;
 const choices=e('div'),catalog=e('p'),status=e('p'),output=e('div');body.append(e('h3','选择工作缓存（最多 20 份）'),e('p','不勾选时只组合画像与知识。画像管理的缓存由平台排除，避免重复加载。'),choices,catalog);
 const selected=new Map();let after,listing=false,serial=0,busy=false;
 const fingerprint=()=>JSON.stringify({task:task.value.trim(),cache_ids:[...selected].filter(([,n])=>n.checked).map(([id])=>id),budget_chars:Number(budget.value),include_profile:profile.checked,include_l2:candidate.checked,include_pins:pins.checked,include_resident_summary:resident.checked,knowledge_limit:Number(limit.value)});
 const invalidate=()=>{serial++;output.replaceChildren();status.textContent='条件已变化，请重新预览。';};
 for(const n of [task,budget,profile,candidate,pins,resident,limit])n.addEventListener('input',invalidate);
 const more=button('加载更多工作缓存',load);body.append(more,button('重新读取缓存目录',async()=>{if(listing||!active())return;after=undefined;selected.clear();choices.replaceChildren();invalidate();await load();}));
 const build=button('预览 Agent 上下文',async()=>{
  if(!active()||busy)return;
  const captured=fingerprint(),args=JSON.parse(captured),token=++serial;
  output.replaceChildren();
  if(!args.task||[...args.task].length>500||!Number.isInteger(args.budget_chars)||args.budget_chars<64||args.budget_chars>100000||!Number.isInteger(args.knowledge_limit)||args.knowledge_limit<1||args.knowledge_limit>50||args.cache_ids.length>20){status.textContent='请填写任务，选择最多 20 份缓存，并检查预算及候选上限。';return;}
  busy=true;build.disabled=true;status.textContent='正在读取当前版本并组合上下文。';
  try{
   const r=await call('memory_context_build',args);
   if(!active()||token!==serial||captured!==fingerprint())return;
   validate(r,args,scopeId);
   status.textContent=`已装入 ${r.items.length} 项 · ${r.budget.used} / ${r.budget.limit} 字符。仅是当前版本的只读预览，复用前请重新读取。`;
   output.append(e('p','字符预算只计算正文，不是模型 token 数或整个响应大小。知识检索使用关键词，不代表已找到全部相关资料。'));
   if(!r.budget_selection_complete)output.append(e('p','部分选定资料或检索候选未装入；请查看下方原因，或调整预算和查询。'));
   if(r.resident_summary?.used)output.append(e('p','已使用已有模型草稿。引用表示出处，不证明语义正确或完整；可关闭优先使用摘要以读取原知识。'));
   else if(r.resident_summary?.reason==='CHARACTER_BUDGET')output.append(e('p','摘要放不进本次预算，已按原固定知识尝试装入。'));
   else if(['stale','failed','superseded','pending'].includes(r.resident_summary?.state))output.append(e('p','常驻摘要暂不可用，已按当前仍有效的固定知识尝试装入。'));
   const labels={resident_summary:'常驻摘要 · 模型草稿',profile:'用户画像',L1:'工作缓存',L3:'长期知识',L2:'候选知识 · 待查实'};
   for(const item of r.items){const card=e('article',undefined,'card');card.append(e('h3',labels[item.section]+(item.pinned?' · 固定加载':'')+(item.path?' · '+item.path:item.name?' · '+item.name:'')),e('pre',item.content));
    if(item.section==='L2'||item.section==='L3')card.append(e('p',`置信度：${item.confidence===null?'未知':item.confidence} · ${item.section==='L2'?'不能当作已确认事实':'已接受的知识版本'}`));
    if(item.credential_lines_masked)card.append(e('p','含凭据样式的行已隐藏。'));
    const detail=e('details');detail.append(e('summary','来源与版本'),e('pre',JSON.stringify(item.ref,null,2)));if(item.knowledge_references)detail.append(e('p','摘要引用的知识版本；不代表语义完整覆盖。'),e('pre',JSON.stringify(item.knowledge_references,null,2)));if(item.evidence)detail.append(e('p',`附带证据 ${item.evidence_count} 条${item.evidence_refs_truncated?'（仅展示部分引用）':''}`),e('pre',JSON.stringify(item.evidence,null,2)));card.append(detail);output.append(card);
   }
   if(!r.items.length)output.append(e('p','本次没有装入内容，不代表没有记忆或知识。'));
   for(const item of r.omitted)output.append(e('p',(item.reason==='PIN_STALE_OR_UNAVAILABLE'?'固定引用已变化或不再可用，未装入旧正文：':item.reason==='CHARACTER_BUDGET'?'正文放不下，已保留整条未装入：':'由画像配置单独管理，未重复装入：')+JSON.stringify(item.ref)));
   for(const search of r.searches)output.append(e('p',`${search.layer}：匹配 ${search.total} 条，本次读取 ${search.selected_candidates} 条${search.more_available?'；还有未读取的候选':''}。`));
  }catch{if(active()&&token===serial){output.replaceChildren();status.textContent='上下文读取失败或版本引用不匹配，请重新预览；没有写入文件或提交知识。';}}
  finally{busy=false;if(active())build.disabled=false;}
 });body.append(build,status,output);
 async function load(){if(!active()||listing)return;listing=true;more.disabled=true;
  try{const r=await call('memory_cache_list',{limit:50,...(after?{after}:{})});if(!active())return;
   if(!Array.isArray(r?.items)||r.items.length>50||r.items.some(v=>typeof v.id!=='string'||typeof v.name!=='string')||typeof r.has_more!=='boolean'||(r.has_more&&(typeof r.next_after!=='string'||!r.next_after||r.next_after===after)))throw Error('Invalid cache page');
   for(const item of r.items)if(!selected.has(item.id)){const n=check(choices,item.name);n.addEventListener('input',invalidate);selected.set(item.id,n);}
   after=r.next_after;more.hidden=!r.has_more;catalog.textContent=`已读取 ${selected.size} 份缓存${r.has_more?'，还有未读取的缓存，可继续加载':''}。`;
  }catch{if(active()){more.hidden=false;catalog.textContent='缓存目录读取失败，可重试；当前选择不代表完整目录。';}}
  finally{listing=false;if(active())more.disabled=false;}
 }
 await load();
}
function validate(r,args,scopeId){
 const integer=v=>Number.isSafeInteger(v)&&v>=1;
 if(!['seraph.memory-context/1','seraph.memory-context/2'].includes(r?.schema)||r.scope_id!==scopeId||r.read_only!==true||r.model_called!==false||r.generated_summary!==false||r.host_files_changed!==false||r.agent_load_confirmed!==false||r.requires_refresh_before_reuse!==true||r.budget?.unit!=='unicode_characters'||r.budget.content_only!==true||r.budget.limit!==args.budget_chars||!Number.isInteger(r.budget.used)||r.budget.used<0||r.budget.used>args.budget_chars||typeof r.budget_selection_complete!=='boolean'||!Array.isArray(r.items)||r.items.length>1140||!Array.isArray(r.omitted)||r.omitted.length>1140||!Array.isArray(r.searches)||r.searches.length>2)throw Error('Invalid context');
 const drafts=r.items.filter(v=>v.section==='resident_summary');
 if(r.schema==='seraph.memory-context/2'){
  const meta=r.resident_summary;
  if(!args.include_resident_summary||!meta||!['disabled','missing','pending','failed','superseded','cancelled','stale','ready'].includes(meta.state)||typeof meta.used!=='boolean'||drafts.length!==(meta.used?1:0)||(meta.used&&meta.state!=='ready'))throw Error('Invalid resident state');
 }else if(drafts.length||r.resident_summary!==undefined)throw Error('Unexpected resident metadata');
 let used=0;
 for(const item of r.items){const ref=item.ref;if(typeof item.content!=='string'||item.characters!==[...item.content].length||!ref||!integer(ref.revision)||item.untrusted_content!==true)throw Error('Invalid item');used+=item.characters;
  if(item.section==='resident_summary'){if(r.schema!=='seraph.memory-context/2'||!args.include_pins||!args.include_resident_summary||typeof ref.job_id!=='string'||item.authority!=='model_candidate'||item.origin!=='model_candidate'||item.independent_evidence!==false||item.truth_assessed!==false||item.semantic_coverage_verified!==false||!Array.isArray(item.knowledge_references)||!item.knowledge_references.length||item.knowledge_references.length>20||item.knowledge_references.some(v=>typeof v.assertion_id!=='string'||!integer(v.assertion_revision)||!integer(v.acceptance_revision)))throw Error('Unexpected resident draft');if(new Set(item.knowledge_references.map(v=>JSON.stringify([v.assertion_id,v.assertion_revision,v.acceptance_revision]))).size!==item.knowledge_references.length)throw Error('Duplicate resident reference');}
  else if(item.section==='profile'){if(!args.include_profile||typeof ref.file_id!=='string')throw Error('Unexpected profile');}
  else if(item.section==='L1'){if(!args.cache_ids.includes(ref.cache_id)||typeof ref.source_id!=='string'||!integer(ref.source_revision))throw Error('Unexpected cache');}
  else if(item.section==='L2'||item.section==='L3'){if(typeof ref.assertion_id!=='string'||!integer(item.current_revision)||item.current_revision<ref.revision||(item.section==='L2'&&!args.include_l2)||(item.pinned===true&&!args.include_pins)||(item.section==='L3'&&!integer(item.acceptance_revision))||(item.confidence!==null&&(!Number.isFinite(item.confidence)||item.confidence<0||item.confidence>1)))throw Error('Unexpected knowledge');}
  else throw Error('Unknown section');
 }
 if(used!==r.budget.used||r.omitted.some(v=>!v.ref||!['CHARACTER_BUDGET','PROFILE_CONFIGURATION','PIN_STALE_OR_UNAVAILABLE'].includes(v.reason))||r.searches.some(v=>!['L2','L3'].includes(v.layer)||(v.layer==='L2'&&!args.include_l2)||!Number.isInteger(v.total)||v.total<0||!Number.isInteger(v.selected_candidates)||v.selected_candidates<0||v.selected_candidates>args.knowledge_limit||typeof v.more_available!=='boolean'))throw Error('Invalid context budget');
}
