/* Existing native planning policy; this UI neither runs models nor approves facts. */
const highFields=['rename','retype','knowledge_revision','merge','split'];
const fields=['adjust_at','auto_description','auto_aliases','auto_tags'];
const defaults={adjust_at:.85,auto_description:true,auto_aliases:true,auto_tags:true};
const score=v=>typeof v==='number'&&Number.isFinite(v)&&v>=0&&v<=1;
const exact=(v,names)=>v&&typeof v==='object'&&!Array.isArray(v)&&Object.keys(v).sort().join('|')===[...names].sort().join('|');
export function adjustmentValues(value){
 if((!exact(value,['enabled','skill_id','execution'])&&!exact(value,['enabled','skill_id','execution','high_impact']))||typeof value.enabled!=='boolean'||typeof value.skill_id!=='string'||!/^[a-z][a-z0-9._-]{0,127}$/.test(value.skill_id)||!exact(value.execution,fields)||!score(value.execution.adjust_at)||fields.slice(1).some(k=>typeof value.execution[k]!=='boolean'))throw Error('请核对自动调整的完整参数、Skill 名称和 0–1 阈值。');
 if(Object.hasOwn(value,'high_impact')&&(!exact(value.high_impact,highFields)||highFields.some(k=>typeof value.high_impact[k]!=='boolean')))throw Error('高影响动作策略不完整。');
 return {enabled:value.enabled,skill_id:value.skill_id,execution:{...value.execution},...(Object.hasOwn(value,'high_impact')?{high_impact:{...value.high_impact}}:{})};
}
export async function renderAdjustmentSettings({view,call,element:e,button,active=()=>true,review,refresh,verificationThreshold,promotionThreshold}){
 if(!active())return;
 let data,previous;
 try{
  data=await call('adjustment_policy_get');if(!active())return;
  const value=data?.values;
  if(data?.schema!=='seraph.adjustment-policy/1'||!Number.isSafeInteger(data.revision)||data.revision<0||data.read_only!==true||!value||![['enabled','skill_id'],['enabled','skill_id','execution'],['enabled','skill_id','high_impact'],['enabled','skill_id','execution','high_impact']].some(keys=>exact(value,keys))||!score(verificationThreshold)||!score(promotionThreshold))throw Error('Invalid adjustment policy');
  if(data.revision===0&&(data.source_id!==null||data.reason!==null||value.enabled!==true||value.skill_id!=='memory.adjust'||(Object.hasOwn(value,'execution')||Object.hasOwn(value,'high_impact'))))throw Error('Invalid empty policy');
  if(data.revision>0&&(typeof data.source_id!=='string'||!data.source_id||typeof data.reason!=='string'||!data.reason))throw Error('Invalid saved policy');
  previous=adjustmentValues({...value,execution:Object.hasOwn(value,'execution')?value.execution:{...defaults}});
 }catch{
  if(active()){const box=e('section',undefined,'card');box.append(e('h2','L2 自动调整'),e('p','自动调整策略读取失败，未使用空配置替代。请核对服务版本或刷新；其他设置仍可使用。'));view.append(box);}return;
 }
 const box=e('section',undefined,'card');view.append(box);
 box.append(e('h2','L2 自动调整'),e('p',`策略第 ${data.revision} 版。当前查实阈值 ${verificationThreshold} ≤ 自动调整阈值 ≤ 晋升阈值 ${promotionThreshold}；保存时后台重新核对。`));
 box.append(e('p','调整先生成提案并独立复核，再按原生证据、置信度、权限和人工锁执行。模型自评分不代替查实；保存配置不调用模型、不修改知识。'));
 if(!Object.hasOwn(data.values,'execution'))box.append(e('p','执行参数尚未独立保存，以下显示当前合同默认值；保存时会明确记录整套执行参数。'));
 function input(label,value,type='text'){
  const l=e('label',label),n=e('input');n.type=type;n.setAttribute('aria-label',label);
  if(type==='checkbox'){n.checked=value;l.prepend(n);}else{n.value=value;l.append(n);}box.append(l);return n;
 }
 const enabled=input('启用自动调整提案',previous.enabled,'checkbox');
 const skill=input('既有调整 Skill 名称',previous.skill_id);
 const threshold=input('自动调整阈值（0–1）',previous.execution.adjust_at,'number');threshold.min=0;threshold.max=1;threshold.step=.01;
 const description=input('自动润色实体说明',previous.execution.auto_description,'checkbox');
 const tags=input('自动追加标签',previous.execution.auto_tags,'checkbox');
 const aliases=input('自动追加名称别名',previous.execution.auto_aliases,'checkbox');
 box.append(e('p','名称别名只是非唯一检索提示。关闭提案不撤回已完成的知识，也不能取消已发出的远端请求。'));
 const high={...Object.fromEntries(highFields.map(k=>[k,false])),...previous.high_impact};
 box.append(e('h3','实体名称与类型自动纠正'),e('p','以下两项默认关闭。开启后仍须独立查实的原始事实、等价复核、当前实体版本、阈值、权限与人工锁全部通过；关联笔记或同步阻碍会保留提案，不会据模型建议强行修改。'));
 const rename=input('允许自动纠正实体名称',high.rename,'checkbox');
 const retype=input('允许自动纠正实体类型',high.retype,'checkbox');
 box.append(e('p','本页只开放已实现的名称与类型纠正。知识修订、合并和拆分配置沿用已有值；这些开关不代表相应自动执行已完成。'));
 const reason=input('自动调整策略修改原因','');
 function renderValues(parent,value){
  const high=value.high_impact??Object.fromEntries(highFields.map(k=>[k,false]));
  parent.append(e('p',(value.high_impact?'高影响动作策略：':'未单独保存的高影响动作默认关闭：')+highFields.map(k=>({rename:'改名',retype:'改类型',knowledge_revision:'知识修订',merge:'合并',split:'拆分'})[k]+'：'+(high[k]?'策略允许':'关闭')).join('；')+'。名称与类型可在本页调整，其余动作保留已有配置。'));
  parent.append(e('p',`提案：${value.enabled?'开启':'关闭'}；Skill：${value.skill_id}；调整阈值：${value.execution.adjust_at}`));
  for(const [key,label] of [['auto_description','润色实体说明'],['auto_tags','追加标签'],['auto_aliases','追加名称别名']])parent.append(e('p',`${label}：${value.execution[key]?'允许':'关闭'}`));
 }
 box.append(button('检查自动调整策略变更',()=>{
  if(!active())return;
  if(!String(threshold.value).trim())throw Error('请填写自动调整阈值。');
  const values=adjustmentValues({enabled:enabled.checked,skill_id:skill.value.trim(),execution:{adjust_at:Number(threshold.value),auto_description:description.checked,auto_tags:tags.checked,auto_aliases:aliases.checked},...((Object.hasOwn(previous,'high_impact')||rename.checked||retype.checked)?{high_impact:{...high,rename:rename.checked,retype:retype.checked}}:{})});
  if(values.execution.adjust_at<verificationThreshold||values.execution.adjust_at>promotionThreshold)throw Error('自动调整阈值必须位于当前查实和晋升阈值之间；请先核对相关策略。');
  review({title:'保存自动调整策略',description:'核对本空间原有和拟保存的全部规则。仍需已有管理员权限、独立证据复核和人工锁检查；不会授予权限或自动批准模型判断。',tool:'adjustment_policy_configure',values,previousValues:previous,renderValues,revision:data.revision,reason:reason.value,done:refresh});
 }));
}
