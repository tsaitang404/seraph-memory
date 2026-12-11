import {projectedLayoutPosition} from './layout-storage.mjs';
import { constrainLayout, placeInTagRegions } from './tag-regions.mjs';

export function graphLayout(entities,edges){
  const n=entities.length,degree=new Map(entities.map(e=>[e.id,edges.filter(m=>m.subject===e.id||m.target===e.id).length]));
  const sorted=[...entities].sort((a,b)=>degree.get(b.id)-degree.get(a.id)||a.id.localeCompare(b.id));
  const nodes=sorted.map((e,i)=>({...e,x:i?600+390*Math.cos((i-1)*Math.PI*2/Math.max(1,n-1)):600,y:i?360+260*Math.sin((i-1)*Math.PI*2/Math.max(1,n-1)):360}));
  const byId=new Map(nodes.map(n=>[n.id,n]));
  for(let step=0;step<150;step++){
    const force=new Map(nodes.map(n=>[n.id,{x:(600-n.x)*.007,y:(360-n.y)*.007}]));
    for(let i=0;i<nodes.length;i++)for(let j=i+1;j<nodes.length;j++){
      const a=nodes[i],b=nodes[j],dx=a.x-b.x||.1,dy=a.y-b.y||.1,d=Math.max(40,Math.hypot(dx,dy)),f=19000/d**2;
      force.get(a.id).x+=dx/d*f;force.get(a.id).y+=dy/d*f;force.get(b.id).x-=dx/d*f;force.get(b.id).y-=dy/d*f;
    }
    for(const e of edges){const a=byId.get(e.subject),b=byId.get(e.target);if(!a||!b||a===b)continue;const dx=b.x-a.x,dy=b.y-a.y,d=Math.hypot(dx,dy)||1,f=(d-260)*.018;force.get(a.id).x+=dx/d*f;force.get(a.id).y+=dy/d*f;force.get(b.id).x-=dx/d*f;force.get(b.id).y-=dy/d*f;}
    for(const node of nodes){const f=force.get(node.id);node.x=Math.max(105,Math.min(1095,node.x+Math.max(-12,Math.min(12,f.x))));node.y=Math.max(55,Math.min(665,node.y+Math.max(-12,Math.min(12,f.y))));}
  }
  return nodes;
}

export function graphView(platform,actor,{esc,heading,button,badge,filter,offset,pageSize,includeUnreviewed,workspace,edgeAdmission=()=>null}){
  const all=platform.graph(actor,{includeUnreviewed});
  const referenced=new Set(all.flatMap(e=>[e.subject,e.target]));
  const entities=platform.graphEntities?platform.graphEntities(actor):platform.state.entities.filter(e=>referenced.has(e.id));
  const scope=workspace.query(entities,all,filter),matching=scope.matching,page=workspace.page(scope,offset);
  const edges=page.edges,ids=page.nodeIds;
  const regions=workspace.tagRegions.list();workspace.regionMembers=scope.available.filter(n=>ids.has(n.id)||regions.some(r=>(n.tags||[]).includes(r.tag)));
  const nodes=constrainLayout(graphLayout(entities.filter(e=>ids.has(e.id)),edges).map(n=>workspace.layout==='manual'&&projectedLayoutPosition(workspace,n)?{...n,...projectedLayoutPosition(workspace,n)}:n),regions,{avoidCollisions:workspace.layout==='auto'}),byId=new Map(nodes.map(n=>[n.id,n]));
  for(const node of nodes)if(!node.regionConflict&&!(workspace.layout==='manual'&&!workspace.positions.has(node.id)&&projectedLayoutPosition(workspace,node)))workspace.positions.set(node.id,{x:node.x,y:node.y});
  workspace.selected=new Set([...workspace.selected].filter(id=>scope.nodeIds.has(id)));
  const types=[...new Set(scope.available.map(e=>e.type))].sort(),tags=[...new Set(scope.available.flatMap(e=>e.tags||[]))].sort();
  const options=(items,value)=>items.map(([id,label])=>`<option value="${esc(id)}" ${id===value?'selected':''}>${esc(label)}</option>`).join('');
  const selected=workspace.selected.size,storage=workspace.storageTarget==='platform'?'平台':'当前浏览器';
  const plugin=platform.pluginHost?.contributions('graph.toolbar')||[];
  const svgEdges=edges.map((e,i)=>{
    const a=byId.get(e.subject),b=byId.get(e.target);if(!a||!b)return '';
    const parallel=edges.filter(x=>x.subject===e.subject&&x.target===e.target),rank=parallel.findIndex(x=>x.id===e.id),curve=(rank-(parallel.length-1)/2)*46+(a.id===b.id?80:0);
    const admission=edgeAdmission(e),warning=['blocked','unknown'].includes(admission?.kind)?admission:null;
    const projected=e.endpoint_projection==='canonical-id/1',bound=e.endpoint_projection==='revision-bound/1',suffix=(bound?' · 历史解释':projected?(e.canonical_self_relation?' · 自指待核实':' · 原 ID 投影'):'')+(warning?' · '+warning.title:'');
    return `<g class="kg-edge ${e.status==='confirmed'&&!warning?'':'kg-candidate'} ${warning?'kg-admission-'+warning.kind:''}" data-action="correct" data-id="${esc(e.id)}" data-from="${esc(e.subject)}" data-to="${esc(e.target)}" data-curve="${curve}" tabindex="0" role="button" aria-label="编辑关系：${esc(a.name)} ${esc(e.predicate)} ${esc(b.name)}"><title>${esc(e.text)} · ${warning?esc(warning.title):e.status==='confirmed'?(projected||bound?'原版本已接受':'已证实'):'待核实'}${projected?' · 原端点 '+esc(e.original_subject)+' → '+esc(e.original_target):''}${esc(suffix)}</title><path class="kg-edge-hit"/><path class="kg-edge-line" marker-end="url(#kg-arrow)"/><text class="kg-edge-label"><textPath href="#kg-path-${i}" startOffset="50%" text-anchor="middle">${esc(e.predicate+(bound?' · 历史解释':projected?(e.canonical_self_relation?' · 自指待核实':' · 原 ID 投影'):''))}</textPath></text><text class="kg-edge-floating-label" visibility="hidden" text-anchor="middle">${esc(e.predicate+(bound?' · 历史解释':projected?(e.canonical_self_relation?' · 自指待核实':' · 原 ID 投影'):''))}</text><path id="kg-path-${i}" class="kg-label-path"/>${warning?`<text class="kg-edge-admission-label" x="${(a.x+b.x)/2}" y="${a===b?a.y-160:Math.min(a.y,b.y)-46}" text-anchor="middle">${esc(warning.title)}</text>`:''}</g>`;
  }).join('');
  const regionMarkup=regions.filter(r=>r.visible!==false).map(r=>`<g class="kg-tag-region" data-tag="${esc(r.tag)}" role="button" tabindex="0" aria-label="拖动标签区域：${esc(r.tag)}"><circle cx="${r.x}" cy="${r.y}" r="${r.radius}" fill="${r.color}"/><text x="${r.x}" y="${r.y-r.radius+28}" text-anchor="middle">${esc(r.tag)} · ${scope.available.filter(e=>(e.tags||[]).includes(r.tag)).length} 个成员</text></g>`).join('');
  const regionHandles=regions.filter(r=>r.visible!==false).map(r=>`<circle class="kg-region-resize" data-tag="${esc(r.tag)}" cx="${r.x+r.radius/Math.sqrt(2)}" cy="${r.y+r.radius/Math.sqrt(2)}" r="10" role="button" tabindex="0" aria-label="调整标签区域大小：${esc(r.tag)}"><title>拖动调整 ${esc(r.tag)} 的大小</title></circle>`).join('');
  return heading('知识图谱','第三层核心知识：实体、关系、来源和版本。点击节点或连线直接编辑。',`<div class="actions">${plugin.map(c=>button('plugin-command',c.command,c.label)).join('')}<a class="button" href="#plugins">插件管理</a></div>`)+
    `<section class="panel section-gap"><div class="panel-body"><div class="graph-scope-controls"><label>显示对象<select data-graph-setting="objects" aria-label="显示图谱对象">${options([['all','关系与未连线对象'],['connected','仅关系中的对象'],['unlinked','仅未连线对象']],workspace.objects)}</select></label><label>对象类型<select data-graph-setting="type" aria-label="筛选对象类型">${options([['all','所有类型'],...types.map(t=>[t,t])],workspace.type)}</select></label><label>对象标签<select data-graph-setting="tag" aria-label="筛选对象标签">${options([['all','所有标签'],...tags.map(t=>[t,t])],workspace.tag)}</select></label><label>关系类型<select data-graph-setting="relation" aria-label="筛选关系类型" ${workspace.objects==='unlinked'?'disabled':''}>${options([['all','所有关系'],...[...new Set(all.map(m=>m.predicate))].sort().map(p=>[p,p])],workspace.relation)}</select></label><label>边界关系<select data-graph-setting="boundary" aria-label="范围关系边界" ${workspace.objects==='unlinked'?'disabled':''}>${options([['incident','包含连接的范围外邻居'],['internal','仅范围内部关系']],workspace.boundary)}</select></label><label>每页项目<select data-graph-setting="limit" aria-label="每页图谱项目数">${options([[25,'25'],[50,'50'],[100,'100']],workspace.limit)}</select></label></div><div class="tag-region-controls section-gap"><details class="region-display-settings" ${workspace.regionSettingsOpen?'open':''}><summary>分组显示与大小 · ${regions.filter(r=>r.visible!==false).length} 个区域已显示</summary><div class="region-settings">${tags.length?tags.map(tag=>{const region=workspace.tagRegions.regions.get(tag);return `<div class="region-settings-row"><label><input type="checkbox" data-tag-region="${esc(tag)}" ${region&&region.visible!==false?'checked':''}> ${esc(tag)}</label><label>半径<input type="number" data-region-radius="${esc(tag)}" aria-label="${esc(tag)}区域半径" min="150" max="900" value="${region?.radius||310}" ${region?'':'disabled'}></label></div>`;}).join(''):'<p class="muted">当前对象没有标签，可通过节点编辑维护。</p>'}</div><p class="muted">隐藏只收起区域外观，不删除标签或改变归属。显示后可拖动区域背景移动，拖动右下方圆形手柄调整大小；缩放须满足成员与重叠约束。</p></details><p id="tag-region-status" class="muted" role="status">${esc(nodes.some(n=>n.regionConflict)?'布局约束无法满足：部分区域交集不足，请调整区域或标签。':workspace.tagRegions.message||'标签归属与布局位置分开管理。')}</p><p id="layout-save-status" class="muted" role="status">${esc(workspace.layoutStorageMessage||'布局保存准备中。')}</p></div></div></section>
    <div class="toolbar section-gap"><input id="memory-search" class="search" aria-label="搜索记忆" placeholder="在所选范围内搜索实体、标签或关系" value="${esc(filter)}">${badge(`${matching.length} 条关系 · ${scope.unlinked.length} 个未连线对象 · ${scope.nodeIds.size} 个结果对象 · 当前 ${edges.length} 条关系 / ${page.unlinked.length} 个未连线对象`)}${button('previous-page','','上一页',false,offset===0?'disabled':'')}${button('next-page','','下一页',false,offset+workspace.limit>=scope.total?'disabled':'')}</div>
    <div class="toolbar">${button('graph-auto-layout','','自动排布',workspace.layout==='auto')}${button('graph-manual-layout','','手动排布',workspace.layout==='manual')}${button('graph-select-page','','全选当前画面')}${button('graph-select-range','','全选筛选结果')}${button('graph-clear-selection','','取消选择')}<span id="graph-selection-count" class="muted">已选 ${selected} 个对象；选择不修改知识</span></div>
    <div class="panel"><div class="panel-head"><h2>实体与关系</h2><div class="actions">${button('graph-zoom-in','','放大')}${button('graph-zoom-out','','缩小')}${button('graph-fit','','重置视图')}</div></div><div class="kg-stage"><svg id="knowledge-graph" viewBox="0 0 1200 720" aria-label="知识图谱节点连线图"><defs><marker id="kg-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M 0 0 L 10 5 L 0 10 z" fill="#90a69b"/></marker></defs><g id="kg-viewport">${regionMarkup}${svgEdges}${nodes.map(n=>`<g class="kg-node ${workspace.selected.has(n.id)?'kg-selected':''}" data-action="edit-entity" data-id="${esc(n.id)}" data-x="${n.x}" data-y="${n.y}" transform="translate(${n.x},${n.y})" tabindex="0" role="button" aria-label="编辑实体：${esc(n.name)}"><title>${esc(n.name)} · ${esc(n.type)}${n.has_revision_bound_references?' · 保留历史身份':''}${n.alias_entity_ids?.length?' · 关联 '+n.alias_entity_ids.length+' 个原 ID':''}</title><rect x="-94" y="-27" width="188" height="54" rx="12"/><text text-anchor="middle" y="-2">${esc(n.name.length>22?n.name.slice(0,21)+'…':n.name)}</text><text class="kg-node-type" text-anchor="middle" y="15">${esc(n.type)}${n.current_canonical_id?' · 历史身份':''}</text></g>`).join('')}${regionHandles}</g></svg>${!nodes.length?'<div class="empty">没有符合筛选条件的对象或关系。</div>':''}</div><div class="relation-note">按住 Shift 点击节点可切换选择；拖动节点和区域转为手动排布；标签成员不能拖出所属区域。位置自动保存到${storage}，刷新后恢复。拖动画布平移；滚轮或按钮缩放。连线箭头表示方向，线上文字表示关系类型。关系和未连线对象分批展示；“未连线”仅指当前载入的关系投影，仅未连线模式不使用关系类型条件，其他模式指定关系类型时不额外加入未连线对象。导入候选仍需核实。</div></div><div id="graph-plugin-panel"></div>`;
}

export function mountGraph(workspace){
  const svg=document.querySelector('#knowledge-graph');if(!svg)return null;
  const viewport=svg.querySelector('#kg-viewport');let zoom=workspace.viewport?.zoom||1,pan={x:workspace.viewport?.x||0,y:workspace.viewport?.y||0},drag=null,suppressClick=false;
  const point=e=>{const p=svg.createSVGPoint();p.x=e.clientX;p.y=e.clientY;return p.matrixTransform(svg.getScreenCTM().inverse());};
  const draw=()=>{workspace.viewport={zoom,x:pan.x,y:pan.y};viewport.setAttribute('transform',`translate(${pan.x},${pan.y}) scale(${zoom})`);for(const edge of svg.querySelectorAll('.kg-edge')){
    const nodes=[...svg.querySelectorAll('.kg-node')],a=nodes.find(n=>n.dataset.id===edge.dataset.from),b=nodes.find(n=>n.dataset.id===edge.dataset.to);if(!a||!b)continue;
    const ax=Number(a.dataset.x),ay=Number(a.dataset.y),bx=Number(b.dataset.x),by=Number(b.dataset.y),dx=bx-ax,dy=by-ay,d=Math.hypot(dx,dy)||1,curve=Number(edge.dataset.curve);
    const trim=Math.min(.45,30/Math.max(1,Math.abs(dy)),96/Math.max(1,Math.abs(dx)));
    const path=a===b?`M ${ax+75} ${ay-20} C ${ax+190} ${ay-150},${ax-190} ${ay-150},${ax-75} ${ay-20}`:`M ${ax+dx*trim} ${ay+dy*trim} Q ${(ax+bx)/2-dy/d*curve} ${(ay+by)/2+dx/d*curve} ${bx-dx*trim} ${by-dy*trim}`;
    for(const p of edge.querySelectorAll('path'))p.setAttribute('d',path);
    const floating=edge.querySelector('.kg-edge-floating-label'),inline=edge.querySelector('.kg-edge-label');
    const available=edge.querySelector('.kg-label-path').getTotalLength?.()??d*(1-2*trim);
    const width=floating?.getComputedTextLength?.()??(floating?.textContent.length||0)*7;
    const short=a!==b&&width+16>available;
    const labelY=Math.min(ay,by)-44-Math.abs(curve)+curve/2;
    if(floating){floating.setAttribute('visibility',short?'visible':'hidden');floating.setAttribute('x',(ax+bx)/2);floating.setAttribute('y',labelY);}
    inline?.setAttribute('visibility',short?'hidden':'visible');
    const notice=edge.querySelector('.kg-edge-admission-label');if(notice){notice.setAttribute('x',(ax+bx)/2);notice.setAttribute('y',a===b?ay-160:short?labelY-22:Math.min(ay,by)-46);}
    if(bx<ax&&a!==b)edge.querySelector('.kg-label-path').setAttribute('d',`M ${bx-dx*trim} ${by-dy*trim} Q ${(ax+bx)/2-dy/d*curve} ${(ay+by)/2+dx/d*curve} ${ax+dx*trim} ${ay+dy*trim}`);
  }};
  const updateNodes=()=>{for(const node of svg.querySelectorAll('.kg-node')){const p=workspace.positions.get(node.dataset.id);if(p){node.dataset.x=p.x;node.dataset.y=p.y;node.setAttribute('transform',`translate(${p.x},${p.y})`);}}};
  const updateRegions=()=>{for(const group of svg.querySelectorAll('.kg-tag-region')){const r=workspace.tagRegions.regions.get(group.dataset.tag);if(r){group.querySelector('circle').setAttribute('cx',r.x);group.querySelector('circle').setAttribute('cy',r.y);group.querySelector('circle').setAttribute('r',r.radius);group.querySelector('text').setAttribute('x',r.x);group.querySelector('text').setAttribute('y',r.y-r.radius+28);}}for(const handle of svg.querySelectorAll('.kg-region-resize')){const r=workspace.tagRegions.regions.get(handle.dataset.tag);if(r){handle.setAttribute('cx',r.x+r.radius/Math.sqrt(2));handle.setAttribute('cy',r.y+r.radius/Math.sqrt(2));}}};
  svg.addEventListener('pointerdown',e=>{if(e.button!==0||e.target.closest('.kg-edge'))return;const node=e.target.closest('.kg-node'),resize=e.target.closest('.kg-region-resize'),region=e.target.closest('.kg-tag-region');drag={node,resize,region,start:point(e),last:point(e),pan:{...pan},x:Number(node?.dataset.x),y:Number(node?.dataset.y),moved:false};(node||resize||region||svg).setPointerCapture(e.pointerId);});
  svg.addEventListener('pointermove',e=>{
    if(!drag)return;const p=point(e),dx=p.x-drag.start.x,dy=p.y-drag.start.y;if(Math.hypot(dx,dy)>4)drag.moved=true;
    if(drag.resize){const r=workspace.tagRegions.regions.get(drag.resize.dataset.tag),radius=Math.max(150,Math.min(900,Math.hypot((p.x-pan.x)/zoom-r.x,(p.y-pan.y)/zoom-r.y)));workspace.tagRegions.resize(r.tag,radius,workspace.regionMembers,workspace.positions);workspace.layout='manual';updateRegions();updateNodes();document.querySelector('#tag-region-status').textContent=workspace.tagRegions.message;const field=[...document.querySelectorAll('[data-region-radius]')].find(el=>el.dataset.regionRadius===r.tag);if(field)field.value=Math.round(workspace.tagRegions.regions.get(r.tag).radius);
    }else if(drag.node){
      const data=workspace.regionMembers.find(n=>n.id===drag.node.dataset.id),projected=placeInTagRegions({x:drag.x+dx/zoom,y:drag.y+dy/zoom},data||{},workspace.tagRegions.list());
      if(projected.ok){workspace.savePosition(drag.node.dataset.id,projected.point.x,projected.point.y);updateNodes();}
    }else if(drag.region){
      workspace.tagRegions.move(drag.region.dataset.tag,(p.x-drag.last.x)/zoom,(p.y-drag.last.y)/zoom,workspace.regionMembers,workspace.positions);workspace.layout='manual';updateRegions();updateNodes();
      document.querySelector('#tag-region-status').textContent=workspace.tagRegions.message;
    }else pan={x:drag.pan.x+dx,y:drag.pan.y+dy};
    drag.last=p;draw();
  });
  svg.addEventListener('pointerup',()=>{suppressClick=Boolean(drag?.moved);if(drag?.moved&&(drag.node||drag.region||drag.resize)){document.querySelector('[data-action=graph-manual-layout]')?.classList.add('primary');document.querySelector('[data-action=graph-auto-layout]')?.classList.remove('primary');}drag=null;workspace.saveLayout?.();});
  svg.addEventListener('pointercancel',()=>{drag=null;});
  svg.addEventListener('click',e=>{if(suppressClick){e.stopPropagation();suppressClick=false;return;}const node=e.target.closest('.kg-node');if(e.shiftKey&&node){e.stopPropagation();const id=node.dataset.id;workspace.selected.has(id)?workspace.selected.delete(id):workspace.selected.add(id);node.classList.toggle('kg-selected',workspace.selected.has(id));document.querySelector('#graph-selection-count').textContent=`已选 ${workspace.selected.size} 个对象；选择不修改知识`;}},true);
  svg.addEventListener('wheel',e=>{e.preventDefault();zoom=Math.max(.35,Math.min(2.5,zoom*(e.deltaY<0?1.1:1/1.1)));draw();workspace.saveLayout?.();},{passive:false});
  svg.addEventListener('keydown',e=>{if(['Enter',' '].includes(e.key)&&e.target.matches('[data-action]')){e.preventDefault();e.target.dispatchEvent(new MouseEvent('click',{bubbles:true}));}});
  draw();return {zoom(factor){zoom=Math.max(.35,Math.min(2.5,zoom*factor));draw();workspace.saveLayout?.();},reset(){zoom=1;pan={x:0,y:0};draw();workspace.saveLayout?.();}};
}
