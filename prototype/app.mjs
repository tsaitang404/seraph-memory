import { automationView } from './automation.mjs';
import { agentToolView } from './agent-tools.mjs';
import { seed } from './model.mjs';
import { extractiveSummary } from './workflow.mjs';
import { MemoryWorkbench as MemoryPlatform, extractionContract, knowledgeKinds } from './workbench.mjs';
import { workbenchFiles, processingSkillCards } from './workbench-views.mjs';
import { workflowViews } from './workflow-views.mjs';
import { settingsView } from './settings.mjs';
import { profilesView } from './profiles.mjs';
import { modelSettingsView } from './model-service.mjs';
import { overviewView } from './graph-scope.mjs';
import { tagRegionDemo } from './tag-regions.mjs';
import { connectLayoutStorage } from './layout-storage.mjs';
import { graphView, mountGraph } from './graph-view.mjs';
import { pluginView, pluginContributions } from './plugins.mjs';
let graphControls;


let platform = new MemoryPlatform();
let actor = 'hermes';
let page = location.hash.slice(1) || 'overview';
let filter = '';
let status = 'all';
let recordType = 'all';
let editor;
let toastTimer;
let importedSeed;
let dataset = 'demo';
let offset = 0;
const pageSize = 25;
const main = document.querySelector('#main');
const dialog = document.querySelector('#editor');
const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({ '&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;' }[c]));
const pages = { overview:['工作台','◫'], profiles:['用户画像','♙'], files:['L1 记忆缓存','▤'], memories:['L2 记忆数据库','≡'], graph:['L3 知识图谱','◇'], plugins:['插件管理','⊞'], skills:['技能中心','⊞'], agents:['Agent 接入','⌘'], settings:['设置','⚙'] };
const labels = { confirmed:'已证实', candidate:'待核实', disputed:'存在争议', confirm:'确认来源', promote:'提炼核心知识', pin:'调整常驻摘要', correct:'统一纠错', dispute:'标记争议' };
const badge = (text, color='') => `<span class="pill ${color}">${esc(text)}</span>`;
const statusBadge = m => badge(labels[m.status], m.status==='confirmed'?'green':m.status==='disputed'?'red':'amber');
const scopeName = m => m.scope==='shared'?'个人共享':m.scope.startsWith('agent:')?'Agent 私有':platform.state.dataset?.projectName||'演示图床项目';
const snapshot = () => dataset === 'snapshot';
const entity = id => platform.state.entities.find(e => e.id===id);
const button = (action,id,text,primary=false,extra='') => `<button class="button ${primary?'primary':''}" data-action="${action}" data-id="${esc(id)}" ${extra}>${esc(text)}</button>`;
const actionLink = (action,id,text) => `<button class="text-action" data-action="${action}" data-id="${esc(id)}">${esc(text)}</button>`;
const flowViews = () => workflowViews(platform,actor,{esc,heading,button,badge,actionLink,filter,offset,pageSize});
let l1Tab='files';
function files(){return heading('L1 记忆缓存','给 Agent 使用的上下文缓存；知识内容来自 L2/L3，处理提示词另由 Skill 管理。')+`<div class="toolbar">${button('l1-tab','files','工作记忆文件')}${button('l1-tab','fixed','固定加载内容')}${l1Tab==='files'?button('file-new','','添加记忆文件',true):''}</div>`+(l1Tab==='fixed'?summary():workbenchFiles(platform,actor,{esc,heading:()=>'',button,badge}));}
function processing(){return workflowViews(platform,actor,{esc,heading:()=>'',button,badge,actionLink,filter,offset,pageSize}).processing();}
const heading = (title,sub,action='') => `<div class="page-head"><div><div class="eyebrow">SERAPH / SHARED INTELLIGENCE</div><h1>${title}</h1><div class="page-sub">${sub}</div></div>${action}</div>`;
function toast(text) {
  const el=document.querySelector('#toast'); el.textContent=text;el.classList.add('visible');
  clearTimeout(toastTimer);toastTimer=setTimeout(()=>el.classList.remove('visible'),3500);
}
function run(fn, success) {
  try { fn();render();if(success)toast(success); } catch(e) {toast(e.message);}
}
function memoryActions(m) {
  return `<div class="actions">${actionLink('detail',m.id,'详情')}${m.status==='candidate'?actionLink('confirm',m.id,'核实'):''}${m.status==='confirmed'&&!m.core&&m.target?actionLink('promote',m.id,'提炼核心'):''}${m.status==='confirmed'?actionLink('pin',m.id,m.pinned?'移出常驻':'设为常驻'):''}${m.core?actionLink('navigate','graph','在 L3 编辑'):actionLink('correct',m.id,'修正候选')}${actionLink('feedback',m.id,'反馈')}${actionLink('confidence',m.id,'置信度')}${!m.relation?actionLink('derive',m.id,'整理关系'):''}${m.pendingKnowledge?badge('待回写','amber'):''}</div>`;
}
function table(memories) {
  if(!memories.length)return '<div class="panel empty">当前范围没有符合条件的记忆。请调整筛选或切换 Agent。</div>';
  return `<div class="panel table-wrap"><table class="data-table"><thead><tr><th>记忆与来源</th><th>所在层</th><th>可信状态</th><th>共享范围</th><th>操作</th></tr></thead><tbody>${memories.slice(offset,offset+pageSize).map(m=>`<tr><td><div class="memory-title">${esc(m.text.slice(0,240))}${m.text.length>240?'…':''}</div><div class="metadata"><span>${m.id} · 第 ${m.revision} 版</span><span>${esc(m.evidence.at(-1).text)}</span></div></td><td><div class="actions">${badge('L2')}${m.pinned?badge('L1','green'):''}${m.core?badge('L3','green'):''}</div></td><td>${statusBadge(m)}<div class="metadata">处理置信：${esc({unrated:'未评估',low:'低',medium:'中',high:'高'}[platform.processingReviews.get(m.id)?.level||'unrated'])}${platform.processingReviews.get(m.id)?.needsReview?' · 待复核，暂停召回':''}</div></td><td>${esc(scopeName(m))}</td><td>${memoryActions(m)}</td></tr>`).join('')}</tbody></table></div><div class="toolbar section-gap">${button('previous-page','','上一页',false,offset===0?'disabled':'')}<span class="muted">${offset+1}–${Math.min(offset+pageSize,memories.length)} / ${memories.length}</span>${button('next-page','','下一页',false,offset+pageSize>=memories.length?'disabled':'')}</div>`;
}
function overview() {
  const list=platform.list(actor),core=platform.graph(actor,{includeUnreviewed:snapshot()}),summary=platform.summary(actor);
  const pending=list.filter(m=>platform.projections.get(m.id).dirty).length;
  const events=platform.state.events.filter(e=>list.some(m=>m.id===e.memoryId));
  const report = platform.state.dataset?.report;
  const importedInfo = report?`<section class="panel section-gap"><div class="panel-head"><h2>导入来源与完整性</h2>${badge('只读快照','green')}</div><div class="panel-body"><p>${report.databaseFacts} 条原始事实 · ${report.uniqueEntities} 个合并身份后的实体 · ${report.uniqueRelations} 条合并证据后的关系</p><p class="muted">${report.graphNotes} 个图谱笔记节点已遍历（克隆去重）。${report.redactedRecords} 个字段经过保守脱敏；${report.orphanRelations} 条端点缺失的关系未进入可浏览图谱。${report.orphanFactNotes||0} 份缺少引擎原事实的笔记仍作为历史来源保留。${report.reversedProjectionRefs} 条旧投影方向差异已标记并关联原关系，线上内容未改动。</p><p class="muted">快照：${esc(report.capturedAt)}。导入不提升可信度：现有信任分仅保留为历史元数据，未核实记录继续标为待核实。没有导入技能或客户端记忆文件。</p></div></section>`:'';
  return heading('让知识留下，让 Agent 自由切换',snapshot()?'正在浏览 soul 记忆库与现有 Trilium 图谱的脱敏快照。所有本页修改均不回写来源。':'统一维护事实、核心知识与技能。切换 Agent 后继续使用同一份资料。',button('navigate','memories','查看全部记忆'))+
    `<div class="metrics">${[['可访问的记忆',list.length,'事实、笔记内容与关系断言'],[snapshot()?'导入图谱关系':'核心知识',core.length,snapshot()?'包含待复核的既有关系':'已证实的结构化关系'],['L1 固定加载',summary.length,snapshot()?'未自动代选或导入客户端文件':'按需进入 Agent 上下文'],['待刷新视图',pending,'更正后统一更新']].map(([t,n,s])=>`<div class="metric"><small>${t}</small><strong>${n}</strong><span>${s}</span></div>`).join('')}</div>`+importedInfo+
    `<div class="columns"><section class="panel"><div class="panel-head"><h2>三层共同记忆</h2>${badge('同一份知识')}</div>${[
      ['L1','记忆文件 · 总结与压缩','管理文件，原文先归档，满容量自动压缩。',platform.fileList(actor).length,'files'],
      ['L2','快速检索库 · 事实与证据','可追溯的事实、来源、候选结论和更正历史。',list.length,'memories'],
      ['L3','原生知识图谱','平台维护核心知识，可通过插件与 Trilium 双向同步。',core.length,'graph'],
    ].map(([n,t,d,c,link])=>`<a class="layer" href="#${link}"><span class="layer-number">${n}</span><div><h3>${t}</h3><p>${d}</p></div><span class="layer-count">${c}</span></a>`).join('')}<div class="relation-note">提炼核心知识保留原始证据；进入常驻摘要不要求先进入图谱。</div></section>
    <section class="panel"><div class="panel-head"><h2>体验完整流程</h2>${badge('约 2 分钟')}</div><div class="panel-body steps"><div class="step"><div><p>核实一条待证事实</p><small>进入全部记忆，为 Twikoo 的部署观察补充确认依据。</small></div></div><div class="step"><div><p>提炼为核心知识</p><small>查看同一条记忆如何同时保留 L2 证据与 L3 关系。</small></div></div><div class="step"><div><p>切换 Agent，统一纠错</p><small>用 DSH 更正存储桶，在 Hermes 查看同一身份的新版本。</small></div></div><div class="step"><div><p>刷新摘要与笔记</p><small>旧摘要在同步前停止使用，笔记投影跟随同一来源版本。</small></div></div></div></section></div>
    <div class="columns section-gap"><section class="panel"><div class="panel-head"><h2>最近的知识变更</h2></div><div class="panel-body">${events.length?events.slice(0,5).map(e=>`<div class="activity"><p>${esc(platform.agent(e.actor).name)} · ${esc(labels[e.kind])}</p><small>${e.memoryId} · 第 ${e.revision} 版 · ${e.origin==='trilium'?'来自笔记编辑':'来自共同记忆'}</small></div>`).join(''):'<div class="activity"><p>所选资料已载入</p><small>执行核实、更正或提炼后，变更将在这里显示。</small></div>'}</div></section><section class="panel"><div class="panel-head"><h2>可信度与关联度分别管理</h2></div><div class="panel-body"><p class="muted">可信度看证据与确认状态。关联度看当前问题与实体的匹配。反复阅读、Agent 转述或进入摘要，都不会自动让事实变得更可信。</p></div></section></div>`;
}
function memories() {
  const list=platform.list(actor).filter(m=>(status==='all'||m.status===status)&&(!filter||m.text.toLowerCase().includes(filter.toLowerCase()))&&(recordType==='all'||(recordType==='facts'&&m.id.startsWith('fact:'))||(recordType==='notes'&&(m.id.startsWith('note-content:')||m.id.startsWith('orphan-note:')))||(recordType==='graph'&&m.relation)));
  return heading('L2 记忆数据库','短期知识与处理过程：入库、证据、置信评估、反馈和索引；长期知识正文在 L3 修改。')+
  `<div class="actions section-gap">${button('l2-tab','records','知识记录')}${button('l2-tab','vectors','向量索引')}${button('l2-tab','identity','唯一性与待复核')}</div>`+l2Body(list);
}
let l2Tab='records';
function l2Body(list){
  if(l2Tab==='vectors')return processing();
  if(l2Tab==='identity')return identityPanel();
  return `<div class="toolbar"><input class="search" id="memory-search" placeholder="搜索内容，例如 Twikoo" aria-label="搜索记忆" value="${esc(filter)}"><select id="status-filter" aria-label="可信状态">${[['all','全部状态'],['confirmed','已证实'],['candidate','待核实'],['disputed','存在争议']].map(([v,t])=>`<option value="${v}" ${status===v?'selected':''}>${t}</option>`).join('')}</select>${snapshot()?`<select id="record-filter" aria-label="记录类型">${[['all','全部记录'],['facts','原始数据库事实'],['notes','实体笔记与来源'],['graph','图谱关系断言']].map(([v,t])=>`<option value="${v}" ${recordType===v?'selected':''}>${t}</option>`).join('')}</select>`:''}<span class="muted">${list.length} 条 · 当前 Agent 可访问范围</span></div>`+table(list);
}
function identityPanel(){
  const reviews=[...platform.identityReviews.values()].filter(r=>platform.visible(r,actor));
  return `<section class="panel section-gap"><div class="panel-head"><h2>入库唯一性规则</h2>${badge(`${reviews.length} 条待判定`)}</div><div class="panel-body"><div class="steps"><div class="step"><p>L1 缓存不是新增实体的来源<small>保存来源记忆 ID 与版本；总结是派生视图，重复总结不能产生独立证据。提取只创建候选断言，不自动创建实体或关系。</small></p></div><div class="step"><p>L2 断言先解析再入库<small>相同范围、知识类型与规范化文本复用身份。相近表述、旧库多身份进入复核，不先建副本。相似度只做候选筛选。</small></p></div><div class="step"><p>实体由稳定标识确定<small>使用范围 + 类型 + 来源命名空间 + 外部 ID；沿用已知实体 ID。名称和别名仅查找，不能单独证明同一实体。无标识时人工绑定或批准新建。</small></p></div><div class="step"><p>关系由有方向的断言确定<small>范围 + 主体 ID + 受控关系类型 + 目标 ID + 否定/肯定 + 有效期。正文不是关系身份；改写与晋升不新建同一关系。</small></p></div></div><p class="muted">当前是单页串行原型；相近文本用词项规则提示，不能保证识别所有同义句。正式实现必须增加事务、唯一约束、幂等操作及合并重定向。</p></div></section><section class="panel section-gap"><div class="panel-head"><h2>入库待复核</h2></div><div class="panel-body">${reviews.length?reviews.slice(0,25).map(r=>`<div class="activity"><p>${esc(r.text)}</p><small>${esc(r.reason)} · 候选既有身份 ${r.matches.map(esc).join('、')}</small><small>未新建断言、实体或关系。人工合并处理界面待实现。</small></div>`).join(''):'<p class="muted">没有待判定的重复候选。已有库里的历史重复不会被自动删除或合并。</p>'}</div></section>`;
}
function summary() {
  const summaries=platform.summary(actor);
  return `<section class="panel section-gap"><div class="panel-head"><h2>固定加载内容</h2>${button('sync-all','','刷新缓存',true)}</div><div class="panel-body"><p>从 L2/L3 中选择需要固定提供给 Agent 的已核实知识，例如长期偏好、重要约束和项目背景。不是将三层全部汇总，也不是固定处理提示词。</p><p class="muted">当前原型按所选记录拼接上下文，没有调用模型生成摘要，也尚未实际注入 Agent。处理规则在 Skill 中管理；缓存内容不产生新的独立事实。</p></div></section>`+
  '<div class="guide">常驻摘要保存记忆身份与来源版本。知识更正后，过期摘要停止供 Agent 使用，刷新后恢复。</div>'+
  `<div class="panel">${summaries.length?summaries.map(s=>`<article class="summary-item"><div class="actions">${badge('L1','green')}${badge(s.ready?'已就绪':'待刷新',s.ready?'green':'amber')}<span class="muted">${s.id} · 来源第 ${s.revision} 版</span></div><blockquote>${s.ready?esc(s.text):'来源已更新，正在等待刷新；旧内容已停止使用。'}</blockquote><div class="metadata"><span>${s.ready?[...s.text].length:0} 字</span>${actionLink('pin',s.id,'移出常驻')}</div></article>`).join(''):'<div class="empty">可在全部记忆中，将已证实的内容设为常驻。</div>'}</div>`;
}
function graphWorkspace(){
  const workspace=platform.graphWorkspace(actor);
  if(!workspace.layoutStorage){
    const edges=platform.graph(actor,{includeUnreviewed:snapshot()}),nodeIds=new Set(edges.flatMap(m=>[m.subject,m.target]));
    const tags=new Set(platform.state.entities.filter(e=>nodeIds.has(e.id)).flatMap(e=>e.tags||[]));
    const source=snapshot()?'soul-trilium-snapshot':platform.state.dataset?.kind==='tag-region-demo'?'tag-region-demo':'demo';
    try{connectLayoutStorage(workspace,window.localStorage,`seraph:graph-layout:v1:${source}:${actor}`,{nodeIds,tags});}catch{workspace.layoutStorage={unavailable:true};workspace.layoutStorageMessage='浏览器布局存储不可用，本次仅在当前页生效。';}
  }
  return workspace;
}
function graph() {
  return graphView(platform,actor,{esc,heading,button,badge,filter,offset,pageSize,includeUnreviewed:snapshot(),workspace:graphWorkspace()});
}
function plugins(){return pluginView(platform,{heading,button,badge});}
function notes(noteEntityId){return workflowViews(platform,actor,{esc,heading,button,badge,actionLink,filter:'',offset:0,pageSize,noteEntityId,embedded:true}).notes();}

function skills() {
  if(!platform.state.skills.length)return heading('技能中心','统一管理记忆处理提示词、输出契约与发布版本。')+processingSkillCards(platform,{esc,button,badge})+'<p class="muted">没有导入真实 Agent 的技能；以上为原型内置处理模板。</p>';
  return heading('技能中心','一个技能本体，多种 Agent 适配。版本、依赖和分发状态集中管理。')+
  processingSkillCards(platform,{esc,button,badge})+`<div class="panel section-gap">${platform.state.skills.map(s=>`<section class="skill"><div class="skill-title"><div class="actions"><h2>${esc(s.name)}</h2>${badge(s.version,'green')}</div>${button('publish-skill',s.id,'发布演示修订')}</div><p class="skill-desc">${esc(s.description)}</p><div class="metadata"><span>统一技能 ID：${s.id}</span><span>能力依赖：${s.requires.map(esc).join('、')}</span><span>${s.history.length} 个版本，保留历史</span></div><div class="compat">${platform.state.agents.map(a=>{
    const supported=s.requires.every(r=>a.capabilities.includes(r));
    return `<button data-action="distribute-skill" data-id="${s.id}" data-agent="${a.id}" ${supported?'':'disabled'}>${esc(a.name)} · ${!supported?'缺少所需能力':s.deployments[a.id]===s.version?'当前版本':`${s.deployments[a.id]||'未分发'} → ${s.version}`}</button>`;
  }).join('')}</div><small class="muted">点击兼容的 Agent 可模拟分发当前版本。缺少能力时不宣称兼容；本原型不会下载或执行技能。</small></section>`).join('')}</div>`;
}
function agents() {
  return heading('Agent 接入','统一记忆接口，独立执行环境。此页展示适配契约与演示能力，尚未接入真实 Agent。')+
  `<div class="agent-grid">${platform.state.agents.map(a=>`<section class="agent-card">${badge('演示适配器')}<h2>${esc(a.name)}</h2><p class="muted">共享同一记忆来源<br>独立保留私有范围与工具能力</p><ul><li>当前可访问 ${platform.list(a.id).length} 条记忆</li><li>共享项目：演示图床</li><li>支持能力：${a.capabilities.map(esc).join('、')}</li></ul>${button('switch-agent',a.id,actor===a.id?'正在以此身份查看':'切换查看')}</section>`).join('')}</div>
  <section class="panel section-gap"><div class="panel-head"><h2>模拟跨 Agent 召回</h2>${badge('仅关键词匹配')}</div><div class="panel-body"><div class="toolbar"><input id="recall-query" class="search" placeholder="输入 Twikoo" aria-label="召回查询"><button class="button primary" data-action="recall">查询共同记忆</button></div>${snapshot()?'<label class="muted"><input type="checkbox" id="include-unreviewed" checked> 包含待核实的导入来源</label>':''}<div id="recall-results" class="muted">选择一个 Agent 后查询。返回结果保留共同记忆 ID、版本与来源，不依赖复制会话记录。</div></div></section>`+agentToolView({esc});
}
function saveIntegrationSettings(save){
  const form=document.querySelector('#settings-form'),data=new FormData(form);
  const config={expectedRevision:Number(form.dataset.revision),trilium:{baseUrl:data.get('triliumUrl'),tokenRef:data.get('triliumTokenRef'),entityRoot:data.get('entityRoot'),direction:data.get('direction'),conflict:'manual'},git:{repository:data.get('repository'),branch:data.get('branch'),directory:data.get('directory'),auth:data.get('gitAuth'),credentialRef:data.get('gitCredentialRef'),sync:data.get('gitSync'),publish:'review'}};
  try{
    if(save){platform.integrationSettings.save(config);render();}
    else{const validation=Object.assign(Object.create(Object.getPrototypeOf(platform.integrationSettings)),structuredClone(platform.integrationSettings));validation.save(config);}
    document.querySelector('#settings-result').textContent=save?'已保存本页非秘密配置。未连接服务，也未保存任何真实凭据。':'配置格式校验通过。尚未验证 Token、仓库权限或实际连接。';
  }catch(error){document.querySelector('#settings-result').textContent=error.message;}
}
function profiles(){return profilesView(platform,actor,{esc,heading,button,badge});}
let settingsTab='integrations';
function settings(){return heading('设置','配置插件、模型与凭据引用。')+`<div class="toolbar">${button('settings-tab','integrations','插件与 Git')}${button('settings-tab','models','语言模型与 Embedding')}${button('settings-tab','automation','自动记忆策略')}</div>`+(settingsTab==='automation'?automationView(platform,actor,{esc}):settingsTab==='models'?modelSettingsView(platform.modelService,{esc}):settingsView(platform,{esc,heading:()=>'',button,badge}));}
function saveModelSettings(form){
  const data=new FormData(form),base=kind=>({endpoint:data.get(kind+'Endpoint'),model:data.get(kind+'Model'),auth:data.get(kind+'Auth'),credentialRef:data.get(kind+'CredentialRef'),timeout:Number(data.get(kind+'Timeout'))});
  try{platform.modelService.save({language:{...base('language'),protocol:data.get('languageProtocol'),temperature:data.get('temperature')===''?null:Number(data.get('temperature')),maxOutput:Number(data.get('maxOutput'))},embedding:{...base('embedding'),dimensions:Number(data.get('dimensions')),batchSize:Number(data.get('batchSize')),metric:'cosine'},expectedRevision:Number(form.dataset.revision)});render();document.querySelector('#model-settings-result').textContent='模型配置已保存在本页，尚未调用模型。';}catch(error){document.querySelector('#model-settings-result').textContent=error.message;}
}
function render() {
  if(page==='summary'){page='files';l1Tab='fixed';}
  if(page==='notes')page='graph';
  if(page==='processing')page='memories';
  const activePages={...pages};
  for(const contribution of pluginContributions(platform,'navigation'))activePages[contribution.route]=[contribution.label,contribution.icon||'⊞'];
  if(!activePages[page])page='plugins';
  document.querySelector('#crumb').textContent=activePages[page][0];
  document.querySelector('#nav').innerHTML=Object.entries(activePages).filter(([id])=>id!=='settings').map(([id,[name,icon]])=>`<a href="#${id}" class="${page===id?'active':''}" ${page===id?'aria-current="page"':''}><span class="nav-icon" aria-hidden="true">${icon}</span>${name}</a>`).join('');
  const settingsLink=document.querySelector('#sidebar-settings');settingsLink.classList.toggle('active',page==='settings');if(page==='settings')settingsLink.setAttribute('aria-current','page');else settingsLink.removeAttribute('aria-current');
  document.querySelector('#actor').innerHTML=platform.state.agents.map(a=>`<option value="${a.id}" ${actor===a.id?'selected':''}>${esc(a.name)}</option>`).join('');
  const corePage=({overview,profiles,files,memories,processing,summary,graph,plugins,skills,agents,settings}[page]);
  main.innerHTML=corePage?corePage():platform.pluginHost.renderPage(page,{platform,actor,esc,heading,button,badge});
  graphControls=mountGraph(graphWorkspace());
  if(page==='graph')graphWorkspace().saveLayout?.();
}
function openEditor(kind,id) {
  dialog.classList.remove('wide-dialog');
  let m=platform.get(id,actor);
  const note=platform.knowledgeNotes.get(m.knowledgeNoteId);
  if(kind==='note-edit'&&note?.blocks[id])m={...m,...note.blocks[id],revision:m.revision};
  editor={kind,id,revision:m.revision,actor,noteRevision:note?.revision};
  document.querySelector('#edit-title').textContent=kind==='detail'?'记忆详情':kind==='confirm'?'核实来源':kind==='dispute'?'标记争议':kind==='note-edit'?'从笔记更正':'统一纠错';
  document.querySelector('#edit-description').textContent=`${m.id} · 第 ${m.revision} 版 · ${scopeName(m)}`;
  let fields='';
  if(kind==='detail') {
    fields=`<p class="full-memory">${esc(m.text)}</p><div class="actions">${statusBadge(m)}${m.core?badge('核心知识','green'):badge('证据记录')}${m.status==='confirmed'?actionLink('dispute',m.id,'标记争议'):''}${m.imported?badge('导入 · 未自动核实','amber'):''}</div>${m.sourceFactId?`<p class="muted">原事实 ID：${esc(m.sourceFactId)} · 历史信任分：${esc(m.legacyTrust??'无')}（不直接转换为可信概率）</p>`:''}${m.noteId?`<p class="muted">原笔记：${esc(m.noteId)} · <a href="https://tm.sadd.ing/#root/${esc(m.noteId)}" target="_blank" rel="noopener noreferrer">打开原笔记</a></p>`:''}<h3 class="section-gap">来源</h3>${m.evidence.map(e=>`<div class="source-row"><span>${esc(e.text)}<small class="muted" style="display:block">${esc(e.id)}${e.projectionDirectionMismatch?' · 笔记与引擎方向相反，待复核':''}</small></span>${badge(e.strong?'已确认来源':'待验证',e.strong?'green':'amber')}</div>`).join('')}${m.sourceVariants?.length?`<details class="section-gap"><summary>笔记侧的原文版本（${m.sourceVariants.length}）</summary>${m.sourceVariants.map(v=>`<small class="muted">${esc(v.noteId)}</small><p class="full-memory">${esc(v.text)}</p>`).join('')}</details>`:''}<h3 class="section-gap">历史版本</h3>${m.history.length?m.history.slice().reverse().map(h=>`<div class="history-row"><small class="muted">第 ${h.revision} 版 · ${esc(labels[h.status])}</small><p>${esc(h.text)}</p><small class="muted">变更依据：${esc(h.reason)}</small></div>`).join(''):'<p class="muted">当前为初始版本，尚无更正历史。</p>'}`;
  } else if(kind==='confirm') fields=`<p>${esc(m.text)}</p><label>确认依据<textarea name="evidence" required placeholder="例如：已核对实际配置中的部署绑定"></textarea></label>`;
  else if(kind==='dispute') fields=`<p>${esc(m.text)}</p><label>争议原因<textarea name="reason" required></textarea></label>`;
  else fields=`${m.core?`<label>关系类型<input name="predicate" aria-label="关系类型" value="${esc(m.predicate)}" required></label>`:''}<label>更正后的内容<textarea name="text" required>${esc(m.text)}</textarea></label>${m.target?`<label>关系目标<select name="target" aria-label="关系目标">${platform.state.entities.filter(e=>e.type===entity(m.target).type).map(e=>`<option value="${e.id}" ${m.target===e.id?'selected':''}>${esc(e.name)} · ${esc(e.type)}</option>`).join('')}</select></label>`:''}${kind==='note-edit'?`<label>人工补充（原样保留）<textarea name="manualText">${esc(note?.manualText||'')}</textarea></label>`:''}<label>更正依据<textarea name="reason" required placeholder="说明来自用户确认、配置核对或笔记修改的依据"></textarea></label><p class="muted">沿用同一记忆身份。平台更正直接更新原生图谱。Trilium 副本的修改需通过同步插件导入。</p>`;
  document.querySelector('#edit-fields').innerHTML=fields;
  document.querySelector('#edit-error').textContent='';
  dialog.querySelector('[type="submit"]').hidden=kind==='detail';
  dialog.showModal();
}
function apply(kind,id,data={}) {
  const m=platform.get(id,actor);
  const note=platform.knowledgeNotes.get(m.knowledgeNoteId||entity(m.subject)?.noteId);
  return platform.apply({operationId:crypto.randomUUID(),actor,kind,memoryId:id,expectedRevision:m.revision,expectedNoteRevision:note?.revision,data});
}
function workbenchEditor(kind,id) {
  let title='',fields='',description='',readOnly=false;
  const managed=['model-plan','profile-preset-new','profile-preset-copy','profile-preset-edit','profile-new','profile-edit','profile-history','profile-preview','edit-entity','file-new','file-config','file-extract','prompt-compress','prompt-extract','extraction-run','processing-skill-edit','processing-skill-publish','processing-skill-history','processing-skill-template'];
  dialog.classList.toggle('wide-dialog',managed.includes(kind));
  if(!managed.includes(kind))return false;
  if(kind==='model-plan'){
    title='模型调用契约预览';readOnly=true;
    fields=`<p class="muted">以下是独立平台任务接口，不是已发送请求。配置不同模型后可复用同一任务协议；真实执行器尚未接入。</p>`;
    for(const task of ['compress','extract','disambiguate','embed']){try{const plan=platform.modelService.plan({task,input:'示例资料：请保留原始证据，不自动创建实体。',operationId:'preview-'+task,source:{id:'preview',revision:1,scope:'shared'},skill:task==='compress'?{id:'memory-compress',version:'1.0.0'}:task==='extract'?{id:'knowledge-extract',version:'1.0.0'}:null});fields+=`<h3>${esc(task)}</h3><pre class="file-content">${esc(JSON.stringify(plan,null,2))}</pre>`;}catch(error){fields+=`<p>${esc(task)}：${esc(error.message)}</p>`;}}
  } else if(kind.startsWith('profile-preset-')){
    const store=platform.profileFiles,preset=kind==='profile-preset-new'?null:store.presets.get(id);editor.presetRevision=preset?.revision;
    title=kind==='profile-preset-new'?'新建画像方案':kind==='profile-preset-copy'?'复制画像方案':'编辑画像方案';
    fields=`<label>方案名称<input name="presetName" aria-label="画像方案名称" value="${esc(kind==='profile-preset-edit'?preset.name:'')}" required></label><label>方案说明<textarea name="presetDescription" aria-label="画像方案说明">${esc(kind==='profile-preset-edit'?preset.description:'')}</textarea></label><p class="muted">${kind==='profile-preset-new'?'从空白 SOUL.md、USER.md 模板开始。':kind==='profile-preset-copy'?'复制当前可访问文件内容；新方案的文件和版本独立，保留复制来源。':'修改名称和说明，不改变文件身份。'} 仅影响本页原型，不改实际 Agent 文件。</p>`;
  } else if(kind.startsWith('profile-')){
    const isNew=kind==='profile-new',store=platform.profileFiles;
    if(kind==='profile-preview'){
      title='完整加载内容预览';readOnly=true;
      fields=store.context(actor).map(f=>`<h3>${esc(f.path)} · 第 ${f.revision} 版</h3><pre class="file-content">${esc(f.content)}</pre>`).join('')||'<p>没有启用的文件。</p>';
    }else{
      const file=isNew?{path:'IDENTITY.md',category:'other',scope:'shared',content:'',order:30,enabled:true}:store.get(id,actor);
      editor.revision=file.revision;description=isNew?'新文件只存在本页':`${file.path} · 第 ${file.revision} 版`;
      if(kind==='profile-history'){
        title='画像文件版本历史';readOnly=true;
        fields=`<h3>当前第 ${file.revision} 版</h3><pre class="file-content">${esc(file.content)}</pre>`+file.history.slice().reverse().map(h=>`<section class="history-row"><h3>第 ${h.revision} 版 · 顺序 ${h.order} · ${h.enabled?'启用':'停用'}</h3><p>${esc(h.reason)}</p><pre class="file-content">${esc(h.content)}</pre></section>`).join('');
      }else{
        title=isNew?'添加画像文件':'编辑画像文件';
        fields=(isNew?`<label>文件名<input name="profilePath" aria-label="画像文件名" value="${file.path}" required></label><label>用途<select name="profileCategory" aria-label="画像文件用途"><option value="identity">身份与行为</option><option value="user">用户偏好</option><option value="other" selected>其他画像文件</option></select></label><label>适用范围<select name="profileScope" aria-label="画像适用范围"><option value="shared">多 Agent 共享</option><option value="agent:${actor}">当前 Agent 私有</option></select></label>`:'')+`<label>完整内容<textarea name="profileContent" aria-label="画像文件内容" class="large-editor">${esc(file.content)}</textarea></label><label>加载顺序<input type="number" name="profileOrder" aria-label="画像加载顺序" min="0" max="999" value="${file.order}" required></label><label><input type="checkbox" name="profileEnabled" ${file.enabled?'checked':''}> 启用此文件</label>${isNew?'':'<label>修改说明<textarea name="profileReason" aria-label="画像修改说明" required></textarea></label>'}<p class="muted">人工维护，不参与自动总结覆盖。当前不会修改磁盘文件或实际 Agent 配置。</p>`;
      }
    }
  } else if(kind==='edit-entity'){
    const entity=platform.editableEntity(id,actor);editor.revision=entity.revision||1;
    title='编辑图谱实体';description=entity.id;
    fields=`<label>实体名称<input name="entityName" aria-label="实体名称" value="${esc(entity.name)}" required></label><label>实体类型<input name="entityType" aria-label="实体类型" value="${esc(entity.type)}" required></label><label>标签（逗号分隔）<input name="entityTags" aria-label="实体标签" value="${esc((entity.tags||[]).join(', '))}"></label><label>实体说明<textarea name="entityDescription" aria-label="实体说明">${esc(entity.description||'')}</textarea></label><label>修改依据<textarea name="entityReason" aria-label="实体修改依据" required></textarea></label><p class="muted">沿用实体 ID，旧名称保留为别名；不会擅自改写来源事实。</p>${pluginContributions(platform,'graph.node').map(c=>button('plugin-command',c.command,c.label,false,`data-entity="${esc(id)}"`)).join('')}`;
  } else if(kind==='file-new') {
    title='添加虚拟记忆文件';
    const scopes=['shared',...platform.agent(actor).projects.map(p=>'project:'+p),'agent:'+actor];
    fields=`<p class="muted">粘贴全文，不读取或覆盖磁盘文件。</p><label>文件路径<input name="path" aria-label="文件路径" value="memory/NOTES.md" required></label><label>共享范围<select name="scope" aria-label="文件共享范围">${scopes.map(scope=>`<option value="${esc(scope)}">${esc(scope)}</option>`).join('')}</select></label><label>完整内容<textarea name="content" aria-label="新文件完整内容" class="large-editor" required></textarea></label>`;
  } else if(kind.startsWith('processing-skill-')) {
    const s=platform.processingSkills.get(id);editor.revision=s.draftRevision;description=`${s.id} · 当前发布 ${s.version}`;
    if(kind==='processing-skill-edit') {
      title='编辑 Skill 草稿';
      fields=`<p class="muted">保留 {{content}} 作为完整资料占位符。另支持 {{budget}}、{{scope}}、{{schema}}。保存不覆盖发布版本，使用前需要发布并为文件选择该版本。</p><label>提示词<textarea name="instructions" aria-label="Skill 提示词" class="large-editor" required>${esc(s.draft)}</textarea></label>`;
    } else if(kind==='processing-skill-publish') {
      title='发布 Skill 新版本';fields=`<label>版本说明<textarea name="note" aria-label="版本说明" required></textarea></label><h3 class="section-gap">将发布的完整草稿</h3><pre class="file-content">${esc(s.draft)}</pre>`;
    } else if(kind==='processing-skill-history') {
      title='Skill 版本历史';readOnly=true;
      fields=s.releases.slice().reverse().map(r=>`<section class="history-row"><h3>${esc(r.version)}</h3><p>${esc(r.note)}</p><pre class="file-content">${esc(r.instructions)}</pre></section>`).join('');
    } else {
      title='内置 Skill 模板';readOnly=true;fields=`<p class="muted">这是随原型提供的初始版本，可复制到草稿编辑。固定规则仍由平台校验。</p><pre class="file-content">${esc(s.releases[0].instructions)}</pre>`;
    }
  } else if(kind==='extraction-run') {
    title='提取结果与完整来源';readOnly=true;
    const run=platform.extractionRuns.find(r=>r.id===id);
    if(!run||!platform.visible({scope:run.source.scope},actor))return false;
    fields=`<p class="muted">${esc(run.id)} · 未调用模型 · 来源第 ${run.source.revision} 版 · ${run.reviewCount||0} 条等待唯一性复核</p><h3>审核后的候选知识</h3>${run.output.candidates.map(c=>`<section class="history-row"><strong>${esc(knowledgeKinds[c.kind])} · 待核实</strong><p>${esc(c.text)}</p><small class="muted">第 ${c.evidence.line_start}–${c.evidence.line_end} 行</small><blockquote class="evidence-quote">${esc(c.evidence.quote)}</blockquote></section>`).join('')}<details><summary>查看结构化 JSON 结果</summary><pre class="file-content">${esc(JSON.stringify(run.output,null,2))}</pre></details><h3>入库身份</h3><p>${run.memoryIds.map(esc).join('、')||'无'}</p><h3>完整来源快照</h3><pre class="file-content">${esc(run.sourceContent)}</pre>`;
  } else {
    const f=platform.file(id,actor);editor.revision=f.revision;description=`${f.path} · 来源第 ${f.revision} 版`;
    if(kind==='file-config') {
      title='选择处理 Skill 版本';
      fields=['compress','extract'].map((key,i)=>{const skill=platform.processingSkills.get(i===0?'memory-compress':'knowledge-extract');return `<label>${i===0?'压缩 Skill 版本':'知识提取 Skill 版本'}<select name="${key}" aria-label="${i===0?'压缩 Skill 版本':'知识提取 Skill 版本'}">${skill.releases.slice().reverse().map(r=>`<option value="${r.version}" ${f.processing[key]===r.version?'selected':''}>${r.version} · ${esc(r.note)}</option>`).join('')}</select></label>`;}).join('')+'<p class="muted">选择旧版本即可回退；已有归档和提取结果仍记录当时使用的版本。</p>';
    } else if(kind==='file-extract') {
      title='审核知识提取结果';
      const draft=platform.extractionDraft(id,actor);
      editor.extractionDraft=draft;
      fields=`<p class="muted">当前为逐行生成的本地草稿，未调用模型。请选择值得保留的知识，调整类型和表述。复合句请先在文件中拆分；审核只进入第二层候选区，不直接晋升图谱。</p>${draft.candidates.length?'':'<p>没有可提取的内容，空行、标题及疑似敏感行已跳过。</p>'}${draft.candidates.map((c,i)=>`<section class="history-row"><label><input type="checkbox" name="include-${i}" checked> 保留第 ${i+1} 项</label><label>知识类型<select name="kind-${i}" aria-label="第 ${i+1} 项知识类型">${Object.entries(knowledgeKinds).map(([key,name])=>`<option value="${key}" ${key===c.kind?'selected':''}>${name}</option>`).join('')}</select></label><label>知识内容<textarea name="text-${i}" aria-label="第 ${i+1} 项知识内容">${esc(c.text)}</textarea></label><small class="muted">依据：来源第 ${f.revision} 版 · 第 ${c.evidence.line_start}–${c.evidence.line_end} 行</small><blockquote class="evidence-quote">${esc(c.evidence.quote)}</blockquote></section>`).join('')}<label><input type="checkbox" name="reviewed" required> 我已检查候选、原文依据和敏感内容</label><details class="section-gap"><summary>查看结构化 JSON 草稿</summary><pre class="file-content">${esc(JSON.stringify(draft,null,2))}</pre></details><details class="section-gap"><summary>查看完整原文与行号</summary><pre class="file-content">${esc(f.content.split('\n').map((line,i)=>`${i+1}  ${line}`).join('\n'))}</pre></details>`;
    } else {
      title=kind==='prompt-compress'?'完整压缩提示词':'完整知识提取提示词';readOnly=true;
      fields=`<p class="muted">以下为所选发布版本的提示词，已代入全文；当前不会发送给模型。固定约束：保留来源和范围、不提升可信度、不自动晋升。</p><pre class="file-content">${esc(platform.prompt(id,kind==='prompt-compress'?'compress':'extract',actor))}</pre>`;
    }
  }
  document.querySelector('#edit-title').textContent=title;
  document.querySelector('#edit-description').textContent=description;
  document.querySelector('#edit-fields').innerHTML=fields;
  document.querySelector('#edit-error').textContent='';
  dialog.querySelector('[type="submit"]').hidden=readOnly;
  dialog.showModal();return true;
}
function submitWorkbench(form) {
  const e=editor;
  if(e.flow==='profile-preset-new'||e.flow==='profile-preset-copy'){platform.profileFiles.createPreset({name:form.get('presetName'),description:form.get('presetDescription'),copyFrom:e.flow==='profile-preset-copy'?e.id:null},e.actor);return true;}
  if(e.flow==='profile-preset-edit'){platform.profileFiles.editPreset(e.id,{name:form.get('presetName'),description:form.get('presetDescription'),expectedRevision:e.presetRevision});return true;}
  if(e.flow==='profile-new'){platform.profileFiles.add({path:form.get('profilePath'),category:form.get('profileCategory'),scope:form.get('profileScope'),content:form.get('profileContent'),order:Number(form.get('profileOrder')),enabled:form.has('profileEnabled')},e.actor);return true;}
  if(e.flow==='profile-edit'){platform.profileFiles.update(e.id,{content:form.get('profileContent'),order:Number(form.get('profileOrder')),enabled:form.has('profileEnabled'),reason:form.get('profileReason'),expectedRevision:e.revision},e.actor);return true;}
  if(e.flow==='edit-entity'){platform.editEntity(e.id,{name:form.get('entityName'),type:form.get('entityType'),description:form.get('entityDescription'),tags:form.get('entityTags').split(/[,，]/).map(t=>t.trim()).filter(Boolean),reason:form.get('entityReason'),expectedRevision:e.revision},e.actor);return true;}
  if(e.flow==='file-new'){platform.addFile({path:form.get('path'),content:form.get('content'),scope:form.get('scope')},e.actor);return true;}
  if(e.flow==='file-config'){platform.configureFile(e.id,{compress:form.get('compress'),extract:form.get('extract'),expectedRevision:e.revision},e.actor);return true;}
  if(e.flow==='file-extract'){
    if(!form.has('reviewed'))throw new Error('请先审核候选内容。');
    const output=structuredClone(e.extractionDraft);
    output.candidates=output.candidates.flatMap((c,i)=>form.has(`include-${i}`)?[{...c,kind:form.get(`kind-${i}`),text:form.get(`text-${i}`)}]:[]);
    platform.importExtraction(e.id,output,e.actor);return true;
  }
  if(e.flow==='processing-skill-edit'){platform.processingSkills.edit(e.id,{instructions:form.get('instructions'),expectedRevision:e.revision});return true;}
  if(e.flow==='processing-skill-publish'){platform.processingSkills.publish(e.id,{note:form.get('note'),expectedRevision:e.revision});return true;}
  return false;
}
function openFlowEditor(kind,id) {
  let fields='',title='',description='';
  editor={flow:kind,id,actor};
  if(workbenchEditor(kind,id))return;
  if(kind.startsWith('file-')) {
    const file=platform.file(id,actor);editor.revision=file.revision;description=`${file.path} · 原型第 ${file.revision} 版`;
    if(kind==='file-edit') {
      title='编辑记忆文件';
      fields=`<label>内容<textarea name="text" aria-label="记忆文件内容" required>${esc(file.content)}</textarea></label><label>容量预算（字符）<input type="number" name="capacity" aria-label="容量预算" min="100" max="100000" value="${file.capacity}" required></label><label><input type="checkbox" name="automatic" ${file.automatic?'checked':''}> 达到策略容量阈值自动总结</label><p class="muted">满容量时先归档完整原文、写入第二层并建立验证向量，成功后才压缩文件。</p>`;
    } else if(kind==='file-summary') {
      title='手动总结';
      fields=`<p class="muted">提取式草稿，可手动编辑；最多 ${Math.floor(file.capacity*.4)} 字符。完整原文会先归档，未选入总结的内容仍可追溯。</p><label>总结内容<textarea name="summary" aria-label="手动总结内容">${esc(extractiveSummary(file.content,Math.floor(file.capacity*.4)))}</textarea></label>`;
    } else {
      title='原文归档';
      fields=platform.fileArchive.filter(a=>a.fileId===id).slice().reverse().map(a=>`<section class="history-row"><h3>来源第 ${a.revision} 版 · ${a.mode}</h3><p class="muted">第二层：${a.memoryIds.map(esc).join('、')}</p><pre class="file-content">${esc(a.content)}</pre></section>`).join('')||'<p class="muted">尚未总结或压缩。原文仍完整保存在当前虚拟记忆文件中。</p>';
    }
  } else {
    const m=platform.get(id,actor);editor.revision=m.revision;description=`${id} · 第 ${m.revision} 版`;
    if(kind==='knowledge-template') {title='Trilium 知识模板';fields=`<pre class="file-content">${esc(platform.template(id,actor))}</pre>`;}
    if(kind==='confidence'){const review=platform.processingReviews.get(id)||{revision:0,level:'unrated'};editor.reviewRevision=review.revision;title='调整处理置信度';fields=`<p>${esc(m.text)}</p><label>置信等级<select name="level" aria-label="置信等级">${[['unrated','未评估'],['low','低'],['medium','中'],['high','高']].map(([value,label])=>`<option value="${value}" ${review.level===value?'selected':''}>${label}</option>`).join('')}</select></label><label>评估依据<textarea name="reason" aria-label="置信度评估依据" required></textarea></label><p class="muted">这是人工对处理结果的评估等级，不是统计概率，不改 L3 正文，不自动证实或晋升。</p>`;}
    if(kind==='feedback') {
      title='反馈与可信度复核';fields=`<p>${esc(m.text.slice(0,300))}</p><label>反馈类型<select name="kind" aria-label="反馈类型"><option value="helpful">有帮助，内容符合本次使用</option><option value="wrong">不准确，需要复核</option></select></label><label>原因<textarea name="reason" aria-label="反馈原因" required></textarea></label><p class="muted">有帮助不自动增加可信度；不准确会将处理结果标记待复核并暂停召回，不改写 L3 正文，原始来源保留。</p>`;
    }
    if(kind==='derive') {
      const options=platform.state.entities.map(e=>`<option value="${esc(e.id)}">${esc(e.name)} · ${esc(e.type)}</option>`).join('');
      title='从事实整理关系';fields=`<p class="muted">原始事实保持不变；相同范围、主体、关系和目标复用已有断言。</p><label>主体<select name="subject" aria-label="关系主体">${options}</select></label><label>关系<select name="predicate" aria-label="关系类型"><option>使用</option><option>运行于</option><option>依赖于</option><option>属于</option><option>解析到</option></select></label><label>目标<select name="target" aria-label="整理关系目标">${options}</select></label><label>来源依据<textarea name="reason" aria-label="关系来源依据" required></textarea></label><label><input type="checkbox" name="confirmed"> 我已核实关系与来源一致</label>`;
    }
  }
  document.querySelector('#edit-title').textContent=title;
  document.querySelector('#edit-description').textContent=description;
  document.querySelector('#edit-fields').innerHTML=fields;
  document.querySelector('#edit-error').textContent='';
  dialog.querySelector('[type="submit"]').hidden=['knowledge-template','file-archive'].includes(kind);
  dialog.showModal();
}
function submitFlow(form) {
  const e=editor;
  if(submitWorkbench(form))return;
  if(e.flow==='file-edit')platform.saveFile(e.id,{text:form.get('text'),capacity:Number(form.get('capacity')),automatic:form.has('automatic'),expectedRevision:e.revision},e.actor);
  if(e.flow==='file-summary')platform.summarizeFile(e.id,{mode:'manual',manualText:form.get('summary')},e.actor);
  if(e.flow==='confidence')platform.assess(e.id,{level:form.get('level'),reason:form.get('reason'),expectedRevision:e.reviewRevision},e.actor);
  if(e.flow==='feedback')platform.feedbackOn(e.id,form.get('kind'),form.get('reason'),e.actor);
  if(e.flow==='derive')platform.deriveRelation(e.id,{subject:form.get('subject'),target:form.get('target'),predicate:form.get('predicate'),reason:form.get('reason'),confirmed:form.has('confirmed')},e.actor);
}
document.addEventListener('click',e=>{
  if(e.target.closest('[data-close]')){dialog.close();return;}
  const el=e.target.closest('[data-action]');if(!el)return;
  const action=el.dataset.action,id=el.dataset.id;
  if(action==='automation-run'){run(()=>platform.automation.run(actor),'本页自动流程已执行；未调用真实模型。');return;}
  if(action==='settings-tab'){settingsTab=id;render();return;}
  if(action==='l1-tab'){l1Tab=id;render();return;}
  if(action==='l2-tab'){l2Tab=id;offset=0;filter='';render();return;}
  if(action==='settings-save'||action==='settings-check'){saveIntegrationSettings(action==='settings-save');return;}
  if(action==='gateway-toggle'){run(()=>platform.pluginHost.invoke('mcp-gateway.toggle',{id}));return;}
  if(action==='gateway-call'){run(()=>platform.pluginHost.invoke('mcp-gateway.call',{id,actor}));return;}
  if(['model-plan','profile-preset-new','profile-preset-copy','profile-preset-edit','profile-new','profile-edit','profile-history','profile-preview','edit-entity','file-new','file-config','file-extract','prompt-compress','prompt-extract','extraction-run','processing-skill-edit','processing-skill-publish','processing-skill-history','processing-skill-template','file-edit','file-summary','file-archive','knowledge-template','feedback','confidence','derive'].includes(action)){try{openFlowEditor(action,id);}catch(error){toast(error.message);}return;}
  if(action==='file-auto'){run(()=>platform.summarizeFile(id,{mode:'automatic'},actor),'已先归档原文，再写入记忆库、建立验证向量并总结。');return;}
  if(action==='index-memory'){run(()=>platform.indexMemory(id,actor),'已生成本地词项验证向量；不是语义 embedding。');return;}
  if(action==='plugin-lifecycle'){run(()=>{const host=platform.pluginHost;host.running(id)?host.stop(id):host.start(id,host.get(id).manifest.capabilities);});return;}
  if(action==='plugin-toggle'){platform.triliumEnabled=!platform.triliumEnabled;render();return;}
  if(action==='graph-region-demo'){openTagRegionDemo();return;}
  if(action==='graph-overview-expand'){const workspace=graphWorkspace();workspace.type=id;workspace.tag='all';workspace.selected.clear();offset=0;render();return;}
  if(action==='graph-overview-close'){document.querySelector('#graph-plugin-panel').innerHTML='';return;}
  if(['graph-auto-layout','graph-manual-layout','graph-select-page','graph-select-range','graph-clear-selection'].includes(action)){
    const workspace=graphWorkspace(),query=workspace.query(platform.state.entities,platform.graph(actor,{includeUnreviewed:snapshot()}),filter);
    if(action==='graph-auto-layout'){workspace.layout='auto';for(const edge of query.matching.slice(offset,offset+workspace.limit)){workspace.positions.delete(edge.subject);workspace.positions.delete(edge.target);}}
    if(action==='graph-manual-layout')workspace.layout='manual';
    if(action==='graph-select-page')workspace.select(query.matching.slice(offset,offset+workspace.limit).flatMap(m=>[m.subject,m.target]));
    if(action==='graph-select-range')workspace.select(query.nodeIds);
    if(action==='graph-clear-selection')workspace.selected.clear();render();return;
  }
  if(action==='graph-zoom-in'){graphControls?.zoom(1.2);return;}
  if(action==='graph-zoom-out'){graphControls?.zoom(1/1.2);return;}
  if(action==='graph-fit'){graphControls?.reset();return;}
  if(action==='plugin-command'){e.preventDefault();try{const result=platform.pluginHost.invoke(id,{actor,entityId:el.dataset.entity});if(result?.view==='trilium-sync'){dialog.close();if(page!=='graph'){page='graph';location.hash='graph';render();}document.querySelector('#graph-plugin-panel').innerHTML=notes(result.entityId);document.querySelector('#graph-plugin-panel').scrollIntoView({behavior:'smooth'});}else if(result?.view==='graph-overview'){const workspace=graphWorkspace(),query=workspace.query(platform.state.entities,platform.graph(actor,{includeUnreviewed:snapshot()}),filter);document.querySelector('#graph-plugin-panel').innerHTML=overviewView(platform.state.entities,query.matching,{esc,button});document.querySelector('#graph-plugin-panel').scrollIntoView({behavior:'smooth'});}else toast(result?.message||'插件操作已完成。');}catch(error){toast(error.message);}return;}
  if(action==='push-note'){if(platform.integrationSettings.trilium.direction==='pull'){toast('当前插件设置仅允许从 Trilium 拉取。');return;}run(()=>platform.pluginHost.invoke('trilium.push',{id,actor}),'已模拟同步到 Trilium，人工补充已保留。');return;}
  if(action==='pull-note'){if(platform.integrationSettings.trilium.direction==='push'){toast('当前插件设置仅允许向 Trilium 推送。');return;}run(()=>platform.pluginHost.invoke('trilium.pull',{id,actor}),'已通过插件导入原生图谱。向量待重建，常驻摘要待刷新。');return;}
  if(action==='vector-search'){
    const query=document.querySelector('#vector-query').value;
    if(!query.trim()){toast('请输入要查询的主题。');return;}
    const matches=platform.similar(query,actor);
    document.querySelector('#vector-results').innerHTML=matches.length?matches.map(m=>`<div class="activity"><p>${esc(m.text.slice(0,250))}</p><small>${esc(m.id)} · 词项余弦相似度 ${m.similarity.toFixed(3)} · ${esc(labels[m.status])}</small></div>`).join(''):'没有可用的当前版本向量，请先为记录建立索引。';return;
  }
  if(['detail','correct','confirm','dispute','note-edit'].includes(action)){openEditor(action,id);return;}
  if(action==='navigate'){location.hash=id;return;}
  if(action==='previous-page'){offset=Math.max(0,offset-(page==='graph'?graphWorkspace().limit:pageSize));render();return;}
  if(action==='next-page'){offset+=page==='graph'?graphWorkspace().limit:pageSize;render();return;}
  if(action==='switch-agent'){actor=id;render();toast(`现在以 ${platform.agent(actor).name} 查看同一份记忆`);return;}
  if(action==='recall') {
    const query=document.querySelector('#recall-query').value;
    const results=platform.search(actor,query,{includeUnreviewed:Boolean(document.querySelector('#include-unreviewed')?.checked)});
    document.querySelector('#recall-results').innerHTML=results.length?`<p>命中 ${results.length} 条；最多展示前 25 条。导入状态保留，不作为已核实结论。</p>`+results.slice(0,25).map(m=>`<div class="activity"><p>${esc(m.text)}</p><small>${m.id} · 第 ${m.revision} 版 · ${esc(m.evidence.at(-1).text)} · ${labels[m.status]}</small></div>`).join(''):'没有命中当前范围内的已证实记忆。不会编造答案。';return;
  }
  if(action==='promote')run(()=>apply('promote',id),'已晋升到平台原生知识图谱；可另行同步 Trilium。');
  if(action==='pin')run(()=>apply('pin',id),'常驻选择已更新，刷新后生成新的记忆文件摘要。');
  if(action==='sync')run(()=>platform.sync(id,actor),'笔记与摘要已在演示状态中同步。');
  if(action==='sync-all')run(()=>platform.syncAll(actor),'当前可访问范围的笔记与摘要已刷新。');
  if(action==='publish-skill')run(()=>platform.publishSkill(id),'演示修订已发布，旧版本继续保留。');
  if(action==='distribute-skill')run(()=>platform.distributeSkill(id,el.dataset.agent),'演示分发完成，未安装或运行实际技能。');
});
document.querySelector('#edit-form').addEventListener('submit',e=>{
  e.preventDefault();if(!editor||editor.kind==='detail')return;
  if(editor.flow){try{submitFlow(new FormData(e.target));dialog.close();render();toast('本页流程已更新；没有修改线上文件、记忆库或 Trilium。');}catch(error){document.querySelector('#edit-error').textContent=error.message;}return;}
  const data=Object.fromEntries(new FormData(e.target));
  const op={operationId:crypto.randomUUID(),expectedNoteRevision:editor.noteRevision,actor:editor.actor,kind:editor.kind==='note-edit'?'correct':editor.kind,memoryId:editor.id,expectedRevision:editor.revision,data};
  try {
    editor.kind==='note-edit'?platform.noteEdit(op):platform.apply(op);
    dialog.close();render();toast('操作已保存。原生图谱更正即时生效，Trilium 修改通过插件同步；原文与旧版本保留。');
  } catch(error){document.querySelector('#edit-error').textContent=error.message;}
});
document.addEventListener('change',e=>{
  if(e.target.id==='actor'){actor=e.target.value;offset=0;dialog.close();render();}
  if(e.target.id==='dataset'){const url=new URL(location.href);url.searchParams.delete('demo');history.replaceState(null,'',url);dataset=e.target.value;platform=new MemoryPlatform(snapshot()?importedSeed:seed);filter='';offset=0;status='all';recordType='all';dialog.close();updateDatasetLabel();render();}
  if(e.target.id==='record-filter'){recordType=e.target.value;offset=0;render();}
  if(e.target.id==='status-filter'){status=e.target.value;offset=0;render();}
  if(e.target.name==='target'&&editor){
    const m=platform.get(editor.id,editor.actor);
    dialog.querySelector('[name="text"]').value=`${entity(m.subject).name} ${m.predicate} ${entity(e.target.value).name}。`;
  }
});
document.addEventListener('input',e=>{
  if(e.target.id==='memory-search'){
    const pos=e.target.selectionStart;filter=e.target.value;offset=0;render();const input=document.querySelector('#memory-search');input.focus();input.setSelectionRange(pos,pos);
  }
});
document.querySelector('#reset').addEventListener('click',()=>{platform=new MemoryPlatform(snapshot()?importedSeed:platform.state.dataset?.kind==='tag-region-demo'?tagRegionDemo():seed);if(platform.state.dataset?.kind==='tag-region-demo'){graphWorkspace().tagRegions.enable('主机');graphWorkspace().tagRegions.enable('生产');}filter='';offset=0;status='all';recordType='all';dialog.close();render();toast('已恢复所选资料，未修改任何源数据。');});
window.addEventListener('hashchange',()=>{page=location.hash.slice(1);filter='';offset=0;status='all';recordType='all';render();});
render();

function updateDatasetLabel() {
  document.querySelector('#data-notice').textContent=snapshot()?'真实资料的脱敏快照 · 知识修改仅本页模拟，不回写来源；图谱布局保存在当前浏览器。':'演示数据 · 知识操作刷新后恢复；图谱布局保存在当前浏览器。';
  document.querySelector('.workspace small').textContent=snapshot()?'导入知识库':'演示图床项目';
}
function openTagRegionDemo(){const url=new URL(location.href);url.searchParams.set('demo','tag-regions');history.replaceState(null,'',url);dataset='demo';platform=new MemoryPlatform(tagRegionDemo());const workspace=graphWorkspace();workspace.tagRegions.enable('主机');workspace.tagRegions.enable('生产');filter='';offset=0;document.querySelector('#dataset').value='demo';updateDatasetLabel();render();}
async function loadSnapshot() {
  if(new URLSearchParams(location.search).get('demo')==='tag-regions'){openTagRegionDemo();return;}
  try {
    const response=await fetch('./data/imported.json',{cache:'no-store'});
    if(!response.ok) { if(response.status!==404)toast('读取快照失败，请检查本地导入文件。');return; }
    const loaded=await response.json();
    if(loaded.schemaVersion!==1||!Array.isArray(loaded.memories)||!Array.isArray(loaded.entities))throw new Error('snapshot schema');
    importedSeed=loaded;dataset='snapshot';platform=new MemoryPlatform(importedSeed);
    const option=document.createElement('option');option.value='snapshot';option.textContent='soul + Trilium 快照';
    document.querySelector('#dataset').append(option);document.querySelector('#dataset').value='snapshot';
    updateDatasetLabel();render();
  } catch {toast('快照格式或内容读取失败，当前仍为演示资料。');}
}
loadSnapshot();

document.addEventListener('change',e=>{if(e.target.matches('[data-gateway-access]')){run(()=>platform.pluginHost.invoke('mcp-gateway.allow',{id:e.target.dataset.gatewayAccess,actor,enabled:e.target.checked}));}});

document.addEventListener('click',e=>{const link=e.target.closest('[data-file-anchor]');if(link){document.getElementById('file-'+link.dataset.fileAnchor)?.scrollIntoView({behavior:'smooth'});}});

document.addEventListener('submit',e=>{if(e.target.id==='settings-form'){e.preventDefault();saveIntegrationSettings(true);}});

document.addEventListener('submit',e=>{if(e.target.id==='model-settings-form'){e.preventDefault();saveModelSettings(e.target);}});

document.addEventListener('change',e=>{if(e.target.matches('[data-graph-setting]')){const workspace=graphWorkspace(),key=e.target.dataset.graphSetting;workspace[key]=key==='limit'?Number(e.target.value):e.target.value;workspace.selected.clear();offset=0;render();}});

document.addEventListener('keydown',e=>{if(['Enter',' '].includes(e.key)&&e.target.matches('.overview-graph [data-action]')){e.preventDefault();e.target.dispatchEvent(new MouseEvent('click',{bubbles:true}));}});

document.addEventListener('change',e=>{if(e.target.matches('input[data-tag-region]')){const workspace=graphWorkspace();workspace.tagRegions.setVisible(e.target.dataset.tagRegion,e.target.checked);render();}});

document.addEventListener('change',e=>{if(e.target.matches('input[data-region-radius]')){const workspace=graphWorkspace();workspace.tagRegions.resize(e.target.dataset.regionRadius,Number(e.target.value),workspace.regionMembers,workspace.positions);workspace.layout='manual';render();}});

document.addEventListener('toggle',e=>{if(e.target.matches('details.region-display-settings')&&e.target.isConnected)graphWorkspace().regionSettingsOpen=e.target.open;},true);

document.addEventListener('change',e=>{if(e.target.id==='profile-preset'){platform.profileFiles.usePreset(e.target.value,actor);dialog.close();render();}});

document.addEventListener('submit',e=>{if(e.target.id!=='automation-form')return;e.preventDefault();const data=new FormData(e.target),values={};for(const k of ['compress','extract','confidence','adjust','promote'])values[k]=data.has(k);for(const k of ['compressAt','verifyBelow','adjustAt','promoteAt'])values[k]=Number(data.get(k));try{platform.automation.configure(values,Number(e.target.dataset.revision));render();document.querySelector('#automation-result').textContent='自动策略已保存，仅本页生效。';}catch(error){document.querySelector('#automation-result').textContent=error.message;}});
