import { PlatformError } from './model.mjs';
const fail=(code,message)=>{throw new PlatformError(code,message);};
export class ProfileFiles {
  constructor(){this.sequence=0;this.presets=new Map([['default',{id:'default',name:'默认画像',description:'初始空白模板',revision:1}]]);this.activePresets=new Map();this.files=[
    {id:'profile:soul',path:'SOUL.md',category:'identity',scope:'shared',content:'# 身份与行为\n\n## 角色\n（待填写）\n\n## 表达风格\n（待填写）\n\n## 行为边界\n（待填写）',revision:1,enabled:true,order:10,history:[]},
    {id:'profile:user',path:'USER.md',category:'user',scope:'shared',content:'# 用户偏好\n\n## 沟通偏好\n（待确认）\n\n## 长期要求\n（待确认）\n\n## 需要保留的背景\n（待确认）',revision:1,enabled:true,order:20,history:[]},
  ];for(const file of this.files)file.presetId='default';this.templates=structuredClone(this.files);}
  activePreset(actor){return this.activePresets.get(actor)||'default';}
  presetList(){return structuredClone([...this.presets.values()]);}
  usePreset(id,actor){if(!this.presets.has(id))fail('PRESET_NOT_FOUND','画像方案不存在。');this.activePresets.set(actor,id);}
  createPreset({name,description='',copyFrom=null},actor){
    const normalized=name?.normalize('NFKC').trim();
    if(!normalized||normalized.length>80||description.length>1000)fail('PRESET_NAME','请填写 1–80 字的方案名，说明不超过 1000 字。');
    if([...this.presets.values()].some(p=>p.name.normalize('NFKC').toLowerCase()===normalized.toLowerCase()))fail('PRESET_EXISTS','已有同名画像方案，请切换或编辑已有方案。');
    if(copyFrom&&!this.presets.has(copyFrom))fail('PRESET_NOT_FOUND','复制来源不存在。');
    const originals=copyFrom?this.list(actor,copyFrom):structuredClone(this.templates);
    const id=`preset:${++this.sequence}`;
    const files=originals.map(file=>({...structuredClone(file),id:`${id}:${++this.sequence}`,presetId:id,revision:1,history:[],copiedFrom:copyFrom?{presetId:copyFrom,fileId:file.id,revision:file.revision}:null}));
    this.presets.set(id,{id,name:normalized,description:description.trim(),revision:1});this.files.push(...files);this.usePreset(id,actor);return id;
  }
  editPreset(id,{name,description,expectedRevision}){
    const preset=this.presets.get(id),normalized=name?.normalize('NFKC').trim();
    if(!preset||preset.revision!==expectedRevision)fail('REVISION_CONFLICT','方案已更新，请重新打开。');
    if(!normalized||normalized.length>80||description.length>1000)fail('PRESET_NAME','方案名或说明长度无效。');
    if([...this.presets.values()].some(p=>p.id!==id&&p.name.toLowerCase()===normalized.toLowerCase()))fail('PRESET_EXISTS','已有同名画像方案。');
    Object.assign(preset,{name:normalized,description:description.trim(),revision:preset.revision+1});
  }
  visible(file,actor){return file.scope==='shared'||file.scope===`agent:${actor}`;}
  list(actor,presetId=this.activePreset(actor)){return structuredClone(this.files.filter(f=>f.presetId===presetId&&this.visible(f,actor)).sort((a,b)=>a.order-b.order||a.path.localeCompare(b.path)));}
  get(id,actor){const file=this.files.find(f=>f.id===id&&f.presetId===this.activePreset(actor)&&this.visible(f,actor));if(!file)fail('NOT_FOUND','当前 Agent 范围没有这个画像文件。');return structuredClone(file);}
  validate(data,actor){
    if(!/^[A-Za-z0-9_-][A-Za-z0-9_.-]*\.md$/i.test(data.path)||data.path.includes('..'))fail('PROFILE_PATH','请使用 SOUL.md、USER.md 等 Markdown 文件名，不含目录。');
    if(!['identity','user','other'].includes(data.category))fail('PROFILE_CATEGORY','请选择文件用途。');
    if(!['shared',`agent:${actor}`].includes(data.scope))fail('SCOPE_MISMATCH','不能维护其他 Agent 的私有文件。');
    if(typeof data.content!=='string'||data.content.length>100000)fail('PROFILE_CONTENT','文件内容限 100000 字符。');
    if(!Number.isInteger(data.order)||data.order<0||data.order>999)fail('PROFILE_ORDER','加载顺序应为 0–999 的整数。');
  }
  add(data,actor){
    this.validate(data,actor);
    if(this.files.some(f=>f.presetId===this.activePreset(actor)&&f.scope===data.scope&&f.path.toLowerCase()===data.path.toLowerCase()))fail('PROFILE_EXISTS','相同范围内已存在这个文件，请编辑既有文件。');
    const file={id:`profile:custom-${++this.sequence}`,presetId:this.activePreset(actor),path:data.path,category:data.category,scope:data.scope,content:data.content,order:data.order,enabled:Boolean(data.enabled),revision:1,history:[]};this.files.push(file);return structuredClone(file);
  }
  update(id,data,actor){
    const before=this.get(id,actor);
    if(before.revision!==data.expectedRevision)fail('REVISION_CONFLICT','文件已更新，请重新打开。');
    if(!data.reason?.trim())fail('REASON_REQUIRED','请填写修改说明。');
    const next={...before,content:data.content,enabled:Boolean(data.enabled),order:data.order};this.validate(next,actor);
    const live=this.files.find(f=>f.id===id);live.history.push({revision:before.revision,content:before.content,enabled:before.enabled,order:before.order,reason:data.reason.trim(),actor});
    Object.assign(live,{content:next.content,enabled:next.enabled,order:next.order,revision:before.revision+1});return structuredClone(live);
  }
  context(actor){
    const chosen=new Map();
    for(const f of this.list(actor)){const key=f.path.toLowerCase();if(!chosen.has(key)||f.scope===`agent:${actor}`)chosen.set(key,f);}
    // A disabled private override intentionally suppresses its shared counterpart.
    return [...chosen.values()].filter(f=>f.enabled).sort((a,b)=>a.order-b.order||a.path.localeCompare(b.path));
  }
}
export function profilesView(platform,actor,{esc,heading,button,badge}){
  const store=platform.profileFiles,files=store.list(actor),context=store.context(actor),preset=store.presets.get(store.activePreset(actor));
  return heading('用户画像','按使用场景维护多套画像，每套文件与历史独立。',`<div class="actions">${button('profile-preset-new','','新建方案',true)}${button('profile-preset-copy',preset.id,'复制当前方案')}</div>`)+
    '<div class="guide">以下 SOUL.md、USER.md 是本页内置空白模板，未读取真实 Agent 文件。所有编辑仅在当前页模拟，刷新后恢复；不会自动压缩、提取、回写知识库或分发到 Agent。文件中的指令也不改变平台权限。</div>'+
    `<section class="panel section-gap"><div class="panel-body"><div class="toolbar"><label>当前画像方案 <select id="profile-preset" aria-label="当前画像方案">${store.presetList().map(p=>`<option value="${p.id}" ${p.id===preset.id?'selected':''}>${esc(p.name)}</option>`).join('')}</select></label>${button('profile-preset-edit',preset.id,'编辑方案名称')}${button('profile-new','','添加画像文件')}</div><p>${esc(preset.description||'未填写方案说明')}</p><p class="muted">当前 Agent 独立选择此方案，切换不覆盖其他方案或其他 Agent 的选择。方案仍只保存在当前页面，尚未实际分发。</p></div></section><section class="panel section-gap"><div class="panel-head"><h2>当前 Agent 的加载预览</h2>${badge('尚未实际加载')}</div><div class="panel-body"><p>${context.length?context.map(f=>`${f.order}. ${esc(f.path)} · 第 ${f.revision} 版`).join(' → '):'没有启用的画像文件'}</p><p class="muted">顺序数值越小越先加载；不表示指令权限高低。同名私有文件覆盖共享文件，停用私有版本也会屏蔽共享版本。知识缓存仍在 L1 独立管理。</p>${button('profile-preview','','查看完整加载内容')}</div></section>`+
    files.map(f=>`<section class="panel section-gap"><div class="panel-head"><h2>${esc(f.path)}</h2><div class="actions">${badge(f.scope==='shared'?'多 Agent 共享':'当前 Agent 私有')}${badge(f.enabled?'启用':'停用',f.enabled?'green':'')}${badge(`第 ${f.revision} 版`)}</div></div><div class="panel-body"><p class="muted">${esc({identity:'身份与行为规则',user:'用户偏好与背景',other:'其他画像文件'}[f.category])} · 加载顺序 ${f.order} · 人工维护</p><pre class="file-content file-full">${esc(f.content)}</pre><div class="actions">${button('profile-edit',f.id,'编辑内容与加载设置',true)}${button('profile-history',f.id,'查看版本历史')}</div></div></section>`).join('');
}
