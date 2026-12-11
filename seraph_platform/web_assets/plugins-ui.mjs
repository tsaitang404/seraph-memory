/* Packaged plugins only. Reading never approves upgrades or changes permissions. */
const CAPABILITIES={'tools.route':'路由明确授权的 MCP 工具','tools.write':'路由逐次审批的 MCP 写工具','upstreams.read':'读取 MCP 上游','upstreams.configure':'配置 MCP 上游','tools.verify':'验证指定只读 MCP 工具','files.read':'读取已绑定文件','files.write':'写入已绑定文件','notes.read':'读取已绑定笔记','notes.write':'写入已绑定笔记','graph.sync':'知识图谱同步','repository.read':'读取 Git 仓库','repository.write':'写入 Git 仓库'};
const FIELDS={hermes:[['profile_id','Hermes Profile 标识'],['home','Hermes 已有目录']],trilium:[['instance_id','Trilium 实例标识'],['endpoint','Trilium 既有地址'],['credential_ref','Trilium 已有凭据引用']],git:[['repository_label','Git 仓库逻辑名称'],['endpoint','Git 仓库 HTTPS 地址'],['branch','Git 完整分支引用'],['username','Git 认证用户名'],['credential_ref','Git 已有凭据引用'],['auth','Git 认证方式']]};
export function createPluginsUI({view,call,element:e,button,message,navigate,onManifestList}){
 let generation=0;const dialogs=new Set();const alive=g=>g===generation;
 function deactivate(){generation++;for(const d of dialogs){d.close();d.remove();}dialogs.clear();}
 function modal(title){const d=e('dialog',undefined,'knowledge-dialog'),body=e('div');dialogs.add(d);d.append(e('h2',title),body,button('关闭',()=>{d.close();d.remove();dialogs.delete(d);}));view.append(d);d.showModal();return {d,body};}
 function action(label,g,fn){return button(label,async()=>{if(alive(g))await fn();});}
 function field(parent,label,value){const l=e('label',label),n=e('input');n.type='text';n.value=value??'';n.setAttribute('aria-label',label);l.append(n);parent.append(l);return n;}
 function toggle(parent,label,value){const l=e('label',label),n=e('input');n.type='checkbox';n.checked=!!value;n.setAttribute('aria-label',label);l.prepend(n);parent.append(l);return n;}
 const capLabel=value=>CAPABILITIES[value]||'其他声明能力：'+value;
 async function render(){const g=++generation;const result=await call('plugin_list');if(!alive(g))return;onManifestList?.(result.items);const intro=e('section',undefined,'card');intro.append(e('h2','插件管理'),e('p','仅管理随平台安装的原生插件。查看不启用、不升级授权、不创建云端资源；软件声明变化后，必须审核才可继续执行。'));view.append(intro);
  for(const item of result.items){const card=e('article',undefined,'card'),name=item.manifest.name,id=item.manifest.id;card.append(e('h2',name),e('p',`软件版本 ${item.manifest.version} · 配置第 ${item.revision} 版 · ${item.compatible===false?'宿主接口不兼容，禁止执行':item.review_required?'待审核，当前禁止执行':item.enabled?'已启用':'未启用'}`));
   if(item.review_required)card.append(e('p','旧配置和授权仍保留。新增能力不会默认勾选；其他插件继续按原授权运行。'));
   card.append(e('p','此前授权：'+(item.grants.length?item.grants.map(capLabel).join('、'):'无')));
   if(item.obsolete_grants?.length)card.append(e('p','新版不再声明：'+item.obsolete_grants.map(capLabel).join('、')));
   if(item.manifest.contributions?.includes('settings.gateway')&&navigate)card.append(action('管理 MCP 网关',g,()=>navigate('gateway')));
   if(item.manifest.contributions?.includes('skills.publish')&&navigate)card.append(action('Git 发布与核实',g,()=>navigate('git-publications')));
   if(item.manifest.contributions?.includes('settings.trilium')&&navigate)card.append(action('知识同步与身份复核',g,()=>navigate('trilium-sync')));
   card.append(action('配置与授权历史',g,()=>history(item,g)));
   if(item.compatible===false){card.append(e('p','需使用兼容的插件与平台版本；权限审核不能绕过接口兼容性检查。'));view.append(card);continue;}
   card.append(action(item.review_required?'审核插件升级':'配置与授权',g,()=>editor(item,g)));view.append(card);
  }
 }
 async function history(item,g){const {body}=modal(item.manifest.name+' · 配置历史');body.append(e('p','历史只读。恢复配置也必须依据当前软件声明重新审核，不能用旧授权绕过升级检查。'));let before;const rows=e('div');body.append(rows);const more=action('加载更早插件配置',g,load);body.append(more);async function load(){const r=await call('plugin_configuration_history',{plugin_id:item.manifest.id,limit:25,...(before?{before_revision:before}:{})});if(!alive(g))return;for(const v of r.items){const section=e('section',undefined,'section-gap');section.append(e('h3',`配置第 ${v.revision} 版 · ${v.enabled?'启用':'停用'}`),e('p','授权：'+(v.grants.length?v.grants.map(capLabel).join('、'):'无')),e('p','原因：'+v.reason),e('p',new Date(v.created_at*1000).toLocaleString()),e('p',v.matches_current_manifest?'匹配当前软件声明':'不匹配当前软件声明，不能直接执行'));for(const [key,label] of FIELDS[item.manifest.id]||[])section.append(e('p',`${label}：${v.config[key]??'未配置'}`));rows.append(section);}before=r.next_before;more.hidden=!before;}await load();}
 async function editor(item,g){const {body}=modal(item.manifest.name+' · 配置与授权');body.append(e('p','复用现有目录、笔记服务、仓库和凭据引用。保存不安装插件代码、不直接连接服务，也不创建令牌或资源。'));
  const enabled=toggle(body,'审核后启用插件',item.configured_enabled??item.enabled),selected={};for(const capability of item.manifest.capabilities)selected[capability]=toggle(body,capLabel(capability),item.grants.includes(capability));
  const fields={};for(const [key,label] of FIELDS[item.manifest.id]||[]){if(key==='auth'){const l=e('label',label),n=e('select');n.setAttribute('aria-label',label);for(const [value,text] of [['none','公开仓库，无需凭据'],['basic-token','已有令牌引用']]){const o=e('option',text);o.value=value;n.append(o);}n.value=item.config[key]||'none';l.append(n);body.append(l);fields[key]=n;}else fields[key]=field(body,label,item.config[key]);}
  const reason=field(body,'插件变更原因','');body.append(action('检查插件变更',g,async()=>{if(!reason.value.trim())throw Error('请填写插件变更原因。');const config=Object.fromEntries(Object.entries(fields).map(([key,n])=>[key,n.value.trim()]));if(item.manifest.id==='git'&&config.auth==='none'){config.username='';config.credential_ref='';}const grants=Object.entries(selected).filter(([,n])=>n.checked).map(([key])=>key);const plan=await call('plugin_review_preview',{plugin_id:item.manifest.id,enabled:enabled.checked,grants,config});if(!alive(g))return;
   const target=modal(plan.review_required?'确认插件升级及授权':'确认插件配置');target.body.append(e('p',`${plan.manifest.name} · 软件 ${plan.manifest.version} · 基于配置第 ${plan.expected_revision} 版`),e('p',`启用：${plan.previous_enabled?'是':'否'} → ${plan.enabled?'是':'否'}`),e('p','确认后授权：'+(plan.grants.length?plan.grants.map(capLabel).join('、'):'无')),
    e('p','新增授权：'+(plan.newly_requested_grants.length?plan.newly_requested_grants.map(capLabel).join('、'):'无')),e('p','撤下授权：'+(plan.removed_grants.length?plan.removed_grants.map(capLabel).join('、'):'无')));
   for(const [key,label] of FIELDS[item.manifest.id]||[])target.body.append(e('p',`${label}：${plan.previous_config[key]??'未配置'} → ${plan.config[key]??'未配置'}`));target.body.append(e('p','原因：'+reason.value.trim()),e('p','保存时再次核对软件声明和配置版本；不会自动批准之后新增的能力。'));
   const args={plugin_id:plan.plugin_id,enabled:plan.enabled,grants:plan.grants,config:plan.config,expected_revision:plan.expected_revision,plan_digest:plan.plan_digest,reason:reason.value.trim(),operation_id:crypto.randomUUID()};let saved=false;
   target.body.append(action('确认并保存插件审核',g,async()=>{if(saved)return;await call('plugin_review_apply',args);if(!alive(g)||saved)return;saved=true;deactivate();view.replaceChildren();await render();message('插件审核已保存；后台仍会核对每项任务的配置和权限。');}));
  }));
 }
 return {render,deactivate,clear:deactivate};
}
