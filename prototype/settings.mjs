import { PlatformError } from './model.mjs';
const fail=message=>{throw new PlatformError('CONFIG_INVALID',message);};
const credentialRef=value=>{if(value&&!/^secret:\/\/[a-z0-9][a-z0-9/_-]{0,120}$/i.test(value))fail('凭据引用请使用 secret://名称/用途，不要填写 Token 或私钥。');return value;};
function serviceUrl(value){
  if(!value)return '';
  let u;try{u=new URL(value);}catch{fail('请输入完整服务地址。');}
  if(u.username||u.password||u.search||u.hash)fail('服务地址不能包含凭据、查询参数或片段。');
  if(u.protocol!=='https:'&&!(u.protocol==='http:'&&['localhost','127.0.0.1','[::1]'].includes(u.hostname)))fail('远程服务请使用 HTTPS。');
  return value.replace(/\/+$/,'');
}
export class IntegrationSettings {
  constructor(){this.revision=1;this.trilium={baseUrl:'',tokenRef:'',entityRoot:'',direction:'both',conflict:'manual'};this.git={repository:'',branch:'main',directory:'skills',auth:'public',credentialRef:'',sync:'pull',publish:'review'};}
  save({trilium,git,expectedRevision}){
    if(expectedRevision!==this.revision)fail('设置已变化，请重新读取。');
    const t={baseUrl:serviceUrl(trilium.baseUrl.trim()),tokenRef:credentialRef(trilium.tokenRef.trim()),entityRoot:trilium.entityRoot,direction:trilium.direction,conflict:trilium.conflict};
    if(t.entityRoot&&!/^[A-Za-z0-9_-]{1,100}$/.test(t.entityRoot))fail('根笔记 ID 格式不正确。');
    if(!['both','push','pull'].includes(t.direction)||t.conflict!=='manual')fail('请选择有效同步方向；冲突必须人工处理。');
    const g={repository:git.repository.trim(),credentialRef:credentialRef(git.credentialRef.trim()),branch:git.branch,directory:git.directory,auth:git.auth,sync:git.sync,publish:git.publish};
    if(!['public','https','ssh'].includes(g.auth)||!['pull','both'].includes(g.sync)||g.publish!=='review')fail('Git 认证或同步方式无效。');
    if(g.repository){
      if(g.auth==='ssh'){
        if(!/^git@[A-Za-z0-9.-]+:[A-Za-z0-9_./-]+\.git$/.test(g.repository)||g.repository.includes('..'))fail('SSH 仓库请填写 git@主机:组织/仓库.git。');
      }else if(!g.repository.startsWith('https://'))fail('HTTPS 仓库地址必须使用 https://。');
      else serviceUrl(g.repository);
      if(g.auth!=='public'&&!g.credentialRef)fail('私有仓库需要指定凭据引用。');
    }
    if(g.auth==='public'&&g.credentialRef)fail('公开只读模式无需凭据引用。');
    if(g.sync==='both'&&g.auth==='public')fail('推送发布需要认证；公开模式只支持拉取。');
    if(!g.branch||/\s|[~^:?*\[\\]|\.\.|@\{|\/\/|^\/|\/$|\.$|\.lock$/.test(g.branch)||g.branch.startsWith('-'))fail('Git 分支名称不合法。');
    if(!/^[A-Za-z0-9_./-]+$/.test(g.directory)||g.directory.startsWith('/')||g.directory.split('/').some(p=>!p||p==='..'||p==='.'))fail('Skill 目录应为仓库内相对路径。');
    this.trilium=t;this.git=g;this.revision++;return this.inspect();
  }
  inspect(){return {trilium:this.trilium.baseUrl&&this.trilium.tokenRef?'引用已填写；凭据未解析，ETAPI 未检测':'尚未填写完整连接与凭据引用',git:this.git.repository?'配置已记录；仓库权限、分支与凭据未检测':'尚未指定仓库'};}
}

export function settingsView(platform,{esc,heading,button,badge}){
  const s=platform.integrationSettings,t=s.trilium,g=s.git,status=s.inspect();
  const options=(list,current)=>list.map(([value,label])=>`<option value="${value}" ${current===value?'selected':''}>${label}</option>`).join('');
  return heading('设置','管理插件连接、Skill 仓库及凭据引用。')+
  '<div class="guide">本页仅保存原型内存中的非秘密配置，刷新后恢复。尚未接入安全凭据存储，不要在任何字段填写真实 Token 或私钥。校验只检查格式，不代表服务已连接。</div>'+
  `<form id="settings-form" data-revision="${s.revision}"><section class="panel"><div class="panel-head"><h2>Trilium 同步插件</h2>${badge('未连接')}</div><div class="panel-body settings-fields"><p class="muted">${esc(status.trilium)}</p><label>Trilium 地址<input name="triliumUrl" aria-label="Trilium 地址" type="url" placeholder="https://笔记域名" value="${esc(t.baseUrl)}"></label><label>ETAPI Token 凭据引用<input name="triliumTokenRef" aria-label="ETAPI Token 凭据引用" placeholder="secret://trilium/etapi" value="${esc(t.tokenRef)}"></label><label>设置或替换 ETAPI Token<input type="password" disabled autocomplete="off" placeholder="待接入服务端凭据存储后启用"></label><p class="muted">正式实现仅显示“已配置”和更新时间，不回显 Token。Token 不进入笔记、Skill、Git 或浏览器存储。</p><label>同步根笔记 ID（可选）<input name="entityRoot" aria-label="同步根笔记 ID" value="${esc(t.entityRoot)}"></label><label>同步方向<select name="direction" aria-label="Trilium 同步方向">${options([['both','双向同步'],['push','仅图谱 → Trilium'],['pull','仅 Trilium → 图谱']],t.direction)}</select></label><p>冲突策略：人工处理，保留两边内容。</p><p class="muted">同步方向作用于本页插件操作；实际 ETAPI 请求与自动任务尚未接入。</p><a class="text-action" href="#plugins">前往插件管理与启停</a></div></section>
  <section class="panel section-gap"><div class="panel-head"><h2>Skill Git 仓库</h2>${badge('未连接')}</div><div class="panel-body settings-fields"><p class="muted">${esc(status.git)}</p><label>仓库地址<input name="repository" aria-label="Skill 仓库地址" placeholder="https://主机/组织/仓库.git 或 git@主机:组织/仓库.git" value="${esc(g.repository)}"></label><label>分支<input name="branch" aria-label="Skill 分支" value="${esc(g.branch)}"></label><label>仓库内 Skill 目录<input name="directory" aria-label="Skill 目录" value="${esc(g.directory)}"></label><label>认证方式<select name="gitAuth" aria-label="Git 认证方式">${options([['public','公开仓库，只读，无凭据'],['https','HTTPS · Token / 凭据助手'],['ssh','SSH · 密钥凭据']],g.auth)}</select></label><label>Git 凭据引用<input name="gitCredentialRef" aria-label="Git 凭据引用" placeholder="secret://git/skills" value="${esc(g.credentialRef)}"></label><label>设置或替换 Git Token / SSH 私钥<input type="password" disabled autocomplete="off" placeholder="待接入服务端凭据存储后启用"></label><p class="muted">SSH 连接须核验主机指纹。正式运行使用服务账户凭据，不复制个人全局 Git 配置。</p><label>同步方式<select name="gitSync" aria-label="Git 同步方式">${options([['pull','只拉取已发布 Skill'],['both','拉取 + 审核后推送发布']],g.sync)}</select></label><p>发布规则：草稿 → 审核差异 → 提交 → 发布版本与 commit 绑定 → 客户端固定版本。</p><p class="muted">Git 管 SKILL.md、提示词、模板、输出契约和测试；不存记忆正文、凭据、数据库或运行日志。冲突暂停处理，不强推；拉取不执行仓库中的脚本。当前不会 clone、pull、commit 或 push。</p><a class="text-action" href="#skills">前往技能编辑与版本管理</a></div></section><div class="actions section-gap">${button('settings-save','','保存本页设置',true,'type="button"')}${button('settings-check','','校验配置格式',false,'type="button"')}</div><p id="settings-result" role="status" class="muted"></p></form>`;
}
