/* Explicit metadata recording. Query inputs are transient and cleared on success. */
const percent=row=>row?.value==null?'暂无数据':`${(row.value*100).toFixed(1)}%（${row.numerator}/${row.denominator}）`;
const stamp=at=>new Date(at*1000).toISOString();
export function renderRecallObservations({data,element:e,card,button,active,request,scopeId,instanceId}){
 if(!data)return;
 if(data.unavailable){const panel=card('召回评测与查询样本','当前时间范围内的样本太多，暂无法汇总；请缩短时间范围。');panel.append(e('p','暂无统计，不代表没有查询或评测。'));return;}
 const panel=card('召回评测与查询样本','统计工作台样本与主机明确开启采集的 MCP/API 首屏查询（词法、语义、混合），两类分列；不保存查询原文或知识正文。');
 const online=data.online;
 for(const [origin,label] of [['workbench','工作台样本'],['tool','工具流量（未归属实例）']]){
  const row=data.online_by_origin?.[origin];
  if(row)panel.append(e('p',`${label}：${row.queries} 次 · 非空 ${percent(row.nonempty_rate)} · 有用反馈 ${percent(row.useful_feedback_rate)}`));
 }
 panel.append(e('p',`统计读取时点：${stamp(data.as_of)} · 已记录查询 ${online.queries} 次`),
  e('p',`非空结果率 ${percent(online.nonempty_rate)} · 无结果率 ${percent(online.zero_result_rate)}`),
  e('p',`有用反馈率 ${percent(online.useful_feedback_rate)} · 反馈覆盖率 ${percent(online.feedback_coverage)}`));
 if(data.previous_online)panel.append(e('p',`等长上期查询 ${data.previous_online.queries} 次 · 查询次数差 ${online.queries-data.previous_online.queries}`));
 if(data.previous_unavailable)panel.append(e('p','上期数据超过读取上限，暂无上期对比；本期指标按完整本期记录计算。'));
 const trend=e('details');trend.append(e('summary','查询 UTC 逐日趋势'));
 for(const day of data.online_trend_utc)trend.append(e('p',`${day.day_utc} · ${day.queries} 次 · 非空 ${percent(day.nonempty_rate)} · 有用反馈 ${percent(day.useful_feedback_rate)}`));
 if(!data.online_trend_utc.length)trend.append(e('p','暂无已记录查询。'));panel.append(trend);
 const records=data.online_items??[],history=e('details'),historyRows=e('div'),moreHolder=e('div');
 history.append(e('summary',`已记录查询明细（${records.length} 条）`),
  e('p','按采集时点、来源、知识层和 K 核对记录；不保留查询原文。只有本人且当前有写权限的未反馈记录可评分，管理员不能代他人反馈。反馈后刷新工作台更新比例。'),historyRows,moreHolder);panel.append(history);
 let shown=0;
 const showMore=()=>{
  if(!active())return;
  for(const row of records.slice(shown,shown+20)){
   const entry=e('section'),voteStatus=e('p'),voteHolder=e('div');
   entry.append(e('p',`${stamp(row.as_of)} · ${row.origin==='tool'?'工具流量':'工作台样本'} · ${row.layer} · K=${row.k} · ${row.instance_id??'未归属实例'}`),
    e('p',`记录 ${row.run_id} · ${row.nonempty?'有结果':'无结果'} · ${row.useful==null?'统计时点无反馈':row.useful?'有用':'无用'}`),voteHolder,voteStatus);
   if(row.can_feedback){
    let voting=false,done=false;const votes=[];
    for(const [useful,label] of [[true,'本条查询有用'],[false,'本条查询无用']]){
     const operation=crypto.randomUUID(),vote=button(label,async()=>{
      if(!active()||voting||done)return;voting=true;for(const control of votes)control.disabled=true;
      try{
       await request('/api/observability/feedback',{scope_id:scopeId,run_id:row.run_id,useful,operation_id:operation});
       done=true;if(active()){voteHolder.replaceChildren();voteStatus.textContent='已记录查询反馈。刷新工作台更新比例；此反馈不改变知识置信度。';}
      }catch(error){if(active())voteStatus.textContent=`反馈未完成：${error.message}。可重试相同反馈。`;}
      finally{voting=false;for(const control of votes)control.disabled=done;}
     },active);votes.push(vote);voteHolder.append(vote);
    }
   }
   historyRows.append(entry);
  }
  shown=Math.min(records.length,shown+20);moreHolder.replaceChildren();
  if(shown<records.length)moreHolder.append(button('继续显示查询',showMore,active));
 };
 showMore();if(!records.length)historyRows.append(e('p','暂无已记录查询。'));
 if(!data.evaluations.length)panel.append(e('p','Recall@K：未评测；暂无标注评测记录。'));
 for(const run of data.evaluations){
  const detail=e('details');detail.append(e('summary',`${run.dataset_version} · ${run.layer} · Recall@${run.k}：${run.macro_recall==null?'未评测':(run.macro_recall*100).toFixed(1)+'%'}`),
   e('p',`评测时点 ${stamp(run.as_of)} · 有效标注样本 ${run.sample_count} · 无可见应召回集合的样本 ${run.omitted_empty_expected}（不参与平均）`));
  for(const item of run.items)detail.append(e('p',`第 ${item.ordinal+1} 条 · ${percent(item)} · 遗漏：${item.missing_ids.join('，')||'无'}`));
  panel.append(detail);
 }
 const definition=e('details');definition.append(e('summary','指标定义与覆盖范围'),
  e('p','每条查询先取当前授权范围内真实词法排序的前 K 个去重知识 ID，命中标注数除以有权访问的应召回知识数，再对非空标注查询取宏平均。L3 标注只纳入评测时已接受的知识；不会用查询命中或当前召回资格反向缩小标注分母。各评测批次、K、层及版本分别展示；无结果率不能替代召回率。'),
  e('p','线上分母是已记录查询操作数。工具流量合并统计开启主机采集的 memory_search、memory_semantic_search 和 memory_hybrid_search 首屏成功调用；混合检索内部排序不重复计数。翻页和失败不计，重复执行首屏各计一次。未采集主机及旧版接口暂无统计；每空间工具记录在每个 UTC 日最多采集 10000 次；当日用尽后暂停，下一 UTC 日自动恢复。历史记录保留，不自动清理。检索仍正常，查询次数与比例可能缺失，需查看主机 LIMIT_EXCEEDED 告警。有用反馈率＝有用反馈查询数÷有反馈查询数；反馈覆盖率＝有反馈查询数÷已记录查询数。未反馈不作为负反馈。切换实例按记录时明确选择的实例筛选；未选择的记录为未归属。查询记录仅自己或管理员可见，读取时再次检查实例归属及全部证据权限。'));panel.append(definition);
 const controls=e('details');controls.append(e('summary','执行并记录查询 / 标注评测'));panel.append(controls);
 controls.append(e('p','点击后执行真实词法检索并新增元数据记录，需要写权限。查询原文只用于本次执行，成功后清空；为去重及检测评测集变更，新记录仅保留使用独立私有密钥计算的校验值。旧记录保持原样。标注格式为 JSON 数组，每项包含 query 与 expected_ids（应召回知识 UUID 数组）。版本内容变化时请更换版本号。'));
 const field=(label,tag='input')=>{const l=e('label',label),n=e(tag);n.setAttribute('aria-label',label);l.append(n);controls.append(l);return n;};
 const kind=field('记录类型','select');for(const [value,label] of [['online','单条查询样本'],['evaluation','标注评测']]){const o=e('option',label);o.value=value;kind.append(o);}kind.value='online';
 const layer=field('评测知识层','select');for(const value of ['L2','L3']){const o=e('option',value);o.value=value;layer.append(o);}layer.value='L2';
 const k=field('评测 K');k.type='number';k.min=1;k.max=100;k.value=20;
 const version=field('评测集版本');version.maxLength=64;version.value='';
 const query=field('查询或标注 JSON','textarea');query.value='';query.maxLength=60000;
 const status=e('p'),receipt=e('div');let retry=null,busy=false;
 const inputs=[kind,layer,k,version,query];
 const submit=button('执行并记录',async()=>{
  if(!active()||busy)return;
  const mode=kind.value;let samples;
  try{samples=mode==='evaluation'?JSON.parse(query.value):[{query:query.value.trim()}];}catch{status.textContent='标注 JSON 格式不正确。';return;}
  const args={scope_id:scopeId,instance_id:instanceId??null,kind:mode,layer:layer.value,k:Number(k.value),samples,dataset_version:mode==='evaluation'?version.value:null};
  if(!Number.isInteger(args.k)||args.k<1||args.k>100||!Array.isArray(samples)||!samples.length||samples.length>50){status.textContent='请检查 K 与样本数量（1–50 条）。';return;}
  const fingerprint=JSON.stringify(args);if(retry?.fingerprint!==fingerprint)retry={fingerprint,id:crypto.randomUUID()};
  status.textContent='正在检索并记录授权范围内的元数据。';receipt.replaceChildren();
  const submittedText=query.value;busy=true;submit.disabled=true;for(const input of inputs)input.disabled=true;
  try{
   const saved=await request('/api/observability/record',{...args,operation_id:retry.id});if(!active())return;
   if(query.value===submittedText)query.value='';retry=null;status.textContent=`已记录 ${saved.sample_count} 条。刷新工作台可查看本次统计。`;
   let voting=false;
   const votes=[];
   if(mode==='online')for(const [useful,label] of [[true,'本次查询有用'],[false,'本次查询无用']]){
    const operation=crypto.randomUUID(),vote=button(label,async()=>{
     if(!active()||voting)return;voting=true;for(const control of votes)control.disabled=true;
     try{
      await request('/api/observability/feedback',{scope_id:scopeId,run_id:saved.run_id,useful,operation_id:operation});
      if(active()){receipt.replaceChildren();status.textContent='已记录查询反馈。此反馈不改变知识置信度。';}
     }catch(error){if(active())status.textContent=`反馈未完成：${error.message}。可重试相同反馈。`;}
     finally{voting=false;for(const control of votes)control.disabled=false;}
    },active);votes.push(vote);receipt.append(vote);
   }
  }catch(error){if(active())status.textContent=`未完成：${error.message}。可用相同输入重试，重复操作不会增加样本。`;}
  finally{busy=false;submit.disabled=false;for(const input of inputs)input.disabled=false;}
 },active);controls.append(submit,status,receipt);
}
