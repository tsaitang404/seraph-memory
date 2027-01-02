import {renderRecoveryStatus} from './recovery-ui.mjs';
import {renderGraphChanges} from './observability-graph-ui.mjs';
import {renderSourceLineage} from './observability-lineage-ui.mjs';
import {renderOperations} from './observability-operations-ui.mjs';
import {renderRecallObservations} from './recall-observations-ui.mjs';
import {createScopeSession,savedScope,saveScope} from './scope-session.mjs';
import {createKnowledgeUI} from './knowledge-ui.mjs';
import {createProcessingUI} from './processing-ui.mjs';
import {createSettingsUI} from './settings-ui.mjs';
import {createProfilesUI} from './profiles-ui.mjs';
import {createPluginsUI} from './plugins-ui.mjs';
import {createTriliumSyncUI} from './trilium-sync-ui.mjs';
import {createPluginManifestReader} from './plugin-contributions.mjs';
import {createGatewayUI} from './gateway-ui.mjs';
import {createGitPublicationsUI} from './git-publications-ui.mjs';
import {createInstanceCredentialsUI} from './instance-credentials-ui.mjs';
let renderTicket=0,sessionTicket=0;
let identity=null,page=location.hash.slice(1)||'overview',scope=null,availableScopes=[];
let observedFilter={scope:null,instance:null,days:0};
let knowledgeUI,processingUI,settingsUI,profilesUI,pluginsUI,gatewayUI,gitPublicationsUI,triliumSyncUI,instanceCredentialsUI;
const scopes=createScopeSession(request);
const controllers=()=>[knowledgeUI,processingUI,settingsUI,profilesUI,pluginsUI,gatewayUI,gitPublicationsUI,triliumSyncUI,instanceCredentialsUI];
const $=s=>document.querySelector(s), view=$('#view');
const mobileNav=matchMedia('(max-width:700px)');
function setSidebar(open,returnFocus=false){
 const active=open&&mobileNav.matches&&!$('#app').hidden;
 document.body.classList.toggle('sidebar-open',active);
 $('#sidebar-open').setAttribute('aria-expanded',String(active));
 $('#sidebar-backdrop').hidden=!active;
 if(active)$('#sidebar-close').focus();
 else if(returnFocus&&mobileNav.matches)$('#sidebar-open').focus();
}
$('#sidebar-open').addEventListener('click',()=>setSidebar(true));
$('#sidebar-close').addEventListener('click',()=>setSidebar(false,true));
$('#sidebar-backdrop').addEventListener('click',()=>setSidebar(false,true));
document.addEventListener('keydown',event=>{
 if(!document.body.classList.contains('sidebar-open'))return;
 if(event.key==='Escape'){setSidebar(false,true);return;}
 if(event.key==='Tab'){
  const controls=[...$('#sidebar').querySelectorAll('button:not(:disabled)')];
  const first=controls[0],last=controls.at(-1);
  if(event.shiftKey&&(document.activeElement===first||!$('#sidebar').contains(document.activeElement))){event.preventDefault();last.focus();}
  else if(!event.shiftKey&&(document.activeElement===last||!$('#sidebar').contains(document.activeElement))){event.preventDefault();first.focus();}
 }
});
$('#sidebar').addEventListener('click',event=>{if(event.target.closest('[data-page]')){setSidebar(false);$('#title').focus({preventScroll:true});}});
mobileNav.addEventListener('change',()=>setSidebar(false));
setSidebar(false);
function element(tag,text,cls){const e=document.createElement(tag);if(text!==undefined)e.textContent=text;if(cls)e.className=cls;return e;}
function storage(){try{return window.sessionStorage;}catch{return null;}}
function renderError(error){if(!identity||error.name==='ScopeChangedError')return;if(error.message==='SCOPE_RECOVERY_REQUIRED'){const current=availableScopes.find(item=>item.id===scope);if(current&&!current.recovery_required){current.recovery_required=true;selectScope(scope).catch(renderError);return;}message('此空间正在恢复核对，知识读取已暂停。请先补齐停止记录并完成校验。',true);return;}if(error.message==='SOURCE_USE_BLOCKED'){message('这些资料已停止使用，不能继续读取。请核对对应维护记录。',true);return;}message(error.message,true);}
function message(text,error=false){$('#message').textContent=text;$('#message').className=error?'error':'';}
function loggedOut(){setSidebar(false);sessionTicket++;renderTicket++;scopes.clear();for(const ui of controllers())ui?.clear();document.querySelectorAll('[data-plugin-page]').forEach(n=>n.remove());identity=null;scope=null;availableScopes=[];observedFilter={scope:null,instance:null,days:0};$('#scope-selector').replaceChildren();$('#scope-selector').disabled=true;view.replaceChildren();$('#app').hidden=true;$('#login').hidden=false;$('#connection').textContent='未登录';}
async function request(path,data,isCurrent=()=>true){const startedIdentity=identity;const options={credentials:'same-origin',cache:'no-store',headers:{}};if(data!==undefined){options.method='POST';options.headers['Content-Type']='application/json';if(identity)options.headers['X-CSRF-Token']=identity.csrf;options.body=JSON.stringify(data);}const response=await fetch(path,options);const body=await response.json();if(!response.ok){if(response.status===401&&!['/auth/login','/api/session','/api/scopes'].includes(path)&&identity===startedIdentity&&isCurrent())loggedOut();throw new Error(body.error||'请求未完成');}return body;}
function card(title,subtitle){const box=element('article',undefined,'card');box.append(element('h2',title));if(subtitle)box.append(element('p',subtitle));view.append(box);return box;}
function button(text,fn,active=()=>true){const b=element('button',text);b.addEventListener('click',async()=>{if(!active())return;b.disabled=true;try{await fn();}catch(e){if(active()&&e.name!=='ScopeChangedError'){if(e.message==='SCOPE_RECOVERY_REQUIRED')renderError(e);else message('操作未完成：'+e.message,true);}}finally{b.disabled=false;}});return b;}
function bindControllers(context){
 for(const ui of controllers())ui?.clear();
 context.readPlugins=createPluginManifestReader({call:context.call,active:context.active,publish:items=>pluginNavigation(items,context)});
 const deps={view,scopeId:context.scopeId,call:(name,args)=>name==='plugin_list'?context.readPlugins(args):context.call(name,args),request:context.request,element,button:(text,fn)=>button(text,fn,context.active),message:(...args)=>{if(context.active())message(...args);},navigate:next=>{if(context.active())navigate(next);}};
 triliumSyncUI=createTriliumSyncUI(deps);knowledgeUI=createKnowledgeUI(deps);processingUI=createProcessingUI(deps);settingsUI=createSettingsUI(deps);profilesUI=createProfilesUI(deps);gatewayUI=createGatewayUI(deps);gitPublicationsUI=createGitPublicationsUI(deps);
 pluginsUI=createPluginsUI(deps);instanceCredentialsUI=null;
}
function pluginNavigation(items,context=scopes.current){
 if(!context?.active())return;
 knowledgeUI?.setPluginManifests?.(items);
 const host=$('nav');for(const [contribution,page,label] of [['settings.trilium','trilium-sync','知识同步'],['settings.gateway','gateway','MCP 网关'],['skills.publish','git-publications','Git Skill 发布']]){
  const present=items.some(p=>p.manifest.contributions?.includes(contribution));const current=host.querySelector('[data-plugin-page="'+page+'"]');if(!present){current?.remove();continue;}if(current)continue;
  const b=button(label,()=>navigate(page),context.active);b.dataset.page=page;b.dataset.pluginPage=page;b.classList.toggle('active',location.hash==='#'+page);host.insertBefore(b,host.querySelector('[data-page="plugins"]'));
 }
}
function navigate(next){setSidebar(false);window.scrollTo(0,0);if(location.hash!=='#'+next)location.hash=next;else{page=next;render().catch(renderError);}}
window.addEventListener('hashchange',()=>{setSidebar(false);page=location.hash.slice(1)||'overview';if(identity)render().catch(renderError);});
async function selectScope(next){
 if(!identity||!availableScopes.some(item=>item.id===next))return;
 const context=scopes.select(identity,next,availableScopes.map(item=>item.id));scope=next;renderTicket++;
 document.querySelectorAll('[data-plugin-page]').forEach(n=>n.remove());bindControllers(context);$('#scope-selector').value=next;
 saveScope(storage(),identity.username,next);try{await render();}catch(error){if(!context.active())return;if(error.message==='SCOPE_RECOVERY_REQUIRED'){availableScopes.find(item=>item.id===next).recovery_required=true;return selectScope(next);}throw error;}
 if(availableScopes.find(item=>item.id===next)?.recovery_required)return;
 try{await context.readPlugins();}catch(error){if(context.active()&&error.name!=='ScopeChangedError')message('插件入口暂未载入，请在插件管理中刷新。',true);}
}
async function session(){
 const ticket=++sessionTicket;let authenticated=false;
 try{
  const loaded=await request('/api/session');if(ticket!==sessionTicket)return;
  const list=await request('/api/scopes');if(ticket!==sessionTicket)return;
  if(list.username!==loaded.username)throw Error('登录状态已变化。');
  identity=loaded;authenticated=true;availableScopes=list.items.filter(item=>loaded.scope_ids.includes(item.id));
  const selector=$('#scope-selector');selector.replaceChildren();for(const item of availableScopes){const option=element('option',item.name);option.value=item.id;selector.append(option);}selector.disabled=availableScopes.length<2;
  $('#username').textContent=identity.username;$('#login').hidden=true;$('#app').hidden=false;$('#connection').textContent='已认证 · 平台数据';
  const next=savedScope(storage(),identity.username,loaded.scope_ids.filter(id=>availableScopes.some(item=>item.id===id)));
  if(next)await selectScope(next);else{scopes.clear();scope=null;for(const ui of controllers())ui?.clear();view.replaceChildren();message('当前账号没有可访问的空间。',true);}
 }catch(error){if(ticket===sessionTicket){if(authenticated&&!['UNAUTHENTICATED','LOGIN_REQUIRED'].includes(error.message)){renderError(error);return;}loggedOut();throw error;}}
}
$('#scope-selector').addEventListener('change',e=>{selectScope(e.currentTarget.value).catch(renderError);});
async function render(){if(!identity||!scopes.current)return;const context=scopes.current,call=context.call,request=context.request;const ticket=++renderTicket,activeView=()=>context.active()&&ticket===renderTicket;knowledgeUI.deactivate();processingUI.deactivate();settingsUI.deactivate();profilesUI.deactivate();pluginsUI.deactivate();gitPublicationsUI.deactivate();gatewayUI.deactivate();triliumSyncUI.deactivate();instanceCredentialsUI?.deactivate();view.replaceChildren();message('');document.querySelectorAll('[data-page]').forEach(b=>b.classList.toggle('active',b.dataset.page===page));const titles={overview:'工作台',caches:'L1 记忆缓存',entities:'实体列表','migration-review':'迁移身份审核',memories:'L2 记忆数据库',graph:'L3 知识图谱',documents:'技能与画像同步','trilium-sync':'知识同步',plugins:'插件管理',gateway:'MCP 网关','git-publications':'Git Skill 发布','instance-credentials':'接入凭据',skills:'处理 Skill',settings:'设置',profiles:'用户画像'};$('#title').textContent=titles[page];
 if(availableScopes.find(item=>item.id===scope)?.recovery_required){const paused=card('恢复核对中','此空间的知识读取已暂停，不代表资料已删除。请先补齐停止记录并完成校验。');paused.append(button('刷新恢复状态',session,activeView));message('恢复校验通过并解冻后，才会恢复普通读取。',true);await renderRecoveryStatus({host:paused,call,element,active:activeView});return;}
 if(page==='instance-credentials'){instanceCredentialsUI??=createInstanceCredentialsUI({view,scopeId:context.scopeId,request,element,button:(text,fn)=>button(text,fn,context.active),message:(...args)=>{if(context.active())message(...args);}});return instanceCredentialsUI.render();}
 if(page==='profiles')return profilesUI.render();
 if(page==='settings')return settingsUI.render();
 if(page==='caches')return processingUI.renderCaches();
 if(page==='skills')return processingUI.renderSkills();
 if(page==='migration-review')return knowledgeUI.renderQuarantine();
 if(page==='memories')return knowledgeUI.renderL2();
 if(page==='graph')return knowledgeUI.renderGraph();
 if(page==='overview'){if(!availableScopes.some(s=>s.id===scope)){message('当前账号没有可访问的空间。',true);return;}if(observedFilter.scope!==scope)observedFilter={scope,instance:null,days:0};const selectedInstance=observedFilter.instance;const end=Math.floor(Date.now()/1000),start=end-observedFilter.days*86400;const observed=await request('/api/observability?scope='+encodeURIComponent(scope)+(selectedInstance?'&instance='+encodeURIComponent(selectedInstance):'')+(observedFilter.days?'&start='+start+'&end='+end:''),undefined,activeView);if(!activeView())return;const stats=element('div',undefined,'stats');stats.setAttribute('aria-label','当前可见范围汇总');view.append(stats);for(const [key,label] of Object.entries({l1_files:'可见 L1 文件',distinct_l2_candidates:'期间关联候选',extraction_jobs:'来源关联抽取任务'})){const c=element('div',undefined,'card');c.append(element('div',String(observed.summary[key]),'number'),element('span',label));stats.append(c);}const picker=element('select');picker.setAttribute('aria-label','记忆变化实例筛选');const all=element('option','可见范围（含未归属）');all.value='';picker.append(all);for(const id of observed.available_instances){const option=element('option',id);option.value=id;picker.append(option);}picker.value=selectedInstance||'';picker.addEventListener('change',()=>{if(!activeView())return;observedFilter={scope,instance:picker.value||null,days:observedFilter.days};render().catch(renderError);});const filters=element('div',undefined,'observability-filters');filters.append(picker);const periodPicker=element('select');periodPicker.setAttribute('aria-label','观测时间范围');for(const [days,label] of [[0,'全部历史'],[7,'最近 7 天'],[30,'最近 30 天']]){const option=element('option',label);option.value=String(days);periodPicker.append(option);}periodPicker.value=String(observedFilter.days);periodPicker.addEventListener('change',()=>{if(!activeView())return;observedFilter={scope,instance:selectedInstance,days:Number(periodPicker.value)};render().catch(renderError);});filters.append(periodPicker);view.append(filters);renderOperations({data:observed.operations,card,element});renderSourceLineage({data:observed,element,card,button,active:activeView});renderGraphChanges({graph:observed.graph_changes,element,card,button,active:activeView});renderRecallObservations({data:observed.recall_observations,element,card,button,active:activeView,request,scopeId:scope,instanceId:selectedInstance});const coverage=observed.recall_coverage;if(coverage){const coveragePanel=card('当前可召回率','仅当前授权证据完整可见的知识；分子为原生检索准入数，L2 在可见且准入的集合内应用原生合并路由；分母为本层保留的可见知识 ID 数，合并别名单列未准入原因。');if(coverage.layers){for(const layer of ['L2','L3']){const row=coverage.layers[layer];if(row.excluded_reasons){const reasonLabels={acceptance_status:'接受状态',review_status:'审核状态',source_unavailable:'有效来源不足',coalesced_alias:'合并别名',other_native_gate:'其他原生准入条件'};coveragePanel.append(element('p',layer+' 未准入原因 · '+Object.entries(reasonLabels).map(([key,label])=>label+' '+row.excluded_reasons[key]).join(' · ')));}coveragePanel.append(element('p',layer+' · '+(row.value===null?'暂无数据':(100*row.value).toFixed(1)+'%')+' · '+row.numerator+'/'+row.denominator+' · 未准入 '+row.excluded));}coveragePanel.append(element('p','统计时点：'+new Date(coverage.as_of*1000).toLocaleString()));}else coveragePanel.append(element('p','暂无可召回率统计：'+coverage.unavailable_reason));}const panel=card('记忆变化','当前空间的来源版本；实例绑定只表示当前投影，不代表历史操作归属。');const totals=observed.summary;panel.append(element('p',`L1 文件 ${totals.l1_files} · 来源版本事件 ${totals.source_change_events} · 关联的去重 L2 候选 ${totals.distinct_l2_candidates}`));if(observed.source_period_comparison){const c=observed.source_period_comparison;panel.append(element('p',`等长上期：文件来源事件 ${c.previous_file_events}，本期 ${totals.source_change_events}（次数差 ${c.file_event_count_delta}）；去重源版本上期 ${c.previous_distinct_source_versions}，本期 ${totals.distinct_source_versions}（次数差 ${c.source_version_count_delta}）。这是事件次数对比，不是文件存量净增。`));const trend=observed.source_trend_utc||[];panel.append(element('p',trend.length?'逐日 UTC 来源版本：'+trend.map(x=>`${x.day_utc} ${x.distinct_source_versions} 个去重版本 / ${x.file_events} 次文件事件`).join('；'):'逐日 UTC 来源版本：所选时间暂无数据。'));}const pm=observed.promotion;panel.append(element('p',pm.value===null?'候选晋升率：暂无数据（分母为 0）。':`候选晋升率 ${(pm.value*100).toFixed(1)}%（${pm.numerator}/${pm.denominator}）· 待审核 ${pm.pending_review} · 自动 ${pm.first_promotion_methods.automatic} · 直接或历史记录 ${pm.first_promotion_methods.direct_or_legacy}`));panel.append(element('p',`口径：期间首次进入 L2 的去重候选，截至 ${new Date(pm.as_of*1000).toLocaleString()}${pm.end_exclusive?'（不含该时刻）':''} 曾获 L3 接受；撤销后仍算曾晋升。`));if(pm.items.length){const d=element('details');d.append(element('summary','查看候选晋升与耗时'));for(const x of pm.items.slice(-20).reverse())d.append(element('p',`${x.assertion_id} · ${x.ever_promoted?'曾晋升':'未晋升'} · ${x.duration_seconds===null?'耗时暂无数据':`${x.duration_seconds} 秒`}`));panel.append(d);}const review=observed.current_review;if(review&&!review.cohort_count)panel.append(element('p','当前版本审核置信度：暂无完整可见证据的数据。'));if(review?.cohort_count){const b=review.confidence_buckets;panel.append(element('p',`当前版本审核置信度（完整可见证据 ${review.cohort_count} 条）：未评估 ${b.unassessed} · [0, 0.5) ${b.below_0_5} · [0.5, 0.8) ${b.from_0_5_to_0_8} · [0.8, 1] ${b.from_0_8_to_1}`));panel.append(element('p','当前分布统计完整授权范围的当前版本，不要求源文件在期间发生变化；历史审核变化另见逐日快照。'));}if(observed.review_trend_unavailable)card('审核置信度逐日快照','可见候选或留存审核历史超过读取上限，暂无趋势；当前分布及其他面板仍可查看。');if(observed.review_trend_utc){const t=card('审核置信度逐日快照','UTC 日末；每个时点取当时断言版本的最近审核。按当前可见证据和实例绑定筛选；证据关联时间缺失，历史证据归属不能还原。');if(!observed.review_trend_utc.length)t.append(element('p','该区间暂无可观测数据。'));for(const point of observed.review_trend_utc){const b=point.confidence_buckets;t.append(element('p',`${point.day_utc} · 分母 ${point.cohort_count} · 未评估 ${b.unassessed} · [0,0.5) ${b.below_0_5} · [0.5,0.8) ${b.from_0_5_to_0_8} · [0.8,1] ${b.from_0_8_to_1}`));}}if(!observed.source_changes.length)panel.append(element('p','暂无可追溯的来源变化。'));for(const item of observed.source_changes.slice(-20).reverse()){const file=observed.files.find(f=>f.cache_id===item.cache_id);panel.append(element('p',`${file?.name||'来源'} · ${new Date(item.at*1000).toLocaleString()} · 源版本 ${item.source_revision} · 字符变化 ${item.delta_characters??'暂无数据'}`));}if(observed.source_changes.length>20)panel.append(element('p','显示最近 20 次变化。'));const projection=card('文件投影与同步','投影记录独立于来源变化；重试不重复计算投递，同步结果优先于原任务状态。');const ps=observed.projections.summary;projection.append(element('p',`文档 ${ps.documents} · 投递 ${ps.delivery_attempts} · 已同步 ${ps.synced} · 失败 ${ps.failed} · 待处理 ${ps.pending} · 期间冲突文档 ${ps.conflict_documents}`));if(!observed.projections.events.length)projection.append(element('p','所选时间暂无投影记录。'));for(const event of observed.projections.events.slice(-20).reverse())projection.append(element('p',`${new Date(event.at*1000).toLocaleString()} · ${event.kind==='document_baseline'?'文档基线（按当前绑定）':'投影投递'} · ${event.state} · ${event.attribution==='recorded_instance'?'有实例记录':'操作实例未归属'}`));const extraction=card('来源到抽取','只显示可见源版本的任务；逐次事件从第 101 版开始记录，旧任务暂无历史。');extraction.append(element('p',`抽取任务 ${totals.extraction_jobs} · 任务关联的去重候选 ${totals.extraction_claim_candidates}`));if(!observed.extraction_jobs.length)extraction.append(element('p','暂无可追溯的抽取任务。'));for(const job of observed.extraction_jobs.slice(-20).reverse()){extraction.append(element('p',`源版本 ${job.source_revision} · ${job.state} · 尝试 ${job.attempts_total} 次 · 报告计数暂无可授权数据 · 可见关联候选 ${job.candidate_ids.length} · ${job.error_code||'无错误码'}`));if(job.attempt_history_available){const details=element('details');details.append(element('summary','查看逐次事件'));if(!job.attempt_history_complete)details.append(element('p','仅有采集启用后的部分事件；更早的尝试与耗时未知。'));for(const event of job.attempt_history){const duration=event.duration_seconds==null?(event.event==='claim'&&!event.end_observed?' · 结束事件未记录，耗时未知':''):` · 耗时 ${event.duration_seconds} 秒`;details.append(element('p',`${new Date(event.at*1000).toISOString()} · 第 ${event.attempt} 次 · ${event.event}${duration} · ${event.error_code||'无错误码'}`));}extraction.append(details);}else extraction.append(element('p','此任务暂无逐次事件历史。'));}if(observed.extraction_jobs.length>20)extraction.append(element('p','显示最近 20 项抽取任务。'));return;}
 if(page==='entities'){view.append(button('实体合并',()=>knowledgeUI.openMerge(),activeView),button('合并与撤销记录',()=>knowledgeUI.mergeHistory(),activeView),button('拆分知识归属',()=>knowledgeUI.openSplit(),activeView),button('拆分与撤销记录',()=>knowledgeUI.splitHistory(),activeView),button('解除实体别名',()=>knowledgeUI.openAliasSplit(),activeView),button('别名拆分记录',()=>knowledgeUI.aliasSplitHistory(),activeView));let after='';const holder=element('div');view.append(holder);async function load(){const data=await request('/api/entities?scope='+encodeURIComponent(context.scopeId)+'&after='+encodeURIComponent(after));for(const entity of data.items){const c=element('article',undefined,'card');c.append(element('h2',entity.name),element('p',entity.type_key+' · 第 '+entity.current_revision+' 版'),element('pre',entity.description||'暂无说明'),button('核对合并',()=>knowledgeUI.openMerge(entity.id),activeView),button('拆分此实体的知识',()=>knowledgeUI.openSplit(entity.id),activeView),button('解除此实体的别名',()=>knowledgeUI.openAliasSplit(entity.id),activeView));holder.append(c);}after=data.next_after;more.hidden=!after;}const more=button('加载更多',load,activeView);view.append(more);await load();return;}
 if(page==='documents'){const data=await call('plugin_document_list',{limit:100});if(ticket!==renderTicket)return;for(const item of data.items){const c=card(item.relative_path,'Trilium 笔记：'+item.note_id);c.append(button('查看与编辑',async()=>{const d=await call('plugin_document_get',{document_id:item.id});if(!activeView())return;const editor=element('textarea');editor.value=d.source.content;editor.setAttribute('aria-label',item.relative_path);const controls=element('div');controls.append(button('保存新版本',async()=>{await call('plugin_document_write',{document_id:item.id,content:editor.value,expected_revision:d.source.revision,reason:'用户通过已认证网页修改配置文档',operation_id:crypto.randomUUID()});if(!activeView())return;message('已保存新版本，等待插件同步。');await render();},activeView));c.append(editor,controls);},activeView));}if(data.has_more)message('当前显示前 100 项配置文档。');return;}
 if(page==='git-publications')return gitPublicationsUI.render();
 if(page==='gateway')return gatewayUI.render();
 if(page==='trilium-sync')return triliumSyncUI.render();
 if(page==='plugins')return pluginsUI.render();}

$('#login-form').addEventListener('submit',async e=>{e.preventDefault();const form=e.currentTarget,b=form.querySelector('button');b.disabled=true;$('#login-error').textContent='';try{const fields=new FormData(form);await request('/auth/login',{username:fields.get('username'),password:fields.get('password')});form.reset();await session();}catch{$('#login-error').textContent='登录失败，请核对账号和密码；连续失败后请稍后再试。';}finally{b.disabled=false;}});
$('#logout').addEventListener('click',async()=>{try{await request('/auth/logout',{});loggedOut();}catch(e){message(e.message,true);}});
document.querySelectorAll('[data-page]').forEach(b=>b.addEventListener('click',()=>{navigate(b.dataset.page);}));
$('#password-button').addEventListener('click',()=>{$('#password-form').reset();$('#password-error').textContent='';$('#password-dialog').showModal();});$('#cancel-password').addEventListener('click',()=>$('#password-dialog').close());
$('#password-form').addEventListener('submit',async e=>{e.preventDefault();const fields=new FormData(e.currentTarget);if(fields.get('new_password')!==fields.get('confirmation')){$('#password-error').textContent='两次新密码不一致。';return;}try{await request('/auth/password',{old_password:fields.get('old_password'),new_password:fields.get('new_password')});e.currentTarget.reset();$('#password-dialog').close();loggedOut();}catch{$('#password-error').textContent='修改失败，请核对当前密码及密码长度。';}});
session().catch(()=>{});
