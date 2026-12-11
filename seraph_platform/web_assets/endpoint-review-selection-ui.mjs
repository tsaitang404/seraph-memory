// Existing review sources only. Templates and local inspections never approve writes.
export function equalReviewValue(a,b,depth=0){
 if(a===b)return true;
 if(depth>8||!a||!b||typeof a!=='object'||typeof b!=='object'||Array.isArray(a)!==Array.isArray(b))return false;
 const keys=Object.keys(a);return keys.length===Object.keys(b).length&&keys.every(k=>Object.hasOwn(b,k)&&equalReviewValue(a[k],b[k],depth+1));
}
const id=v=>typeof v==='string'&&v.length>0&&v.length<=200;
const positive=v=>Number.isSafeInteger(v)&&v>0;
const hash=v=>typeof v==='string'&&/^[0-9a-f]{64}$/.test(v);
const fields=v=>Array.isArray(v)&&v.length>0&&v.length<=2&&v.every(x=>['subject_id','object_entity_id'].includes(x))&&new Set(v).size===v.length;
export function validEndpointReferences(refs){
 if(!Array.isArray(refs)||refs.length>1000)return false;
 const seen=new Set();return refs.every(r=>{const key=JSON.stringify([r?.assertion_id,r?.assertion_revision]);
  if(!r||Object.keys(r).sort().join(',')!=='assertion_id,assertion_revision,fields,source_id,source_revision'||!id(r.assertion_id)||!positive(r.assertion_revision)||!id(r.source_id)||!positive(r.source_revision)||!fields(r.fields)||seen.has(key))return false;
  seen.add(key);return true;});
}
export function freezeEndpointReferences(refs){
 if(!validEndpointReferences(refs))throw Error('CLIENT_RESPONSE_INVALID');
 return Object.freeze(refs.map(r=>Object.freeze({...r,fields:Object.freeze([...r.fields].sort())})).sort((a,b)=>a.assertion_id<b.assertion_id?-1:a.assertion_id>b.assertion_id?1:a.assertion_revision-b.assertion_revision));
}

export function renderEndpointReviewSelection({box,plan,scopeId,target,selected,drafts=selected,e,field,action,call,message,recheck,onDirty=()=>{}}){
 const data=plan.knowledge_endpoint_reviews;
 if(data===undefined){if(selected!==undefined)throw Error('CLIENT_RESPONSE_INVALID');return {current:()=>true,controls:[]};}
 if(data?.schema!=='seraph.entity-merge-endpoint-reviews/1'||data.complete!==true||!Array.isArray(data.items)||data.items.length>1000||!Array.isArray(data.historical_preservation)||data.historical_preservation.length>1000||!Array.isArray(data.unavailable)||data.unavailable.length>1000||!Number.isSafeInteger(data.metadata_bytes)||data.metadata_bytes<0||data.metadata_bytes>524288||data.sources_created!==false||data.knowledge_accepted!==false||data.fixed_endpoint_migration_authorized!==false||data.execution_available!==false)throw Error('CLIENT_RESPONSE_INVALID');
 const seen=new Set();for(const item of data.items){const key=JSON.stringify([item?.assertion_id,item?.assertion_revision]),t=item?.review_template;
  if(!id(item?.assertion_id)||!positive(item.assertion_revision)||!fields(item.fields)||seen.has(key)||item.independent_verified_source_required!==true||item.review_is_approval!==false||t?.schema!=='seraph.current-endpoint-review/1'||t.scope_id!==scopeId||t.assertion_id!==item.assertion_id||t.assertion_revision!==item.assertion_revision||t.decision!=='reinterpret_fixed_endpoints'||t.knowledge_accepted!==false||t.identity_merge_authorized!==false||!hash(t.before_body_fingerprint)||!hash(t.before_meaning_digest)||!hash(t.proposed_body_fingerprint)||!t.endpoints||!equalReviewValue(Object.keys(t.endpoints).sort(),[...item.fields].sort())||!item.proposed_endpoints||Object.keys(item.proposed_endpoints).some(f=>!['subject_id','object_entity_id'].includes(f)||!id(item.proposed_endpoints[f]))||!plan.assertion_revisions.some(r=>r.assertion_id===item.assertion_id&&r.revision===item.assertion_revision&&r.current===true))throw Error('CLIENT_RESPONSE_INVALID');
  for(const f of item.fields){const p=t.endpoints[f];if(!id(p?.stored_entity_id)||!id(p.retained_entity_id)||p.target_entity_id!==target.entity_id||p.proposed_stored_entity_id!==target.entity_id||item.proposed_endpoints[f]!==target.entity_id||!positive(p.target_entity_revision)||p.target_entity_revision!==target.revision||!positive(p.retained_entity_revision)||!hash(p.target_resolution_digest))throw Error('CLIENT_RESPONSE_INVALID');}
  seen.add(key);
 }
 if(data.historical_preservation.some(r=>!id(r?.assertion_id)||!positive(r.assertion_revision)||typeof r.accepted!=='boolean'||r.action!=='preserve_historical_meaning')||data.unavailable.some(r=>!id(r?.assertion_id)||!positive(r.assertion_revision)||!['SOURCE_USE_BLOCKED','CREDENTIAL_CONTENT','MIGRATION_REVIEW_REQUIRED'].includes(r.reason)))throw Error('CLIENT_RESPONSE_INVALID');
 if(selected!==undefined){
  if(!validEndpointReferences(selected))throw Error('CLIENT_RESPONSE_INVALID');
  const checked=plan.reviewed_endpoint_migration;
  if(checked?.schema!=='seraph.reviewed-merge-endpoints/1'||!equalReviewValue(checked.references,selected)||!Array.isArray(checked.verified_versions)||!Array.isArray(checked.missing_versions)||checked.original_literal_keys_preserved!==true||checked.fixed_historical_meaning_rewritten!==false||checked.acceptance_transferred!==false||!equalReviewValue(checked.verified_versions,selected.map(r=>({assertion_id:r.assertion_id,assertion_revision:r.assertion_revision})))||plan.execution_available&&(checked.missing_versions.length||data.unavailable.length||selected.length!==data.items.length))throw Error('CLIENT_RESPONSE_INVALID');
 }else if(data.items.length&&plan.execution_available)throw Error('CLIENT_RESPONSE_INVALID');
 const visible=data.items.length||data.historical_preservation.length||data.unavailable.length||selected!==undefined||plan.blockers.some(v=>['CURRENT_INTERPRETATION_COPY_REVIEW_REQUIRED','RETAINED_KEY_OWNERSHIP_REVIEW_REQUIRED'].includes(v));
 if(!visible)return {current:()=>true,controls:[]};
 const controls=[],cards=[],status=e('p');let current=selected!==undefined;
 const section=e('section'),part={body:section,current:()=>box.current()&&box.body.contains(section)};box.body.append(section);
 section.append(e('h3','固定端点的逐条知识审核'),e('p','使用已有且已独立核实的审核来源。模板只说明审核范围；这里不会创建或认证来源，也不会把旧评分转给新版本。'),status);
 const dirty=()=>{current=false;status.textContent='来源选择已有变化，请重新核对逐条审核后再合并。';onDirty();};
 if(data.historical_preservation.length)section.append(e('p',`${data.historical_preservation.length} 份历史固定版本保留原含义，不按当前版本重写。`));
 for(const row of data.unavailable)section.append(e('p',`知识第 ${row.assertion_revision} 版目前无法提供审核模板，需先处理来源保护或隔离。`,'error'));
 for(const item of data.items){
  const card=e('article',undefined,'card'),cardBox={body:card,current:()=>part.current()&&section.contains(card)};section.append(card);
  card.append(e('h4',`知识第 ${item.assertion_revision} 版`),e('p',item.assertion_id,'muted'));
  for(const f of item.fields)card.append(e('p',`${f==='subject_id'?'主体':'目标'}：固定对象 ${item.review_template.endpoints[f].retained_entity_id} → ${target.name}`));
  const template=e('details');template.append(e('summary','查看精确审核模板'),e('pre',JSON.stringify(item.review_template,null,2)));card.append(template);
  const original=e('section'),source=e('section');let read=0,knowledgeRead=0;
  action(cardBox,'读取这条知识原文',async()=>{const ticket=++knowledgeRead;original.replaceChildren();const value=await call('knowledge_detail',{assertion_id:item.assertion_id,assertion_revision:item.assertion_revision});if(!cardBox.current()||ticket!==knowledgeRead)return;
   if(value?.record?.assertion_id!==item.assertion_id||value.record.revision!==item.assertion_revision||typeof value.protected_content!=='boolean'||typeof value.record.body?.text!=='string')throw Error('CLIENT_RESPONSE_INVALID');
   original.append(e(value.protected_content?'p':'pre',value.protected_content?'内容受保护，请先处理来源后再审核。':value.record.body.text));});card.append(original);
  const sourceId=field(cardBox,`审核来源编号 · ${item.assertion_id}`),version=field(cardBox,`审核来源版本 · ${item.assertion_id}`,'number');version.min='1';version.value='1';
  const prior=Array.isArray(drafts)&&drafts.find(r=>r.assertion_id===item.assertion_id&&r.assertion_revision===item.assertion_revision&&equalReviewValue([...r.fields].sort(),[...item.fields].sort()));
  if(prior){sourceId.value=prior.source_id;version.value=String(prior.source_revision);}
  sourceId.oninput=version.oninput=()=>{read++;source.replaceChildren();dirty();};controls.push(sourceId,version);cards.push({item,sourceId,version});
  action(cardBox,'读取这条审核来源',async()=>{const key=sourceId.value.trim(),revision=Number(version.value),ticket=++read;source.replaceChildren();if(!id(key)||!positive(revision)){message('请填写已有审核来源编号和有效版本。',true);return;}
   const active=()=>cardBox.current()&&ticket===read&&key===sourceId.value.trim()&&revision===Number(version.value);
   const body=await call('source_get',{source_id:key,source_revision:revision});if(!active())return;
   const proof=await call('source_attestation_get',{source_id:key});if(!active())return;
   if(body?.source_id!==key||body.revision!==revision||typeof body.content!=='string'||proof?.source_id!==key||!positive(proof.current_source_revision)||typeof proof.lineage?.model_derived!=='boolean'||typeof proof.lineage?.invalid_ancestor!=='boolean')throw Error('CLIENT_RESPONSE_INVALID');
   source.append(e('pre',body.content));let matches=false;try{matches=new TextEncoder().encode(body.content).length<=65536&&equalReviewValue(JSON.parse(body.content),item.review_template);}catch{}
   if(!matches||proof.status!=='verified'||proof.source_revision!==revision||proof.current_source_revision!==revision||proof.lineage.model_derived||proof.lineage.invalid_ancestor){dirty();source.append(e('p','来源与此版本模板不符，或当前未独立核实，不能据此合并。','error'));return;}
   source.append(e('p','已读取来源及核实状态；以平台重新核对和提交时的验证为准。'));});card.append(source);
 }
 const preserve=field(part,'保留旧版本固定含义与原始身份键','checkbox');preserve.checked=selected!==undefined;preserve.oninput=dirty;controls.push(preserve);
 status.textContent=current?'平台已按当前来源重新核对；修改选择后必须再次核对。':'请核对每条知识及已有来源，再读取完整合并计划。';
 action(part,'重新核对逐条审核',async()=>{if(data.unavailable.length||!preserve.checked){message('请先处理不可用的来源，并确认保留历史固定含义。',true);return;}
  const refs=cards.map(({item,sourceId,version})=>({assertion_id:item.assertion_id,assertion_revision:item.assertion_revision,fields:[...item.fields],source_id:sourceId.value.trim(),source_revision:Number(version.value)}));
  if(!validEndpointReferences(refs)){message('请填写每条知识的已有审核来源编号和有效版本。',true);return;}
  await recheck(freezeEndpointReferences(refs));});
 return {current:()=>current,controls};
}
