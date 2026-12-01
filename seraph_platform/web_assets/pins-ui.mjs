/* Caller-private L3 selection. Stable retries never pretend a receipt is current state. */
const key=r=>JSON.stringify([r.assertion_id,r.assertion_revision,r.acceptance_revision]);
const validRef=r=>r&&typeof r.assertion_id==='string'&&r.assertion_id.length>0&&Number.isSafeInteger(r.assertion_revision)&&r.assertion_revision>0&&Number.isSafeInteger(r.acceptance_revision)&&r.acceptance_revision>0;
const confidence=v=>v===null||(Number.isFinite(v)&&v>=0&&v<=1);
export async function renderContextPins({body,call,element:e,button,active,scopeId}){
 const controls=[],track=n=>(controls.push(n),n),btn=(label,fn)=>track(button(label,fn));
 const field=(label)=>{const l=e('label',label),n=track(e('input'));n.setAttribute('aria-label',label);l.append(n);body.append(l);return n;};
 body.append(e('p','为当前账号选择最多 20 条已接受知识，按清单顺序固定加载。只保存已有知识的版本引用，不改变采信或写 Agent 文件；失效项不会返回旧正文。'));
 const state=e('p'),rows=e('div'),status=e('p'),preview=e('div'),searchRows=e('div'),searchStatus=e('p');
 let base=null,draft=[],originalKeys=[],draftButtons=[],searchButtons=[],readSerial=0,searchSerial=0,searchGeneration=0,draftRender=0,cursor,searchQuery='',reading=false,searching=false,locked=false,draftVersion=0;
 const invalidate=()=>{draftVersion++;preview.replaceChildren();};
 const lock=value=>{locked=value;for(const n of [...controls,...draftButtons,...searchButtons])n.disabled=value;};
 const refText=ref=>`${ref.assertion_id} · 知识第 ${ref.assertion_revision} 版 · 采信第 ${ref.acceptance_revision} 版`;
 const details=ref=>{const d=e('details');d.append(e('summary','版本引用'),e('p',refText(ref)));return d;};
 function renderDraft(){const renderToken=++draftRender;rows.replaceChildren();draftButtons=[];state.textContent=base===null?'尚未读到当前清单，不能保存。':`读取时清单第 ${base} 版 · 已选 ${draft.length} / 20 条`;
  draft.forEach((item,index)=>{const card=e('article',undefined,'card');card.append(e('h3',`固定项 ${index+1}`),item.stale?e('p','原引用已变化或不再可用。可移除，或搜索并明确选择新的采信版本。'):e('pre',item.text),details(item.ref));
   const remove=button('移除固定项 '+(index+1),()=>{if(!active()||locked||base===null||renderToken!==draftRender)return;draft.splice(index,1);invalidate();renderDraft();});remove.disabled=locked||base===null;draftButtons.push(remove);card.append(remove);
   for(const [delta,label] of [[-1,'上移'],[1,'下移']]){const move=button(label+'固定项 '+(index+1),()=>{if(!active()||locked||base===null||renderToken!==draftRender)return;const next=index+delta;if(next<0||next>=draft.length)return;[draft[index],draft[next]]=[draft[next],draft[index]];invalidate();renderDraft();});move.disabled=locked||base===null||index+delta<0||index+delta>=draft.length;draftButtons.push(move);card.append(move);}rows.append(card);
  });if(!draft.length&&base!==null)rows.append(e('p','当前清单为空。可搜索已接受知识加入；不会自动选择候选。'));
 }
 const refresh=btn('重新读取清单（放弃未保存修改）',load);body.append(refresh,state,rows);
 const reason=field('清单修改理由');reason.maxLength=1500;
 body.append(btn('预览清单变更',()=>{
  if(!active()||locked||base===null)return;invalidate();const version=draftVersion;
  if(draft.some(v=>v.stale)){status.textContent='请先移除或更新失效引用，再预览保存。';return;}
  if(JSON.stringify(draft.map(v=>key(v.ref)))===JSON.stringify(originalKeys)){status.textContent='当前选择没有变化，无需保存。';return;}
  if(!reason.value?.trim()){status.textContent='请填写清单修改理由。';return;}
  const refs=draft.map(v=>structuredClone(v.ref)),expected=base,why=reason.value.trim();
  preview.append(e('h3','待保存的固定清单'),e('p',refs.length?`共 ${refs.length} 条，将按以下顺序固定加载；原清单历史继续保留。`:'将清空当前固定清单；原历史和知识仍保留。'));
  for(const item of draft)preview.append(e('pre',item.text),details(item.ref));
  preview.append(e('p','理由：'+why));let args,busy=false,done=false;
  const confirm=button('确认保存固定清单',async()=>{
   if(!active()||version!==draftVersion||busy||done)return;
   if(!args){args={references:refs,expected_revision:expected,reason:why,operation_id:crypto.randomUUID()};lock(true);}
   busy=true;confirm.disabled=true;
   try{const result=await call('context_pins_set',structuredClone(args));if(!active()||version!==draftVersion)return;
    if(result?.revision!==expected+1||result.selection_recorded!==true||result.knowledge_changed!==false||result.host_files_changed!==false||!Array.isArray(result.references)||JSON.stringify(result.references.map(key))!==JSON.stringify(refs.map(key)))throw Error('Unconfirmed selection');
    done=true;status.textContent='原保存操作已记录。请重新读取当前清单；历史回执不代表之后没有其他修改。';refresh.disabled=false;
   }catch(error){if(!active()||version!==draftVersion)return;
    if(['REVISION_CONFLICT','CONTEXT_PIN_UNAVAILABLE','NOT_FOUND','FORBIDDEN','INSUFFICIENT_SCOPE','SCOPE_FROZEN','SCOPE_RECOVERY_REQUIRED','CREDENTIAL_CONTENT','INPUT_INVALID'].includes(error.message)){done=true;base=null;status.textContent='清单或知识版本已变化、内容不合规或缺少权限。请重新读取清单再操作。';refresh.disabled=false;}
    else{status.textContent='保存结果尚未确认。可原样重试；理由、版本引用和操作标识保持不变。';confirm.textContent='重试原固定清单请求';}
   }finally{busy=false;if(active())confirm.disabled=done;}
  });preview.append(confirm);
 }),status,preview);
 reason.addEventListener('input',()=>{if(!locked)invalidate();});
 body.append(e('h3','查找已接受知识'));
 const query=field('知识关键词');query.maxLength=500;
 query.addEventListener('input',()=>{if(locked)return;searchSerial++;searchGeneration++;cursor=undefined;searchRows.replaceChildren();searchButtons=[];more.hidden=true;searchStatus.textContent='关键词已变化，请重新查找。';});
 const search=btn('查找可固定的知识',()=>find(true)),more=btn('加载更多可固定知识',()=>find(false));more.hidden=true;body.append(search,more,searchStatus,searchRows);
 async function load(){if(!active()||reading)return;reading=true;const token=++readSerial;searchSerial++;searchGeneration++;searchRows.replaceChildren();searchButtons=[];cursor=undefined;more.hidden=true;invalidate();base=null;draft=[];lock(true);renderDraft();status.textContent='正在读取当前清单与有效版本。';
  try{const result=await call('context_pins_inspect',{});if(!active()||token!==readSerial)return;validateInspection(result,scopeId);base=result.revision;originalKeys=result.references.map(key);
   const items=new Map(result.items.map(v=>[key(v.reference),v]));draft=result.references.map(ref=>{const item=items.get(key(ref));return {ref:structuredClone(ref),stale:!item,text:item?.text};});
   reason.value='';lock(false);renderDraft();status.textContent='已读取当前清单；只有明确确认保存才会产生新修订。';
  }catch{if(active()&&token===readSerial){base=null;draft=[];renderDraft();status.textContent='清单读取失败或版本引用不匹配，不能据此判断清单为空。';refresh.disabled=false;}}
  finally{reading=false;}
 }
 async function find(reset){if(!active()||locked||searching)return;const value=query.value?.trim();if(!value||[...value].length>500){searchStatus.textContent='请填写 1–500 字符的知识关键词。';return;}
  if(reset){searchGeneration++;cursor=undefined;searchQuery=value;searchRows.replaceChildren();searchButtons=[];more.hidden=true;}else if(value!==searchQuery)return;
  const token=++searchSerial,searchVersion=searchGeneration;searching=true;search.disabled=more.disabled=true;const oldCursor=cursor;
  try{const result=await call('memory_search',{query:value,layer:'L3',limit:10,...(oldCursor?{cursor:oldCursor}:{})});if(!active()||locked||token!==searchSerial||value!==query.value.trim())return;validateSearch(result,oldCursor);
   for(const record of result.items){const ref={assertion_id:record.assertion_id,assertion_revision:record.revision,acceptance_revision:record.acceptance_revision},card=e('article',undefined,'card');card.append(e('pre',record.body.text),e('p',`置信度：${record.confidence===null?'未知':record.confidence}`),details(ref));
    const choose=button('选择此采信版本',()=>{if(!active()||locked||base===null||searchVersion!==searchGeneration||value!==query.value.trim())return;const index=draft.findIndex(v=>v.ref.assertion_id===ref.assertion_id);if(index<0&&draft.length>=20){status.textContent='最多固定 20 条，请先移除或替换。';return;}if(index>=0&&key(draft[index].ref)!==key(ref)){status.textContent='将该固定项更新为明确选择的采信版本；仍需预览并确认保存。';}const selected={ref:structuredClone(ref),text:record.body.text,stale:false};if(index<0)draft.push(selected);else draft[index]=selected;invalidate();renderDraft();});choose.disabled=locked;searchButtons.push(choose);card.append(choose);searchRows.append(card);
   }
   cursor=result.next_cursor;more.hidden=!cursor;searchStatus.textContent=result.total?`匹配 ${result.total} 条；只展示已接受且当前可召回的版本${cursor?'，可继续加载':''}。`:'没有匹配的已接受知识，不代表没有记忆或候选。';
  }catch{if(active()&&token===searchSerial){searchGeneration++;searchRows.replaceChildren();searchButtons=[];more.hidden=true;searchStatus.textContent='知识读取失败或版本引用不匹配，请重新查找。';}}
  finally{searching=false;if(active()&&!locked){search.disabled=more.disabled=false;}}
 }
 await load();
}
function validateInspection(r,scope){
 if(r?.schema!=='seraph.context-pins/1'||r.scope_id!==scope||!Number.isSafeInteger(r.revision)||r.revision<0||r.read_only!==true||r.current_eligibility_checked!==true||r.knowledge_changed!==false||r.host_files_changed!==false||!Array.isArray(r.references)||r.references.length>20||r.references.some(v=>!validRef(v))||new Set(r.references.map(v=>v.assertion_id)).size!==r.references.length||!Array.isArray(r.items)||!Array.isArray(r.omitted)||r.items.length+r.omitted.length!==r.references.length)throw Error('Invalid selection');
 const expected=new Map(r.references.map(v=>[v.assertion_id,v])),seen=new Set();
 for(const item of r.items){if(!validRef(item.reference)||typeof item.text!=='string'||!confidence(item.confidence)||!Number.isSafeInteger(item.current_revision)||item.current_revision<item.reference.assertion_revision||key(item.reference)!==key(expected.get(item.reference.assertion_id)||{})||seen.has(item.reference.assertion_id))throw Error('Invalid eligible version');seen.add(item.reference.assertion_id);}
 for(const item of r.omitted){const ref=expected.get(item.ref?.assertion_id);if(!ref||seen.has(ref.assertion_id)||item.reason!=='PIN_STALE_OR_UNAVAILABLE'||item.ref.revision!==ref.assertion_revision)throw Error('Invalid stale reference');seen.add(ref.assertion_id);}
}
function validateSearch(r,oldCursor){
 if(r?.layer!=='L3'||!Array.isArray(r.items)||r.items.length>10||!Number.isSafeInteger(r.total)||r.total<r.items.length||(r.next_cursor!==null&&(typeof r.next_cursor!=='string'||!r.next_cursor||r.next_cursor===oldCursor))||r.items.some(v=>!validRef({assertion_id:v.assertion_id,assertion_revision:v.revision,acceptance_revision:v.acceptance_revision})||v.layer!=='L3'||typeof v.body?.text!=='string'||!confidence(v.confidence)))throw Error('Invalid L3 page');
}
