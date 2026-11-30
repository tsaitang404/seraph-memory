/* Existing scoped settings only. Never accepts credential values or invokes providers. */
export function modelValues(sections){
 const value={};for(const purpose of ['language','embedding']){const s=sections[purpose],n=key=>Number(s[key]);
  const ref=s.auth==='none'?'':s.credential_ref.trim();
  const bounds=(key,min,max,integer=true)=>{const v=n(key);if(!Number.isFinite(v)||v<min||v>max||integer&&!Number.isInteger(v))throw Error('请核对模型数值参数：'+key);};
  bounds('timeout',1,300);if(!s.model.trim())throw Error('请填写模型名称。');
  if(purpose==='language'){bounds('max_output',1,131072);if(s.temperature.trim()!=='')bounds('temperature',0,2,false);}else{bounds('dimensions',1,65536);bounds('batch_size',1,128);}
  if(s.auth==='bearer'&&!/^secret:\/\/[A-Za-z0-9][A-Za-z0-9/_-]{0,120}$/.test(ref))throw Error('凭据栏只接受 secret:// 引用，请勿填写 API Key。');
  const endpoint=s.endpoint.trim(),url=new URL(endpoint);if(url.username||url.password||url.search||url.hash)throw Error('服务地址不能包含凭据、查询参数或片段。');
  value[purpose]={endpoint,model:s.model.trim(),auth:s.auth,credential_ref:ref,timeout:n('timeout'),...(purpose==='language'?{protocol:s.protocol,temperature:s.temperature.trim()===''?null:n('temperature'),max_output:n('max_output')}:{dimensions:n('dimensions'),batch_size:n('batch_size')})};
 }
 return value;
}
export function createSettingsUI({view,call,element:e,button,message}){
 let generation=0;const dialogs=new Set();
 function deactivate(){generation++;for(const d of dialogs){d.close();d.remove();}dialogs.clear();}
 function panel(title,description){const c=e('section',undefined,'card');c.append(e('h2',title));if(description)c.append(e('p',description));return c;}
 function field(parent,label,value,kind='text',options={}){const l=e('label',label),n=e('input');n.type=kind;n.value=value??'';Object.assign(n,options);l.append(n);parent.append(l);return n;}
 function select(parent,label,value,values){const l=e('label',label),n=e('select');for(const [key,text] of values){const o=e('option',text);o.value=key;n.append(o);}n.value=value;l.append(n);parent.append(l);return n;}
 function toggle(parent,label,value){const l=e('label',label),n=e('input');n.type='checkbox';n.checked=value;l.prepend(n);parent.append(l);return n;}
 function guarded(text,g,fn){return button(text,async()=>{if(g===generation)await fn();});}
 function review({title,description,tool,values,revision,reason,g,done}){
  if(!reason.trim())throw Error('请填写修改原因。');
  for(const [key,v] of Object.entries(values)){if(typeof v==='number'&&!Number.isFinite(v))throw Error('请核对数值参数：'+key);}
  const d=e('dialog',undefined,'knowledge-dialog');dialogs.add(d);d.append(e('h2',title),e('p',description),e('p',`基于第 ${revision} 版；保存时会再次核对版本。`),e('pre',JSON.stringify(values,null,2)),e('p','原因：'+reason));
  const args={values,expected_revision:revision,reason,operation_id:crypto.randomUUID()};let completed=false;
  d.append(guarded('确认保存',g,async()=>{if(completed)return;await call(tool,args);completed=true;if(g!==generation)return;d.close();d.remove();dialogs.delete(d);message('已保存。后台任务按新策略继续处理。');await done();}),button('取消',()=>{d.close();d.remove();dialogs.delete(d);}));view.append(d);d.showModal();
 }
 async function render(){const g=++generation;const [models,automation,promotion]=await Promise.all([call('model_configuration_get'),call('automation_policy_get'),call('promotion_policy_get')]);if(g!==generation)return;
  view.append(panel('设置','使用现有空间和权限。查看不会改变配置；保存需要管理员权限、修改原因和版本核对。'));
  const modelPanel=panel('语言模型与 Embedding',`配置版本 ${models.revision} · 向量空间代数 ${models.embedding_generation}。只填写既有凭据引用，不接受 API Key。保存不会直接调用模型；后台处理将使用新配置，更换嵌入空间会重新建索引。`);view.append(modelPanel);
  const sections={};for(const [purpose,label] of [['language','语言模型'],['embedding','Embedding 模型']]){const old=models.values?.[purpose]||{endpoint:'',model:'',auth:'bearer',credential_ref:'',timeout:60,protocol:'chat-completions',temperature:null,max_output:4096,dimensions:1536,batch_size:16};const box=e('fieldset');box.append(e('legend',label));modelPanel.append(box);const fields={};
   fields.endpoint=field(box,label+'服务地址',old.endpoint,'url');fields.model=field(box,label+'名称',old.model);
   fields.auth=select(box,label+'认证',old.auth,[['bearer','Bearer（使用已有凭据引用）'],['none','无需认证']]);fields.credential_ref=field(box,label+'凭据引用',old.credential_ref,'text',{placeholder:'secret://既有引用',autocomplete:'off'});fields.timeout=field(box,label+'超时（秒）',old.timeout,'number',{min:1,max:300,step:1});
   if(purpose==='language'){fields.protocol=select(box,'语言模型协议',old.protocol,[['chat-completions','Chat Completions'],['responses','Responses'],['codex-responses','Codex Responses']]);fields.temperature=field(box,'Temperature（留空表示不发送）',old.temperature,'number',{min:0,max:2,step:.05});fields.max_output=field(box,'最大输出预算',old.max_output,'number',{min:1,max:131072,step:1});}
   else{fields.dimensions=field(box,'向量维度',old.dimensions,'number',{min:1,max:65536,step:1});fields.batch_size=field(box,'Embedding 批大小',old.batch_size,'number',{min:1,max:128,step:1});}
   sections[purpose]=fields;
  }
  const modelReason=field(modelPanel,'模型配置修改原因','');modelPanel.append(guarded('检查模型配置变更',g,async()=>{const raw=Object.fromEntries(Object.entries(sections).map(([p,fields])=>[p,Object.fromEntries(Object.entries(fields).map(([k,n])=>[k,n.value]))]));const values=modelValues(raw);review({title:'保存模型配置',description:'完整保存语言与 Embedding 配置；不会新增令牌或更改凭据权限。',tool:'model_configuration_configure',values,revision:models.revision,reason:modelReason.value,g,done:refresh});}));
  const verifyPanel=panel('L2 置信度与 Agent 查实',`策略版本 ${automation.revision}。已评估知识低于阈值时进入待查实队列；不会把模型自评分当成已核实知识。`);view.append(verifyPanel);
  const auto=toggle(verifyPanel,'自动请求 Agent 查实',automation.values.auto_verify),below=field(verifyPanel,'查实阈值（0–1）',automation.values.verify_below,'number',{min:0,max:1,step:.01}),verifyReason=field(verifyPanel,'查实策略修改原因','');verifyPanel.append(guarded('检查查实策略变更',g,async()=>review({title:'保存查实策略',description:'调整已有查实队列的触发规则。知识修订和人工隔离仍保留。',tool:'automation_policy_configure',values:{auto_verify:auto.checked,verify_below:Number(below.value)},revision:automation.revision,reason:verifyReason.value,g,done:refresh})));
  const promotionPanel=panel('L2 → L3 自动晋升',`策略版本 ${promotion.revision}。除阈值外，仍要求来源、实体身份、证据和有效期满足校验；迁移隔离及人工否决不会被绕过。`);view.append(promotionPanel);
  const enabled=toggle(promotionPanel,'启用自动晋升',promotion.values.enabled),confidence=field(promotionPanel,'最低晋升置信度（0–1）',promotion.values.min_confidence,'number',{min:0,max:1,step:.01}),sources=field(promotionPanel,'最低独立来源数',promotion.values.min_independent_sources,'number',{min:1,max:10,step:1}),structured=toggle(promotionPanel,'要求结构化实体关系',promotion.values.require_structured),promotionReason=field(promotionPanel,'晋升策略修改原因','');promotionPanel.append(guarded('检查晋升策略变更',g,async()=>review({title:'保存晋升策略',description:'保存后后台会重新评估空间内知识。降低阈值可能使更多合格候选晋升，请核对以下完整配置。',tool:'promotion_policy_configure',values:{enabled:enabled.checked,min_confidence:Number(confidence.value),min_independent_sources:Number(sources.value),require_structured:structured.checked},revision:promotion.revision,reason:promotionReason.value,g,done:refresh})));
  async function refresh(){if(g!==generation)return;deactivate();view.replaceChildren();await render();}
 }
 return {render,deactivate,clear:deactivate};
}
