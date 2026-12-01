/* Maintenance metadata only. This view never replays, unfreezes or reads content. */
const labels={
 SCOPE_NOT_FROZEN:'空间当前未冻结，需维护者核对状态',WORKSPACE_MISMATCH:'清单与空间身份不一致',
 CURRENT_CATALOG_LIMIT:'当前停止记录超出校验预算',UNACCOUNTED_CURRENT_STOPS:'存在清单尚未涵盖的停止记录',
 MISSING_STOP_JOURNALS:'缺少清单要求的停止日志',CONFLICTING_STOP_JOURNALS:'停止日志与固定摘要冲突',
 INCOMPLETE_CURRENT_COVERAGE:'当前来源或派生记录尚未完整覆盖',TARGETS_UNAVAILABLE:'备份中缺少日志目标',
 CURRENT_LINEAGE_INCOMPLETE:'当前来源关系尚未完整核对',UNACCOUNTED_CURRENT_DESCENDANTS:'存在尚未涵盖的派生来源',
 PRINCIPAL_UNAVAILABLE:'原操作身份不可用',BLOCK_ID_CONFLICT:'停止封锁标识冲突',REQUEST_CONFLICT:'原请求内容冲突',
 REQUEST_ID_CONFLICT:'原请求标识冲突',PARTIAL_REQUEST_CONFLICT:'原请求仅部分存在且无法安全补齐',
 PARTIAL_STOP_CONFLICT:'停止记录仅部分存在且无法安全补齐',STOP_CONFLICT:'原停止记录冲突'
};
const label=code=>labels[code]??'其他阻碍（'+String(code)+ '）';
export async function renderRecoveryStatus({host,call,element:e,active}){
 const status=e('div',undefined,'recovery-diagnostics');status.role='status';host.append(status);
 status.append(e('p','正在核对恢复元数据…'));
 let data;
 try{data=await call('forgetting_recovery_status');}
 catch(error){if(!active())return;status.replaceChildren();status.append(e('p',['FORBIDDEN','NOT_FOUND','TOKEN_SCOPE'].includes(error.message)?'详细恢复记录仅供有维护权限的账号查看。请联系维护者核对，当前读取仍暂停。':'暂时无法取得恢复详情。当前读取仍暂停，请稍后刷新。'));return;}
 if(!active())return;
 status.replaceChildren();status.role='region';status.ariaLabel='恢复核对详情';
 if(data.state!=='armed'){
  status.append(e('p',data.state==='released'?'读取闸门已有释放记录。请刷新恢复状态，重新核实当前空间。':'当前未查到已登记的读取闸门。请刷新恢复状态；此页面不会据此自行恢复读取。'));return;
 }
 const check=data.current_check;
 if(!check||!Array.isArray(check.blockers)){status.append(e('p','恢复详情不完整，请由维护者核对。当前读取仍暂停。'));return;}
 const ready=check.ready_for_local_unfreeze===true&&!check.blockers.length&&check.frozen!==false;
 const title=ready?'固定清单已满足，仍等待维护者显式解冻':'固定清单尚未满足，继续暂停读取';
 status.append(e('h3',title),e('p',`闸门第 ${data.revision} 版 · 冻结第 ${data.frozen_revision} 版 · 清单要求 ${check.source_stop_count} 条停止记录`));
 const pin=e('p','固定清单摘要：');pin.append(e('code',data.manifest_digest));status.append(pin);
 status.append(e('p','这里只核对已固定时点的清单，不证明源端最新状态或全部历史完整，也不表示资料已被物理删除。'));
 if(check.blockers.length){const list=e('ul');for(const code of check.blockers.slice(0,30))list.append(e('li',label(code)));status.append(list);}
 function entries(title,rows,format){
  if(!Array.isArray(rows)||!rows.length)return;
  const detail=e('details');detail.append(e('summary',`${title}（${rows.length}）`));const list=e('ul');
  for(const row of rows.slice(0,50)){const item=e('li');item.append(e('code',format(row)));list.append(item);}detail.append(list);
  if(rows.length>50)detail.append(e('p',`当前展示前 50 项，其余 ${rows.length-50} 项请通过维护工具核对。`));status.append(detail);
 }
 entries('缺失日志',check.missing_request_ids,row=>String(row));
 entries('摘要冲突',check.conflicting_request_ids,row=>String(row));
 entries('清单未涵盖的停止记录',check.unaccounted_current_request_ids,row=>String(row));
 entries('覆盖尚未完整的记录',check.incomplete_current_coverage,row=>`${row.request_id} · ${(Array.isArray(row.blockers)?row.blockers:[]).map(label).join('；')}`);
 const history=e('details');history.append(e('summary','登记与释放历史'+(data.history_truncated?'（有更早记录未展示）':'')));
 for(const item of (data.history??[]).slice(0,100)){
  const row=e('p',`第 ${item.revision} 版 · ${item.state==='armed'?'登记读取限制':'释放读取限制'} · 冻结第 ${item.frozen_revision} 版`);
  if(item.reason)row.append(e('span',' · '+item.reason));history.append(row);
 }status.append(history);
 status.append(e('p',ready?'维护者须通过维护工具完成最终核对与显式解冻；本页不自动解除限制。':'请维护者通过日志重放预览核对缺项；目标缺失或存在冲突时保持冻结，不创建替代对象。'));
}
