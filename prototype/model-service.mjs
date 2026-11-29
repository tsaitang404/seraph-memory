import { PlatformError } from './model.mjs';
const fail=(code,message)=>{throw new PlatformError(code,message);};
const defaults=()=>({endpoint:'',model:'',auth:'bearer',credentialRef:'',timeout:60});
function endpoint(raw){
  const value=raw.trim().replace(/\/+$/,'');if(!value)return '';
  let url;try{url=new URL(value);}catch{fail('MODEL_URL','请填写完整模型服务地址。');}
  if(url.username||url.password||url.search||url.hash)fail('MODEL_URL','模型地址不能包含凭据、查询参数或片段。');
  if(url.protocol!=='https:'&&!(url.protocol==='http:'&&['localhost','127.0.0.1','[::1]'].includes(url.hostname)))fail('MODEL_URL','远程服务必须使用 HTTPS，本机可使用 HTTP。');
  return value;
}
function validateBase(value){
  const next={endpoint:endpoint(value.endpoint),model:value.model.trim(),auth:value.auth,credentialRef:value.credentialRef.trim(),timeout:value.timeout};
  if(next.model.length>200||/[\r\n]/.test(next.model))fail('MODEL_NAME','模型名不合法。');
  if(!['bearer','none'].includes(next.auth))fail('MODEL_AUTH','认证方式无效。');
  if(next.credentialRef&&!/^secret:\/\/[a-z0-9][a-z0-9/_-]{0,120}$/i.test(next.credentialRef))fail('MODEL_SECRET','请填写 secret:// 凭据引用，不能填写真实 API Key。');
  if(next.auth==='none'&&next.credentialRef)fail('MODEL_AUTH','免认证模式无需凭据引用。');
  if(!Number.isInteger(next.timeout)||next.timeout<1||next.timeout>300)fail('MODEL_TIMEOUT','超时应为 1–300 秒。');
  return next;
}
export class ModelService {
  constructor(){
    this.revision=1;this.language={...defaults(),protocol:'chat-completions',temperature:null,maxOutput:2048};
    this.embedding={...defaults(),dimensions:768,metric:'cosine',batchSize:16};
    this.embeddingGeneration=1;this.indexNeedsRebuild=false;this.events=[];
  }
  save({language,embedding,expectedRevision}){
    if(expectedRevision!==this.revision)fail('MODEL_REVISION','模型配置已更新，请重新读取。');
    const l={...validateBase(language),protocol:language.protocol,temperature:language.temperature,maxOutput:language.maxOutput};
    const e={...validateBase(embedding),dimensions:embedding.dimensions,metric:embedding.metric,batchSize:embedding.batchSize};
    if(!['chat-completions','responses'].includes(l.protocol))fail('MODEL_PROTOCOL','语言模型协议无效。');
    if(l.temperature!==null&&(typeof l.temperature!=='number'||!Number.isFinite(l.temperature)||l.temperature<0||l.temperature>2))fail('MODEL_TEMPERATURE','温度留空或设为 0–2。');
    if(!Number.isInteger(l.maxOutput)||l.maxOutput<1||l.maxOutput>131072)fail('MODEL_BUDGET','输出预算应为 1–131072。');
    if(!Number.isInteger(e.dimensions)||e.dimensions<1||e.dimensions>65536||e.metric!=='cosine')fail('EMBEDDING_DIMENSIONS','请设置有效的向量维度；当前索引契约采用余弦相似度。');
    if(!Number.isInteger(e.batchSize)||e.batchSize<1||e.batchSize>128)fail('EMBEDDING_BATCH','批量大小应为 1–128。');
    if(['endpoint','model','dimensions','metric'].some(key=>e[key]!==this.embedding[key])){this.embeddingGeneration++;this.indexNeedsRebuild=true;}
    this.language=l;this.embedding=e;this.revision++;this.events.push({kind:'config-saved',revision:this.revision});
    return this.inspect();
  }
  inspect(){const status=c=>!c.endpoint||!c.model?'未配置完整':c.auth==='bearer'&&!c.credentialRef?'缺少凭据引用':'配置已填写，尚未验证真实调用';return {language:status(this.language),embedding:status(this.embedding),connected:false};}
  plan({task,input,operationId,source,skill}){
    if(!['compress','extract','disambiguate','embed'].includes(task))fail('MODEL_TASK','不支持的模型任务。');
    if(typeof input!=='string'||!input.trim()||input.length>200000||!operationId)fail('MODEL_INPUT','请输入内容并提供操作 ID。');
    const model=task==='embed'?this.embedding:this.language;
    if(!model.endpoint||!model.model)fail('MODEL_NOT_CONFIGURED','请先配置模型地址和模型名称。');
    if(model.auth==='bearer'&&!model.credentialRef)fail('MODEL_NOT_CONFIGURED','请先填写凭据引用。');
    return {schema:'seraph.model-task/1',operationId,task,configRevision:this.revision,
      executor:'not-connected',protocol:task==='embed'?'embeddings':model.protocol,endpoint:model.endpoint,model:model.model,auth:{mode:model.auth,credentialRef:model.credentialRef},timeoutSeconds:model.timeout,
      input,source:source||null,skill:skill||null,parameters:task==='embed'?{expectedDimensions:model.dimensions,metric:model.metric,indexGeneration:this.embeddingGeneration}:{temperature:model.temperature,maxOutputTokens:model.maxOutput},
      outputContract:task==='embed'?'finite vectors with configured dimensions':task==='extract'?'seraph.knowledge-candidates/1':'text-or-candidate-proposal',writesAllowed:false};
  }
  validateVectors(vectors,expectedCount,generation){
    if(generation!==this.embeddingGeneration)fail('INDEX_GENERATION','Embedding 配置已变化，不能写入旧批次。');
    if(!Array.isArray(vectors)||vectors.length!==expectedCount||vectors.some(v=>!Array.isArray(v)||v.length!==this.embedding.dimensions||v.some(n=>typeof n!=='number'||!Number.isFinite(n))||!v.some(n=>n!==0)))fail('EMBEDDING_OUTPUT','向量数量、维度或数值无效。');
    return vectors.map(v=>{const scale=Math.max(...v.map(Math.abs)),scaled=v.map(n=>n/scale),norm=Math.hypot(...scaled);return scaled.map(n=>n/norm);});
  }
  execute(){fail('MODEL_EXECUTOR_UNAVAILABLE','真实模型执行器尚未接入；配置和预览不会发送网络请求。');}
}

export function modelSettingsView(service,{esc}){
  const status=service.inspect(),field=(name,label,value,type='text',extra='')=>`<label>${label}<input name="${name}" aria-label="${label}" type="${type}" value="${esc(value??'')}" ${extra}></label>`;
  const provider=(kind,c)=>field(`${kind}Endpoint`,kind==='language'?'语言模型服务地址':'Embedding 服务地址',c.endpoint,'url','placeholder="https://服务域名/v1"')+field(`${kind}Model`,kind==='language'?'语言模型名称':'Embedding 模型名称',c.model)+`<label>认证<select name="${kind}Auth" aria-label="${kind==='language'?'语言模型认证':'Embedding 认证'}"><option value="bearer" ${c.auth==='bearer'?'selected':''}>Bearer 凭据引用</option><option value="none" ${c.auth==='none'?'selected':''}>免认证</option></select></label>`+field(`${kind}CredentialRef`,kind==='language'?'语言模型凭据引用':'Embedding 凭据引用',c.credentialRef,'text','placeholder="secret://models/provider"')+field(`${kind}Timeout`,kind==='language'?'语言模型超时（秒）':'Embedding 超时（秒）',c.timeout,'number','min="1" max="300"');
  return `<div class="guide section-gap">模型接口与配置原型：语言模型和 Embedding 独立配置，凭据只填引用。尚无真实执行器，不读取 Hermes 的凭据，不发送网络请求。</div><form id="model-settings-form" data-revision="${service.revision}"><section class="panel"><div class="panel-head"><h2>语言模型</h2><span class="pill">未连接</span></div><div class="panel-body settings-fields"><p class="muted">${esc(status.language)} · 用于总结、知识提取、消歧建议；人工编辑无需模型。</p>${provider('language',service.language)}<label>接口协议<select name="languageProtocol" aria-label="语言模型协议"><option value="chat-completions" ${service.language.protocol==='chat-completions'?'selected':''}>OpenAI 兼容 Chat Completions</option><option value="responses" ${service.language.protocol==='responses'?'selected':''}>OpenAI 兼容 Responses</option></select></label>${field('temperature','温度（留空表示不发送）',service.language.temperature,'number','min="0" max="2" step="0.1"')}${field('maxOutput','最大输出 Token',service.language.maxOutput,'number','min="1" max="131072"')}<p class="muted">参数是否被服务支持需真实接入时验证，不自动改用其他模型。</p></div></section><section class="panel section-gap"><div class="panel-head"><h2>Embedding 模型</h2><span class="pill">未连接</span></div><div class="panel-body settings-fields"><p class="muted">${esc(status.embedding)} · L2/L3 共用此嵌入空间，保留不同来源与权限。</p>${provider('embedding',service.embedding)}${field('dimensions','预期向量维度',service.embedding.dimensions,'number','min="1" max="65536"')}${field('batchSize','Embedding 批量大小',service.embedding.batchSize,'number','min="1" max="128"')}<p>距离：余弦相似度 · 索引配置代数 ${service.embeddingGeneration} · ${service.indexNeedsRebuild?'配置已变化，真实索引待重建':'尚未建立真实语义索引'}</p><p class="muted">维度是返回值校验条件，不代表所有模型都支持调整维度。更换地址、模型或维度需重建索引，不能混用旧向量。当前 96 维词项演示向量保持独立，不冒充真实模型结果。</p></div></section><div class="actions section-gap"><button type="submit" class="button primary">保存模型配置</button><button type="button" class="button" data-action="model-plan">预览调用契约</button><button type="button" class="button" disabled>测试真实模型调用（未接入）</button></div><p id="model-settings-result" role="status" class="muted"></p></form>`;
}
