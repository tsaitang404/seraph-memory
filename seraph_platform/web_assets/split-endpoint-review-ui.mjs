// Existing independent decision sources only; local inspection grants no authority.
import {equalReviewValue as same,validEndpointReferences,freezeEndpointReferences} from './endpoint-review-selection-ui.mjs';
const id=v=>typeof v==='string'&&v.length>0&&v.length<=200;
const positive=v=>Number.isSafeInteger(v)&&v>0;
const hash=v=>typeof v==='string'&&/^[0-9a-f]{64}$/.test(v);
const fields=v=>Array.isArray(v)&&v.length>0&&v.length<=2&&new Set(v).size===v.length&&v.every(f=>['subject_id','object_entity_id'].includes(f));
const invalid=()=>{throw Error('CLIENT_RESPONSE_INVALID');};
export function inspectSplitEndpointReviews(plan,args,scope){
 const meta=plan.fixed_endpoint_reviews;
 if(meta===undefined){if(args.endpoint_reviews!==undefined)invalid();return null;}
 const selected=args.endpoint_reviews===undefined||args.endpoint_reviews===null?null:freezeEndpointReferences(args.endpoint_reviews);
 if(meta?.schema!=='seraph.split-fixed-endpoint-reviews/1'||meta.complete!==true||!Array.isArray(meta.items)||meta.items.length>1000||!Array.isArray(meta.verified)||meta.verified.length>1000||typeof meta.all_required_verified!=='boolean'||meta.historical_meaning_rewritten!==false||meta.sources_created!==false||meta.knowledge_accepted!==false||meta.authorization_granted!==false||!same(meta.references,selected))invalid();
 if(new TextEncoder().encode(JSON.stringify(meta)).length>2097152)invalid();
 const items=new Map();for(const item of meta.items){const key=JSON.stringify([item?.assertion_id,item?.assertion_revision]),t=item?.review_template;
  const current=plan.current_assertions.find(r=>r.assertion_id===item?.assertion_id&&r.revision===item?.assertion_revision);
  if(!id(item?.assertion_id)||!positive(item.assertion_revision)||!fields(item.fields)||items.has(key)||!current||t?.schema!=='seraph.current-endpoint-review/1'||t.scope_id!==scope||t.assertion_id!==item.assertion_id||t.assertion_revision!==item.assertion_revision||t.decision!=='reinterpret_fixed_endpoints'||t.knowledge_accepted!==false||t.identity_merge_authorized!==false||!hash(t.before_body_fingerprint)||t.before_body_fingerprint!==current.body_digest||!hash(t.before_meaning_digest)||t.before_meaning_digest!==current.before_meaning_digest||!hash(t.proposed_body_fingerprint)||!t.endpoints||!same(Object.keys(t.endpoints).sort(),[...item.fields].sort()))invalid();
  for(const f of item.fields){const endpoint=t.endpoints[f],route=args.routes?.find(r=>r.assertion_id===item.assertion_id&&r.expected_revision===item.assertion_revision&&r.field===f),target=args.targets.find(r=>r.entity_id===route?.target_entity_id),fixed=current.retained_endpoints?.[f];
   if(!route||!target||!fixed||endpoint?.stored_entity_id!==fixed.stored_entity_id||endpoint.retained_entity_id!==fixed.interpreted_entity_id||endpoint.target_entity_id!==target.entity_id||endpoint.proposed_stored_entity_id!==target.entity_id||endpoint.target_entity_revision!==target.expected_revision||!positive(endpoint.retained_entity_revision)||!hash(endpoint.target_resolution_digest))invalid();}
  items.set(key,item);
 }
 const seen=new Set(),actual=[];for(const row of meta.verified){const key=JSON.stringify([row?.assertion_id,row?.assertion_revision]),item=items.get(key),ref=row?.reference,proof=row?.proof;
  if(!item||seen.has(key)||!ref||Object.keys(ref).sort().join(',')!=='fields,source_id,source_revision'||!same(ref.fields,item.fields)||!validEndpointReferences([{assertion_id:row.assertion_id,assertion_revision:row.assertion_revision,...ref}])||proof?.source_id!==ref.source_id||proof.source_revision!==ref.source_revision||!same(proof.fields,ref.fields)||!positive(proof.attestation_revision)||!hash(proof.document_digest)||!hash(proof.source_state_digest)||!hash(proof.attestation_digest)||!Number.isSafeInteger(proof.review_bytes)||proof.review_bytes<0||proof.review_bytes>65536)invalid();
  seen.add(key);actual.push({assertion_id:row.assertion_id,assertion_revision:row.assertion_revision,...ref});
 }
 if(!same(freezeEndpointReferences(actual),selected||[])||meta.all_required_verified!==(seen.size===items.size)||plan.execution_available&&!meta.all_required_verified)invalid();
 return meta;
}
export function renderSplitEndpointReviews({box,plan,args,scopeId,e,field,action,call,message,recheck,drafts=args.endpoint_reviews}){
 const meta=inspectSplitEndpointReviews(plan,args,scopeId);if(!meta||!meta.items.length)return true;
 box.body.append(e('h3','逐条审核固定端点'),e('p','先核实固定含义的变更，再核实拆分后知识的依据。旧正文、固定含义和审批保留；此处只读取已有来源。'));
 if(meta.all_required_verified){
  for(const ref of meta.references)box.body.append(e('p',`知识 ${ref.assertion_id} · 第 ${ref.assertion_revision} 版，审核来源 ${ref.source_id} · 第 ${ref.source_revision} 版`));
  action(box,'修改固定端点审核来源',()=>recheck([]));return true;
 }
 const inspected=new Map();
 for(const item of meta.items){const card=e('article',undefined,'card'),part={body:card,current:()=>box.current()&&box.body.contains(card)};box.body.append(card);
  card.append(e('h4',`知识 ${item.assertion_id} · 第 ${item.assertion_revision} 版`));const details=e('details');details.append(e('summary','查看固定端点审核模板'),e('pre',JSON.stringify(item.review_template,null,2)));card.append(details);
  const key=field(part,`固定审核来源编号 · ${item.assertion_id}`),version=field(part,`固定审核来源版本 · ${item.assertion_id}`,'number'),output=e('section');version.min='1';version.value='1';card.append(output);let generation=0;
  const prior=validEndpointReferences(drafts)?drafts.find(r=>r.assertion_id===item.assertion_id&&r.assertion_revision===item.assertion_revision&&same([...r.fields].sort(),[...item.fields].sort())):null;if(prior){key.value=prior.source_id;version.value=String(prior.source_revision);}
  key.oninput=version.oninput=()=>{generation++;inspected.delete(item.assertion_id);output.replaceChildren();};
  action(part,'读取固定端点审核来源',async()=>{const sid=key.value.trim(),rev=Number(version.value),ticket=++generation;inspected.delete(item.assertion_id);output.replaceChildren();if(!id(sid)||!positive(rev)){message('请填写已有审核来源和有效版本。',true);return;}
   const active=()=>part.current()&&generation===ticket&&key.value.trim()===sid&&Number(version.value)===rev;
   const source=await call('source_get',{source_id:sid,source_revision:rev});if(!active())return;
   const proof=await call('source_attestation_get',{source_id:sid});if(!active())return;
   if(source?.source_id!==sid||source.revision!==rev||typeof source.content!=='string'||proof?.source_id!==sid)invalid();
   if(new TextEncoder().encode(source.content).length>65536){output.append(e('p','来源超出逐条审核的大小限制。'));return;}
   output.append(e('pre',source.content));let matches=false;try{matches=same(JSON.parse(source.content),item.review_template);}catch{}
   if(!matches||proof.status!=='verified'||proof.source_revision!==rev||proof.current_source_revision!==rev||proof.lineage?.model_derived!==false||proof.lineage?.invalid_ancestor!==false){output.append(e('p','来源与模板不符或未独立核实，不能继续。','error'));return;}
   inspected.set(item.assertion_id,{assertion_id:item.assertion_id,assertion_revision:item.assertion_revision,source_id:sid,source_revision:rev,fields:[...item.fields]});output.append(e('p','来源已读取，仍需由平台重新核对。'));
  });
 }
 const retained=field(box,'保留旧固定含义和审批，确认只为当前版本新增候选','checkbox');
 action(box,'重新核对固定端点审核',async()=>{if(!retained.checked||inspected.size!==meta.items.length){message('请读取每条独立审核来源，并确认保留历史。',true);return;}await recheck(freezeEndpointReferences([...inspected.values()]));});
 return false;
}
