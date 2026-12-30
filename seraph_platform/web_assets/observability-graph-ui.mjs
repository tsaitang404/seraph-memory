/* Read-only metadata drilldown for retained structure, never source bodies. */
const kinds={entity_revision:'实体版本',relation_revision:'关系版本',relation_acceptance:'关系接受状态',entity_redirect:'身份重定向'};
const changes={added:'新增',updated:'更新',removed:'移除',accepted:'接受',disputed:'争议',retracted:'撤销',active:'启用',released:'解除'};
const time=value=>new Date(value*1000).toISOString();
const type=value=>value??'未记录类型';

export function renderGraphChanges({graph,element:e,card,button,active}){
 if(!graph)return;
 if(graph.unavailable){card('图谱变化记录','可见关系或留存历史超过图谱读取上限，暂无统计；其他面板仍可查看。');return;}
 const panel=card('图谱变化记录','当前授权证据完整可见的留存结构。L2 为候选版本，L3 为当时接受状态指向的版本；历史召回资格暂无数据。');
 panel.classList.add('observability-graph');
 const end=graph.snapshots?.end;
 if(end){
  panel.append(e('p',`统计时点：${time(end.as_of)} · ${end.exclusive?'不含该时刻':'包含该时刻'}；节点仅统计关系关联的原始实体 ID。`));
  for(const layer of ['L2','L3']){
   const row=end.layers[layer],start=graph.snapshots.start?.layers[layer],delta=graph.difference?.[layer];
   panel.append(e('h3',layer+' 留存结构'));
   panel.append(e('p',`期末节点 ${row.node_count} · 关系 ${row.edge_count}`));
   if(start)panel.append(e('p',`期初节点 ${start.node_count} · 关系 ${start.edge_count} · 期初时点 ${time(graph.snapshots.start.as_of)}（不含）`));
   if(delta){
    for(const [key,label] of [['nodes','节点'],['edges','关系']]){
     const d=delta[key];
     panel.append(e('p',`${label}净增 ${d.net} · 新增 ${d.added.length} · 移除 ${d.removed.length} · 更新 ${d.updated.length}`));
     for(const kind of ['added','removed','updated']){
      rows(`${layer} ${label}${changes[kind]}`,d[kind],item=>kind==='updated'?`${describe(item.before)} → ${describe(item.after)}`:describe(item));
     }
    }
   }else panel.append(e('p','尚未指定可比较的起始时点，暂无净增与增删差异。'));
   rows(layer+' 期末节点类型',row.node_type_counts,item=>`${type(item.type)}：${item.count}`);
   rows(layer+' 期末关系类型',row.relation_type_counts,item=>`${type(item.type)}：${item.count}`);
   rows(layer+' 期末节点明细',row.nodes,describe);
   rows(layer+' 期末关系明细',row.edges,describe);
  }
 }
 for(const item of graph.event_counts)panel.append(e('p',`${kinds[item.kind]??item.kind} · ${changes[item.change]??item.change}：${item.count} 次`));
 if(!graph.event_counts.length)panel.append(e('p','该时间范围暂无可见图谱变化。'));
 rows('按类型查看事件次数',graph.type_event_counts??[],item=>`${item.layer??'实体'} · ${kinds[item.kind]??item.kind} · ${type(item.type)} · ${changes[item.change]??item.change}：${item.count} 次`);
 rows('图谱事件明细',graph.events,item=>`${time(item.at)} · ${kinds[item.kind]??item.kind} · ${changes[item.change]??item.change} · ${item.id} · 第 ${item.revision} 版 · ${type(item.type)}${item.target_id?' → '+item.target_id:''}`);
 const definition=e('details');definition.append(e('summary','统计定义与历史限制'),e('p','时间范围 [开始,结束)，以秒级 UTC 时间核对；期初和历史期末均不包含边界事件，当前时点包含已记录变化。同一稳定 ID 在共享实例中只计一次。净增是两时点存量之差，事件次数单独统计。'),e('p','节点只包含本次可见关系关联的共享端点；实体事件表示关联变化，不代表由筛选实例执行。L2 排除截至该时点已撤回的关系。结构保留原始端点；重定向记录不等于合并已完成，也不改写节点或关系数量。关系版本、实体类型及接受状态可追溯，但历史来源归属、证据附着、失效和召回状态缺少完整快照。'));panel.append(definition);
 function rows(title,items,format){
  if(!items.length)return;
  const detail=e('details');detail.append(e('summary',`${title}（${items.length}）`));const list=e('ul');detail.append(list);let offset=0;
  const more=button('继续显示 '+title,()=>{if(!active())return;load();},active);
  function load(){for(const row of items.slice(offset,offset+50))list.append(e('li',format(row)));offset=Math.min(items.length,offset+50);more.hidden=offset>=items.length;}
  load();detail.append(more);panel.append(detail);
 }
}
function describe(item){return `${item.id} · 第 ${item.revision} 版 · ${type(item.type)}${item.subject_id?' · '+item.subject_id+' → '+item.object_entity_id:''}`;}
