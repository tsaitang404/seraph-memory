import {createKnowledgeUI} from './knowledge-ui.mjs';
import {createProcessingUI} from './processing-ui.mjs';
import {createSettingsUI} from './settings-ui.mjs';
import {createProfilesUI} from './profiles-ui.mjs';
import {createPluginsUI} from './plugins-ui.mjs';
import {createGatewayUI} from './gateway-ui.mjs';
import {createGitPublicationsUI} from './git-publications-ui.mjs';
let renderTicket=0;
let identity=null,page=location.hash.slice(1)||'overview',scope=null;
const $=s=>document.querySelector(s), view=$('#view');
function element(tag,text,cls){const e=document.createElement(tag);if(text!==undefined)e.textContent=text;if(cls)e.className=cls;return e;}
function message(text,error=false){$('#message').textContent=text;$('#message').className=error?'error':'';}
function loggedOut(){renderTicket++;knowledgeUI.clear();processingUI.clear();settingsUI.clear();profilesUI.clear();pluginsUI.clear();gitPublicationsUI.clear();gatewayUI.clear();document.querySelectorAll('[data-plugin-page]').forEach(n=>n.remove());identity=null;view.replaceChildren();$('#app').hidden=true;$('#login').hidden=false;$('#connection').textContent='未登录';}
async function request(path,data){const options={credentials:'same-origin',cache:'no-store',headers:{}};if(data!==undefined){options.method='POST';options.headers['Content-Type']='application/json';if(identity)options.headers['X-CSRF-Token']=identity.csrf;options.body=JSON.stringify(data);}const response=await fetch(path,options);const body=await response.json();if(!response.ok){if(response.status===401&&path!=='/auth/login')loggedOut();throw new Error(body.error||'请求未完成');}return body;}
async function call(name,args={}){return (await request('/api/call',{name,arguments:{scope_id:scope,...args}})).result;}
function card(title,subtitle){const box=element('article',undefined,'card');box.append(element('h2',title));if(subtitle)box.append(element('p',subtitle));view.append(box);return box;}
function button(text,fn){const b=element('button',text);b.addEventListener('click',async()=>{b.disabled=true;try{await fn();}catch(e){message('操作未完成：'+e.message,true);}finally{b.disabled=false;}});return b;}
const knowledgeUI=createKnowledgeUI({view,call,element,button,message,navigate});
const processingUI=createProcessingUI({view,call,element,button,message,navigate});
const settingsUI=createSettingsUI({view,call,element,button,message,request});
const profilesUI=createProfilesUI({view,call,element,button,message});
const pluginsUI=createPluginsUI({view,call,element,button,message,navigate,onManifestList:pluginNavigation});
const gatewayUI=createGatewayUI({view,call,element,button,message,navigate});
const gitPublicationsUI=createGitPublicationsUI({view,call,element,button,message,navigate});
function pluginNavigation(items){
 const host=$('nav');for(const [contribution,page,label] of [['settings.gateway','gateway','MCP 网关'],['skills.publish','git-publications','Git Skill 发布']]){
  const present=items.some(p=>p.manifest.contributions?.includes(contribution));const current=host.querySelector('[data-plugin-page="'+page+'"]');if(!present){current?.remove();continue;}if(current)continue;
  const b=button(label,()=>navigate(page));b.dataset.page=page;b.dataset.pluginPage=page;b.classList.toggle('active',location.hash==='#'+page);host.insertBefore(b,host.querySelector('[data-page="plugins"]'));
 }
}
function navigate(next){if(location.hash!=='#'+next)location.hash=next;else{page=next;render().catch(e=>message(e.message,true));}}
window.addEventListener('hashchange',()=>{page=location.hash.slice(1)||'overview';if(identity)render().catch(e=>message(e.message,true));});
async function session(){identity=await request('/api/session');scope=identity.scope_ids[0];$('#username').textContent=identity.username;$('#login').hidden=true;$('#app').hidden=false;$('#connection').textContent='已认证 · 线上数据';await render();const current=identity;try{const plugins=await call('plugin_list');if(identity===current)pluginNavigation(plugins.items);}catch{if(identity===current)message('插件入口暂未载入，请在插件管理中刷新。',true);}}
async function render(){const ticket=++renderTicket;knowledgeUI.deactivate();processingUI.deactivate();settingsUI.deactivate();profilesUI.deactivate();pluginsUI.deactivate();gitPublicationsUI.deactivate();gatewayUI.deactivate();view.replaceChildren();message('');document.querySelectorAll('[data-page]').forEach(b=>b.classList.toggle('active',b.dataset.page===page));const titles={overview:'工作台',caches:'L1 记忆缓存',entities:'实体列表',memories:'L2 记忆数据库',graph:'L3 知识图谱',documents:'技能与画像同步',plugins:'插件管理',gateway:'MCP 网关','git-publications':'Git Skill 发布',skills:'处理 Skill',settings:'设置',profiles:'用户画像'};$('#title').textContent=titles[page];
 if(page==='profiles')return profilesUI.render();
 if(page==='settings')return settingsUI.render();
 if(page==='caches')return processingUI.renderCaches();
 if(page==='skills')return processingUI.renderSkills();
 if(page==='memories')return knowledgeUI.renderL2();
 if(page==='graph')return knowledgeUI.renderGraph();
 if(page==='overview'){const data=await request('/api/overview');if(ticket!==renderTicket)return;const current=data.scopes.find(s=>s.id===scope);if(!current){message('当前账号没有可访问的空间。',true);return;}const stats=element('div',undefined,'stats');view.append(stats);for(const [key,label] of Object.entries({memory_caches:'L1 缓存',assertions:'知识断言',entities:'实体',plugin_documents:'配置同步',migration_review_holds:'待审核项'})){const c=element('div',undefined,'card');c.append(element('div',String(current.counts[key]),'number'),element('span',label));stats.append(c);}const jobs=card('后台任务','队列与持久化记录，未完成任务不会显示为成功。');for(const job of current.jobs)jobs.append(element('p',`${job.kind} · ${job.state} · ${job.count}`));return;}
 if(page==='entities'){let after='';const holder=element('div');view.append(holder);async function load(){const data=await request('/api/entities?scope='+encodeURIComponent(scope)+'&after='+encodeURIComponent(after));for(const entity of data.items){const c=element('article',undefined,'card');c.append(element('h2',entity.name),element('p',entity.type_key+' · 第 '+entity.current_revision+' 版'),element('pre',entity.description||'暂无说明'));holder.append(c);}after=data.next_after;more.hidden=!after;}const more=button('加载更多',load);view.append(more);await load();return;}
 if(page==='documents'){const data=await call('plugin_document_list',{limit:100});if(ticket!==renderTicket)return;for(const item of data.items){const c=card(item.relative_path,'Trilium 笔记：'+item.note_id);c.append(button('查看与编辑',async()=>{const d=await call('plugin_document_get',{document_id:item.id});const editor=element('textarea');editor.value=d.source.content;editor.setAttribute('aria-label',item.relative_path);const controls=element('div');controls.append(button('保存新版本',async()=>{await call('plugin_document_write',{document_id:item.id,content:editor.value,expected_revision:d.source.revision,reason:'用户通过已认证网页修改配置文档',operation_id:crypto.randomUUID()});message('已保存新版本，等待插件同步。');await render();}));c.append(editor,controls);}));}if(data.has_more)message('当前显示前 100 项配置文档。');return;}
 if(page==='git-publications')return gitPublicationsUI.render();
 if(page==='gateway')return gatewayUI.render();
 if(page==='plugins')return pluginsUI.render();}

$('#login-form').addEventListener('submit',async e=>{e.preventDefault();const form=e.currentTarget,b=form.querySelector('button');b.disabled=true;$('#login-error').textContent='';try{const fields=new FormData(form);await request('/auth/login',{username:fields.get('username'),password:fields.get('password')});form.reset();await session();}catch{$('#login-error').textContent='登录失败，请核对账号和密码；连续失败后请稍后再试。';}finally{b.disabled=false;}});
$('#logout').addEventListener('click',async()=>{try{await request('/auth/logout',{});loggedOut();}catch(e){message(e.message,true);}});
document.querySelectorAll('[data-page]').forEach(b=>b.addEventListener('click',()=>{navigate(b.dataset.page);}));
$('#password-button').addEventListener('click',()=>{$('#password-form').reset();$('#password-error').textContent='';$('#password-dialog').showModal();});$('#cancel-password').addEventListener('click',()=>$('#password-dialog').close());
$('#password-form').addEventListener('submit',async e=>{e.preventDefault();const fields=new FormData(e.currentTarget);if(fields.get('new_password')!==fields.get('confirmation')){$('#password-error').textContent='两次新密码不一致。';return;}try{await request('/auth/password',{old_password:fields.get('old_password'),new_password:fields.get('new_password')});e.currentTarget.reset();$('#password-dialog').close();loggedOut();}catch{$('#password-error').textContent='修改失败，请核对当前密码及密码长度。';}});
session().catch(()=>loggedOut());
