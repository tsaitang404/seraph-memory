/* All drilldown stays inside the already authorized observation response. */
const states={queued:'待处理',running:'执行中',retry_wait:'等待重试',succeeded:'成功',failed:'失败',cancelled:'已取消',superseded:'输入已变化'};
const reviews={unassessed:'未评估',needs_review:'待审核',verified:'已核验',rejected:'已拒绝'};
const accepts={not_accepted:'未接受',accepted:'已接受',disputed:'有争议',retracted:'已撤回'};
const blockers={PROMOTION_DISABLED:'自动晋升关闭',REVIEW_REQUIRED:'当前版本尚未通过审核',CONFIDENCE_BELOW_THRESHOLD:'置信度未评估或低于阈值',STRUCTURE_REQUIRED:'缺少结构化实体关系'};
const time=value=>value==null?'暂无数据':new Date(value*1000).toISOString();
const signed=value=>value==null?'未知':`${value>=0?'+':''}${value}`;

export function renderSourceLineage({data,element:e,card,button,active}){
 const activity=data.file_activity,funnel=data.extraction_funnel;
 if(!activity||!funnel)return;
 const panel=card('源版本与抽取链路','本次授权范围内的文件、源版本、抽取任务和候选。点击源版本展开关联记录；明细分页显示，不截断为最近 20 条。');
 panel.classList.add('observability-lineage');
 panel.append(e('p',`期间新增文件 ${activity.created_files} · 修改文件 ${activity.modified_files} · 源版本变化 ${activity.source_version_events} 次 · 当前留存文件 ${activity.retained_files}`),
  e('p',`文件大小增加 ${activity.size_increase_characters} 字符 · 减少 ${activity.size_decrease_characters} 字符 · 差量未知 ${activity.unknown_size_deltas} 次；大小差量不等于文本编辑量。`),
  e('p',`移除文件：暂无历史数据。未归属操作 ${activity.unattributed_operation_events} 次；实例筛选按当前绑定限制可见范围，共享源变化不能归因于任一投影实例。`),
  e('p',`变化源版本 ${funnel.source_versions} · 已触发抽取 ${funnel.triggered_versions} · 尚无关联任务 ${funnel.untriggered_versions} · 去重候选 ${funnel.distinct_candidates}`),
  e('p',`成功空报告 ${funnel.empty_successful_jobs} · 已观测重试领取 ${funnel.observed_retry_claims} 次 · 缺完整尝试历史的任务 ${funnel.jobs_with_incomplete_history}`),
  e('p',`已测量尝试耗时 ${funnel.measured_duration_seconds==null?'暂无数据':funnel.measured_duration_seconds+' 秒'}（${funnel.attempts_with_measured_duration} 次结束事件；部分记录，不是端到端总耗时）。`));
 for(const [state,count] of Object.entries(funnel.job_state_counts))panel.append(e('p',`${states[state]??state}任务 ${count} 个`));
 const files=new Map(data.files.map(row=>[row.cache_id,row]));
 const jobs=new Map(data.extraction_jobs.map(row=>[row.job_id,row]));
 const candidates=new Map(data.candidate_states.map(row=>[row.assertion_id,row]));
 const versions=new Map(funnel.versions.map(row=>[`${row.source_id}:${row.source_revision}`,row]));
 const edges=new Map((data.graph_changes?.snapshots?.end?.layers?.L2?.edges??[]).map(row=>[row.id,row]));
 pages(panel,'文件最近变化',data.files,row=>{
  const item=e('li');item.append(e('p',`${row.name} · ${row.cache_id} · 最近源变化 ${time(row.last_source_change_at)} · 期间源版本 ${row.period_source_versions}`));return item;
 });
 pages(panel,'源版本明细',[...data.source_changes].reverse(),row=>{
  const item=e('li'),detail=e('details');item.append(detail);
  detail.append(e('summary',`${files.get(row.cache_id)?.name??row.cache_id} · 源版本 ${row.source_revision} · ${row.change==='created'?'新增':'修改'} · ${time(row.at)} · 大小差 ${signed(row.delta_characters)}`),
   e('p',`源 ${row.source_id} · 操作实例未归属`));
  let loaded=false;
  detail.append(button('载入该源版本链路',()=>{
   if(!active()||loaded)return;loaded=true;
   const version=versions.get(`${row.source_id}:${row.source_revision}`);
   if(!version?.job_ids.length)detail.append(e('p','暂无关联抽取任务；不能据此判断未触发的原因。'));
   for(const id of version?.job_ids??[])task(detail,jobs.get(id));
   const ids=[...new Set([...(row.candidate_ids??[]),...(version?.candidate_ids??[])])];
   if(!ids.length)detail.append(e('p','暂无可展示的关联候选；不能据此判断抽取为空。'));
   for(const id of ids)candidate(detail,id);
  },active));
  return item;
 });
 const definition=e('details');definition.append(e('summary','链路口径与历史限制'),
  e('p','期间指源内容版本的 [开始,结束) 区间。任务状态、候选审核及接受状态是当前读取时点，图谱指同页所选结构时点。抽取重试和重复投影不增加稳定候选数。文件新增与修改按文件 ID 去重，两者可重叠；策略修订不计源版本。未记录文件删除历史，不能将当前文件数当作历史期末存量。'),
  e('p','空报告必须明确记录成功且入库、待审、合并路由均为空，并且没有抽取 claim。不能授权的原始报告计数保持暂无数据。候选门槛只展示当前版本可证明的审核、置信度和结构条件，未执行其他晋升检查，也不代表允许自动晋升。'));panel.append(definition);
 function task(parent,row){
  if(!row)return;
  const detail=e('details');detail.append(e('summary',`任务 ${row.job_id} · ${states[row.state]??row.state}`),
   e('p',`排队 ${time(row.queued_at)} · 最后状态变化 ${time(row.last_updated_at)} · 错误码 ${row.error_code??'无'} · 可见去重候选 ${row.candidate_ids.length}`),
   e('p',row.outcome==='empty'?'已记录成功空报告。':row.outcome==='visible_candidates'?'存在可见候选。':'结果未分类，原始入库/待审计数暂无可授权数据。'));
  if(!row.attempt_history?.length)detail.append(e('p','暂无尝试历史。'));
  else pages(detail,'尝试事件',row.attempt_history,event=>{const li=e('li');li.append(e('p',`${time(event.at)} · ${event.event} · 尝试 ${event.attempt}${event.duration_seconds!=null?' · 耗时 '+event.duration_seconds+' 秒':''}${event.error_code?' · '+event.error_code:''}${event.end_observed===false?' · 尚未观测结束':''}`));return li;});
  parent.append(detail);
 }
 function candidate(parent,id){
  const detail=e('details');detail.append(e('summary','候选 '+id));const row=candidates.get(id);
  if(row){detail.append(e('p',`当前版本 ${row.current_revision} · ${reviews[row.review_status]??row.review_status} · 审核置信度 ${row.confidence??'未评估'} · ${accepts[row.acceptance_status]??row.acceptance_status} · 时点 ${time(row.as_of)}`));
   for(const reason of row.known_promotion_blockers)detail.append(e('p',blockers[reason]??reason));
   if(!row.known_promotion_blockers.length)detail.append(e('p','所列门槛无阻塞；其他晋升条件未执行，不能据此判断可晋升。'));
  }else detail.append(e('p','此候选不在当前源版本关联集合，审核状态暂无数据。'));
  const edge=edges.get(id);
  detail.append(e('p',edge?`L2 结构关联：${edge.subject_id} → ${edge.object_entity_id} · ${edge.type??'未记录类型'}`:'所选结构时点暂无可见关系边。'));
  parent.append(detail);
 }
 function pages(parent,title,rows,format){
  const detail=e('details');detail.append(e('summary',`${title}（${rows.length}）`));const list=e('ul');detail.append(list);let offset=0;
  const more=button('继续显示 '+title,()=>{if(active())load();},active);
  function load(){for(const row of rows.slice(offset,offset+25))list.append(format(row));offset=Math.min(rows.length,offset+25);more.hidden=offset>=rows.length;}
  load();detail.append(more);parent.append(detail);
 }
}
