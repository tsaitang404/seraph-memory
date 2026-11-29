export function workflowViews(platform,actor,{esc,heading,button,badge,actionLink,filter,offset,pageSize,noteEntityId,embedded=false}) {
  const files=()=>heading('记忆文件','管理第一层工作记忆。先保留原文和证据，再总结、归档及压缩。')+
    '<div class="guide">原型虚拟文件，不修改任何 Agent 的实际 MEMORY.md。自动总结使用提取式算法；容量用字符计量，不冒充模型 token 数。</div>'+
    platform.fileList(actor).map(f=>{
      const length=[...f.content].length,ratio=Math.round(length/f.capacity*100),last=f.lastSummary;
      return `<section class="panel section-gap"><div class="panel-head"><h2>${esc(f.path)}</h2>${badge(`第 ${f.revision} 版`)}</div><div class="panel-body"><div class="file-meter"><span style="width:${Math.min(100,ratio)}%"></span></div><div class="metadata"><span>${length} / ${f.capacity} 字符 · ${ratio}%</span><span>80% 自动总结：${f.automatic?'开启':'关闭'} · 满容量始终先归档再压缩</span></div><pre class="file-content">${esc(f.content)}</pre><div class="actions">${button('file-edit',f.id,'编辑文件与容量',true)}${button('file-summary',f.id,'手动总结')}${button('file-auto',f.id,'立即自动总结')}${button('file-archive',f.id,'查看原文归档')}</div>${last?`<p class="muted">上次处理：${esc({manual:'手动总结',automatic:'自动总结',capacity:'容量满压缩'}[last.mode])} · ${last.method==='extractive'?'提取式草稿':'用户编写'} · 关联 ${last.memoryIds.length} 条第二层记录</p>`:''}</div></section>`;
    }).join('');
  const processing=()=>{
    const all=platform.list(actor),rows=all.filter(m=>!filter||m.text.toLowerCase().includes(filter.toLowerCase())).slice(offset,offset+pageSize);
    const ready=all.filter(m=>platform.vectors.get(m.id)?.revision===m.revision).length;
    return heading('向量与反馈','第二层管理事实、关系、来源、可信度、唯一身份和反馈修正。')+
      `<div class="guide">当前是 ${platform.embedding.dimensions} 维本地字符词项向量，仅验证索引、失效和检索管线；不是语义 embedding。未调用外部模型，不把相似度当可信度。</div><div class="metrics">${[['记录',all.length],['已索引',ready],['待向量化 / 失效',all.length-ready],['反馈',platform.feedback.length]].map(([k,n])=>`<div class="metric"><small>${k}</small><strong>${n}</strong></div>`).join('')}</div>
      <section class="panel"><div class="panel-head"><h2>本地向量检索验证</h2></div><div class="panel-body"><div class="toolbar"><input class="search" id="vector-query" aria-label="向量查询" placeholder="输入原文里的主题或词语"><button class="button primary" data-action="vector-search">检索已索引片段</button></div><div id="vector-results" class="muted">先为记录建立验证向量。检索不会增加事实可信度。</div></div></section>
      <div class="toolbar section-gap"><input class="search" id="memory-search" aria-label="搜索记忆" placeholder="筛选待处理记忆" value="${esc(filter)}">${button('previous-page','','上一页',false,offset===0?'disabled':'')}${button('next-page','','下一页',false,offset+pageSize>=all.length?'disabled':'')}</div><div class="panel table-wrap"><table class="data-table"><thead><tr><th>事实 / 关系</th><th>向量状态</th><th>可信状态</th><th>操作</th></tr></thead><tbody>${rows.map(m=>{
        const v=platform.vectors.get(m.id),indexed=v?.revision===m.revision;
        return `<tr><td><div class="memory-title">${esc(m.text.slice(0,150))}</div><div class="metadata">${esc(m.id)} · 第 ${m.revision} 版</div></td><td>${badge(indexed?'验证向量已就绪':'待索引',indexed?'green':'amber')}</td><td>${esc(m.status)}</td><td><div class="actions">${actionLink('index-memory',m.id,'验证向量化')}${actionLink('feedback',m.id,'反馈')}${!m.relation?actionLink('derive',m.id,'整理关系'):''}${actionLink('detail',m.id,'来源')}</div></td></tr>`;
      }).join('')}</tbody></table></div>`;
  };
  const notes=()=>{
    const visible=new Set(platform.list(actor).map(m=>m.id));
    const all=[...platform.knowledgeNotes.values()].filter(n=>(!noteEntityId||n.entityId===noteEntityId)&&Object.keys(n.blocks).some(id=>visible.has(id)));
    const matching=all.filter(n=>!filter||platform.state.entities.find(e=>e.id===n.entityId)?.name.toLowerCase().includes(filter.toLowerCase()));
    return heading('Trilium 同步插件','第三层是平台原生知识图谱。通过可选 Trilium 插件同步笔记，双方同时修改时暂停并复核。')+
      '<div class="guide">本页模拟插件双向同步，不回写线上。停用插件不影响原生图谱；沿用实体与笔记 ID，保留人工补充。</div>'+
      `<div class="actions section-gap">${button('plugin-toggle','',platform.triliumEnabled?'停用 Trilium 插件':'启用 Trilium 插件')}</div>`+
      (embedded?`<p class="muted">${matching.length} 份映射笔记 · 当前显示前 ${Math.min(pageSize,matching.length)} 份；点击图谱节点可定位单个实体。</p>`:`<div class="toolbar"><input class="search" id="memory-search" aria-label="搜索记忆" placeholder="筛选实体笔记" value="${esc(filter)}"><span class="muted">${matching.length} 份既有 / 原型笔记</span>${button('previous-page','','上一页',false,offset===0?'disabled':'')}${button('next-page','','下一页',false,offset+pageSize>=matching.length?'disabled':'')}</div>`)+
      matching.slice(offset,offset+pageSize).map(n=>{
        const state=platform.pluginStatus(n,actor);const e=platform.state.entities.find(e=>e.id===n.entityId),blocks=Object.entries(n.blocks).filter(([id])=>visible.has(id)),first=blocks[0]?.[0];
        return `<section class="panel section-gap"><div class="panel-head"><h2>${esc(e?.name||n.entityId)}</h2>${badge(state.conflict?'双向修改冲突':n.pending?'笔记有修改':state.localChanged?'图谱有修改':'双向已同步',n.pending?'amber':'green')}</div><div class="panel-body"><div class="metadata"><span>${esc(n.id)}</span><span>Trilium 副本第 ${n.revision} 版 · 同步基线第 ${n.indexRevision} 版</span></div>${blocks.slice(0,8).map(([id,b])=>`<div class="source-row"><span>${esc(b.text)}</span><span class="muted">${esc(id)}</span></div>`).join('')}<div class="actions section-gap">${button('knowledge-template',first,'查看模板与人工资料')}${button('note-edit',first,'手工修改 Trilium 副本')}${button('push-note',n.id,'图谱 → Trilium',false,platform.triliumEnabled&&state.localChanged?'':'disabled')}${button('pull-note',n.id,'Trilium → 图谱',true,platform.triliumEnabled&&n.pending?'':'disabled')}</div></div></section>`;
      }).join('');
  };
  return {files,processing,notes};
}
