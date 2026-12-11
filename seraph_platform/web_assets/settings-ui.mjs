import {renderLexicalMaintenance} from './lexical-maintenance-ui.mjs';
import {renderPredicateSettings} from './predicate-settings.mjs';
import {renderAdjustmentSettings} from './adjustment-settings.mjs';
import {renderVerificationSummary} from './verification-ui.mjs';
import {createUpstreamAuthorizationUI} from './upstream-authorization.mjs';
import {createOAuthManagementUI} from './oauth-management.mjs';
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
const appendKeys=['enabled','append_at','confirm_below'];
export function evidenceAppendValues(value){
 if(!value||typeof value!=='object'||Array.isArray(value)||Object.keys(value).sort().join('|')!==[...appendKeys].sort().join('|')||typeof value.enabled!=='boolean'||['append_at','confirm_below'].some(k=>typeof value[k]!=='number'||!Number.isFinite(value[k])||value[k]<0||value[k]>1)||value.confirm_below>value.append_at)throw Error('请核对完整的证据追加策略；0 ≤ 查实阈值 ≤ 追加阈值 ≤ 1。');
 return {...value};
}
export async function renderEvidenceAppendSettings({view,call,element:e,button,active=()=>true,review,refresh,autoVerify}){
 if(!active())return;
 let data,previous;
 try{
  data=await call('evidence_append_policy_get');if(!active())return;
  if(data?.schema!=='seraph.evidence-append-policy/1'||data.read_only!==true||!Number.isSafeInteger(data.revision)||data.revision<0)throw Error('Invalid policy');
  previous=evidenceAppendValues(data.values);
  if(data.revision===0&&(data.source_id!==null||data.reason!==null||previous.enabled!==false||previous.append_at!==.9||previous.confirm_below!==.65))throw Error('Invalid defaults');
  if(data.revision>0&&(typeof data.source_id!=='string'||!data.source_id||typeof data.reason!=='string'||!data.reason.trim()))throw Error('Invalid saved policy');
 }catch{
  if(active()){const box=e('section',undefined,'card');box.append(e('h2','L2 自动追加证据'),e('p','证据追加策略读取失败，未使用默认值替代。请刷新或核对服务版本；其他设置仍可使用。'));view.append(box);}return;
 }
 const box=e('section',undefined,'card');view.append(box);
 box.append(e('h2','L2 自动追加证据'),e('p',`策略第 ${data.revision} 版。默认关闭；开启后允许后台在原生校验全部通过时，为已有知识追加已验证来源。`),e('p','仍须来源核实、独立支持复核、当前知识评分、权限和采纳状态通过。模型自评分不能代替原生置信度；追加不会增加评分或自动晋升 L3。'));
 box.append(e('p',autoVerify===true?'全局 Agent 查实已开启；本策略也开启时，未知或低置信度知识可进入既有查实队列。':'全局 Agent 查实未开启；本页保存不会替你开启，低置信度知识暂不自动派发。'));
 box.append(e('p','查实只检查知识已有的有效证据，不把待审来源当作已接纳证据；新来源冲突仍需来源复核。保存不启动后台进程，不立即追加证据或调用模型。'));
 const input=(label,value,type)=>{const l=e('label',label),n=e('input');n.type=type;n.setAttribute('aria-label',label);if(type==='checkbox'){n.checked=value;l.prepend(n);}else{n.value=value;l.append(n);if(type==='number')Object.assign(n,{min:0,max:1,step:.01});}box.append(l);return n;};
 const enabled=input('启用自动追加已验证证据',previous.enabled,'checkbox'),append=input('证据追加阈值（0–1）',previous.append_at,'number'),confirm=input('证据追加前查实阈值（0–1）',previous.confirm_below,'number'),reason=input('证据追加策略修改原因','','text');
 const renderValues=(parent,v)=>parent.append(e('p',`自动追加：${v.enabled?'开启':'关闭'}；原生置信度追加阈值：${v.append_at}；查实阈值：${v.confirm_below}。`));
 box.append(button('检查证据追加策略变更',()=>{
  if(!active())return;
  if(!String(append.value).trim()||!String(confirm.value).trim())throw Error('请填写两个置信度阈值。');
  const values=evidenceAppendValues({enabled:enabled.checked,append_at:Number(append.value),confirm_below:Number(confirm.value)});
  if(!reason.value.trim())throw Error('请填写修改原因。');
  review({title:'保存证据追加策略',description:'这是后台追加来源的明确授权。请核对原有和拟保存规则；关闭不撤销已完成追加，权限和其他策略不变。',tool:'evidence_append_policy_configure',values,previousValues:previous,renderValues,revision:data.revision,reason:reason.value,done:refresh});
 }));
}
export function createSettingsUI({view,call,element:e,button,message,request,scopeId}){
 let generation=0;const dialogs=new Set();
 const upstream=request?createUpstreamAuthorizationUI({view,request,element:e,button,message}):null;
 const oauth=request?createOAuthManagementUI({view,request,element:e,button,message}):null;
 function deactivate(){upstream?.deactivate();oauth?.deactivate();generation++;for(const d of dialogs){d.close();d.remove();}dialogs.clear();}
 function panel(title,description){const c=e('section',undefined,'card');c.append(e('h2',title));if(description)c.append(e('p',description));return c;}
 function field(parent,label,value,kind='text',options={}){const l=e('label',label),n=e('input');n.type=kind;n.value=value??'';n.setAttribute('aria-label',label);Object.assign(n,options);l.append(n);parent.append(l);return n;}
 function select(parent,label,value,values){const l=e('label',label),n=e('select');for(const [key,text] of values){const o=e('option',text);o.value=key;n.append(o);}n.value=value;n.setAttribute('aria-label',label);l.append(n);parent.append(l);return n;}
 function toggle(parent,label,value){const l=e('label',label),n=e('input');n.type='checkbox';n.checked=value;n.setAttribute('aria-label',label);l.prepend(n);parent.append(l);return n;}
 function guarded(text,g,fn){return button(text,async()=>{if(g===generation)await fn();});}
 function review({title,description,tool,values,revision,reason,g,done,extra={},previousValues,renderValues}){
  if(!reason.trim())throw Error('请填写修改原因。');
  for(const [key,v] of Object.entries(values)){if(typeof v==='number'&&!Number.isFinite(v))throw Error('请核对数值参数：'+key);}
  const d=e('dialog',undefined,'knowledge-dialog');dialogs.add(d);d.append(e('h2',title),e('p',description),e('p',`基于第 ${revision} 版；保存时会再次核对版本。`));if(renderValues&&previousValues){d.append(e('h3','原有规则'));renderValues(d,previousValues);d.append(e('h3','拟保存规则'));renderValues(d,values);}else d.append(e('pre',JSON.stringify({...extra,values},null,2)));d.append(e('p','原因：'+reason));
  const args={...extra,values,expected_revision:revision,reason,operation_id:crypto.randomUUID()};let completed=false,stale=false;
  const confirm=guarded('确认保存',g,async()=>{if(completed||stale)return;try{await call(tool,args);}catch(error){
   if(error.message!=='REVISION_CONFLICT')throw error;
   stale=true;confirm.remove();if(g!==generation)return;
   d.append(e('p','配置已被其他操作修改，本次没有覆盖。可取消并保留当前表单，或明确放弃未保存内容后重新读取设置。'),guarded('放弃未保存表单并重新读取设置',g,async()=>{d.close();d.remove();dialogs.delete(d);await done();}));message('配置版本已变化，请重新读取并核对；未保存表单仍保留。',true);return;
  }completed=true;if(g!==generation)return;d.close();d.remove();dialogs.delete(d);message('已保存。后台任务按新策略继续处理。');await done();});
  d.append(confirm,button('取消',()=>{d.close();d.remove();dialogs.delete(d);}));view.append(d);d.showModal();
 }
 async function render(){const g=++generation;if(oauth){await oauth.render().catch(()=>{if(g===generation){oauth.deactivate();view.append(panel('客户端授权','授权列表暂不可用，请刷新后核实；其他设置仍可使用。'));}});if(g!==generation)return;}if(upstream){await upstream.render();if(g!==generation)return;}const [models,automation,promotion,git]=await Promise.all([call('model_configuration_get'),call('automation_policy_get'),call('promotion_policy_get'),call('git_repository_get').catch(()=>null)]);if(g!==generation)return;
  view.append(panel('设置','使用现有空间和权限。查看不会改变配置；保存需要管理员权限、修改原因和版本核对。'));
  if(scopeId){await renderLexicalMaintenance({body:view,call,element:e,button,scopeId,active:()=>g===generation});if(g!==generation)return;}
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
  await renderVerificationSummary({body:verifyPanel,call,element:e,button,active:()=>g===generation});if(g!==generation)return;
  await renderEvidenceAppendSettings({view,call,element:e,button:(label,fn)=>guarded(label,g,fn),active:()=>g===generation,refresh,review:options=>review({...options,g}),autoVerify:automation.values.auto_verify});if(g!==generation)return;
  const promotionPanel=panel('L2 → L3 自动晋升',`策略版本 ${promotion.revision}。除阈值外，仍要求来源、实体身份、证据和有效期满足校验；迁移隔离及人工否决不会被绕过。`);view.append(promotionPanel);
  const enabled=toggle(promotionPanel,'启用自动晋升',promotion.values.enabled),confidence=field(promotionPanel,'最低晋升置信度（0–1）',promotion.values.min_confidence,'number',{min:0,max:1,step:.01}),sources=field(promotionPanel,'最低独立来源数',promotion.values.min_independent_sources,'number',{min:1,max:10,step:1}),structured=toggle(promotionPanel,'要求结构化实体关系',promotion.values.require_structured),promotionReason=field(promotionPanel,'晋升策略修改原因','');promotionPanel.append(guarded('检查晋升策略变更',g,async()=>review({title:'保存晋升策略',description:'保存后后台会重新评估空间内知识。降低阈值可能使更多合格候选晋升，请核对以下完整配置。',tool:'promotion_policy_configure',values:{enabled:enabled.checked,min_confidence:Number(confidence.value),min_independent_sources:Number(sources.value),require_structured:structured.checked},revision:promotion.revision,reason:promotionReason.value,g,done:refresh})));
  await renderAdjustmentSettings({view,call,element:e,button:(label,fn)=>guarded(label,g,fn),active:()=>g===generation,refresh,review:options=>review({...options,g}),verificationThreshold:automation.values.verify_below,promotionThreshold:promotion.values.min_confidence});if(g!==generation)return;
  await renderPredicateSettings({view,call,element:e,button:(label,fn)=>guarded(label,g,fn),active:()=>g===generation,refresh,review:options=>review({...options,g}),modal:title=>{const target=gitModal(title);return {...target,active:()=>g===generation&&dialogs.has(target.d)};}});if(g!==generation)return;
  if(git)await gitPanel(git,g,refresh);else view.append(panel('Git Skill 仓库','Git 设置暂不可用；其他设置仍可使用，请核实插件状态。'));
  async function refresh(){if(g!==generation)return;deactivate();view.replaceChildren();await render();}
 }
 function gitModal(title){const d=e('dialog',undefined,'knowledge-dialog'),body=e('div');dialogs.add(d);d.append(e('h2',title),body,button('关闭',()=>{d.close();d.remove();dialogs.delete(d);}));view.append(d);d.showModal();return {d,body};}
 async function gitPanel(value,g,refresh){const labels={not_configured:'尚未配置',configured_not_checked:'配置已保存，尚未验证读取',repository_observed:'已观察到仓库分支快照'};const box=panel('Git Skill 仓库',`第 ${value.revision} 版 · ${labels[value.state]||'状态待核实'}。使用受控 HTTPS。此表单仅保存读取配置；发布与写入授权在插件管理中单独审核。`);view.append(box);const old=value.config||{},enabled=toggle(box,'启用 Git 仓库读取',value.enabled),fields={};for(const [key,label,fallback] of [['repository_label','Git 仓库逻辑名称',''],['endpoint','Git 仓库 HTTPS 地址',''],['branch','Git 完整分支引用','refs/heads/main'],['username','Git 认证用户名',''],['credential_ref','Git 已有凭据引用','']])fields[key]=field(box,label,old[key]??fallback);fields.auth=select(box,'Git 认证方式',old.auth||'none',[['none','公开仓库，无需凭据'],['basic-token','已有令牌（通过凭据引用）']]);const reason=field(box,'Git 配置修改原因','');if(value.last_observation)box.append(e('p',`上次观察：${value.last_observation.branch} · ${value.last_observation.commit_id}。历史快照不代表当前分支或签名已验证。`));if(!value.grants?.includes('repository.write'))box.append(guarded('检查 Git 配置变更',g,async()=>{const values=Object.fromEntries(Object.entries(fields).map(([k,n])=>[k,n.value.trim()]));if(values.auth==='none'){values.username='';values.credential_ref='';}else if(!/^secret:\/\/[A-Za-z0-9][A-Za-z0-9/_-]{0,120}$/.test(values.credential_ref))throw Error('Git 凭据栏只接受已有 secret:// 引用，不要填写令牌。');const u=new URL(values.endpoint);if(u.protocol!=='https:'||u.username||u.password||u.search||u.hash)throw Error('请填写不含凭据或授权参数的 HTTPS 仓库地址。');review({title:'保存 Git 仓库设置',description:'启用读取：'+(enabled.checked?'是':'否')+'。复用已有仓库和凭据引用；只授予仓库读取，不授予发布或推送。',tool:'git_repository_configure',values,extra:{enabled:enabled.checked},revision:value.revision,reason:reason.value,g,done:refresh});}));
  if(value.grants?.includes('repository.write'))box.append(e('p','已有写入授权；请通过插件管理审核配置，避免读取表单改变写入权限。'));
  if(value.enabled)box.append(guarded('读取已保存仓库的指定提交',g,async()=>{const {body}=gitModal('读取仓库快照');body.append(e('p',`使用已保存配置：${old.repository_label} · ${old.endpoint} · ${old.branch}。只读取，不导入或发布 Skill。`));body.append(e('p','仓库尚无 Skill 文件时，将相对路径留空，仅观察分支提交作为首次发布基线。'));const commit=field(body,'预期完整提交 ID',''),path=field(body,'Skill JSON 相对路径','skills/memory.extract/skill.json'),why=field(body,'读取仓库原因',''),op=crypto.randomUUID();body.append(guarded('确认排队读取',g,async()=>{const r=await call('git_repository_request',{commit_id:commit.value.trim(),path:path.value.trim(),expected_revision:value.revision,reason:why.value,operation_id:op});if(g!==generation)return;await gitStatus(r.job_id,g);}));}));
  const rows=e('div');box.append(rows);let after;const more=guarded('加载更多仓库读取记录',g,load);box.append(more);async function load(){const r=await call('git_repository_list',{limit:25,...(after?{after}:{})});if(g!==generation)return;for(const job of r.items)rows.append(guarded(`${job.job_id.slice(0,8)} · ${job.state==='succeeded'?'仓库读取成功，未自动导入':job.state==='failed'?'读取失败':job.state==='running'?'读取中':'已排队'}`,g,()=>gitStatus(job.job_id,g)));after=r.next_after;more.hidden=!after;}try{await load();}catch{if(g===generation)box.append(e('p','读取记录暂不可用；请核实后台状态。'));}
 }
 async function gitStatus(job,g){const r=await call('git_repository_status',{job_id:job});if(g!==generation)return;const {d,body}=gitModal('仓库读取状态');body.append(e('p',r.state==='succeeded'?'仓库读取完成；读取任务不会自行导入或发布 Skill。':r.state==='failed'?'读取失败：'+r.error_code:'当前任务：'+r.state));if(r.observation){body.append(e('p',`${r.observation.branch} · ${r.observation.commit_id} · ${new Date(r.observation.observed_at*1000).toLocaleString()}`),e('p','分支快照已观察，签名和当前分支最新状态未验证。'));if(!r.proof)body.append(e('p','仅观察了分支提交，可用作发布基线；没有读取或导入 Skill。'));else body.append(guarded('查看 Skill 导入预览',g,async()=>{const plan=await call('skill_git_preview',{repository_label:r.observation.repository_label,proof:r.proof});if(g!==generation)return;const target=gitModal('仓库 Skill 导入预览');target.body.append(e('p',plan.skill_id),e('p','以下操作只保存待审核草稿，仍需单独发布和文件绑定。'),e('h3','当前内容'),e('pre',plan.current_instructions??'尚无此 Skill'),e('h3','仓库内容'),e('pre',plan.document.manifest.instructions));if(plan.already_imported){target.body.append(e('p','此提交已导入，请复用已有修订。'));return;}const reason=field(target.body,'仓库 Skill 导入原因',''),op=crypto.randomUUID();let imported=false;target.body.append(guarded('确认保存仓库草稿',g,async()=>{if(imported)return;await call('skill_git_import',{repository_label:plan.repository_label,proof:r.proof,plan_digest:plan.plan_digest,expected_revision:plan.expected_revision,reason:reason.value,operation_id:op});if(g!==generation||imported)return;imported=true;target.body.append(e('p','草稿已保存；尚未发布或改变文件固定版本。'));message('草稿已保存；尚未发布或改变文件固定版本。');}));}));}if(['failed','cancelled'].includes(r.state)){const reason=field(body,'仓库读取重试原因',''),op=crypto.randomUUID();body.append(guarded('明确重试这个读取任务',g,async()=>{await call('git_repository_retry',{job_id:job,expected_fencing_token:r.fencing_token,reason:reason.value,operation_id:op});if(g!==generation)return;d.close();d.remove();dialogs.delete(d);await gitStatus(job,g);}));}body.append(guarded('刷新仓库读取状态',g,async()=>{d.close();d.remove();dialogs.delete(d);await gitStatus(job,g);}));}
 return {render,deactivate,clear:deactivate};
}
