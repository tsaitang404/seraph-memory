/* Complete scoped rule edits. No inferred names, partial saves or automatic grants. */
export function predicateValues(rows){
 if(!Array.isArray(rows)||rows.length>100)throw Error('每个空间最多配置 100 条关系规则。');
 const seen=new Set(),pairs=[];
 for(const row of rows){const name=row.name;
  if(typeof name!=='string'||!name||name!==name.trim()||Array.from(name).length>100)throw Error('请填写不带首尾空格的关系名称，最多 100 字符。');
  if(seen.has(name))throw Error('关系名称重复，请复用同一行。');
  if(!['single','multiple'].includes(row.cardinality))throw Error('请选择单值或多值。');
  seen.add(name);pairs.push([name,row.cardinality]);
 }
 return {predicates:Object.fromEntries(pairs)};
}
const label=value=>value==='single'?'单值：同一条件下只应有一个值':'多值：允许同时关联多个值';
export async function renderPredicateSettings({view,call,element:e,button,review,modal,active,refresh}){
 let data;
 try{
  data=await call('predicate_policy_get');if(!active())return;
  if(!Number.isInteger(data?.revision)||data.revision<0||!data.values?.predicates||typeof data.values.predicates!=='object'||Array.isArray(data.values.predicates))throw Error('Invalid policy response');
  predicateValues(Object.entries(data.values.predicates).map(([name,cardinality])=>({name,cardinality})));
 }catch{if(active()){const failed=e('section',undefined,'card');failed.append(e('h2','关系取值规则'),e('p','关系规则暂不可用，请核实服务版本或刷新页面。没有把读取失败当成空配置；其他设置仍可使用。'));view.append(failed);}return;}
 const previousValues={predicates:{...data.values.predicates}},box=e('section',undefined,'card');
 box.append(e('h2','关系取值规则'),e('p',`第 ${data.revision} 版。未声明的关系不假定为单值；规则名称需与知识中的关系名称完全一致。`),e('p','例如“所属主机”可按实际业务声明为单值，“依赖”通常允许多值。规则不会合并或删除知识；单值冲突会暂停自动晋升，人工决定仍保留并提示冲突。'));
 view.append(box);const rows=[],list=e('div',undefined,'predicate-rule-list');box.append(list);
 function add(name='',cardinality='multiple'){
  if(!active()||rows.length>=100)return;
  const line=e('div',undefined,'predicate-rule-row'),nameLabel=e('label','关系名称'),input=e('input');input.value=name;input.maxLength=200;input.setAttribute('aria-label','关系名称');nameLabel.append(input);
  const valueLabel=e('label','取值规则'),select=e('select');select.setAttribute('aria-label','取值规则');
  for(const value of ['multiple','single']){const option=e('option',label(value));option.value=value;select.append(option);}select.value=cardinality;valueLabel.append(select);
  const row={line,input,select};rows.push(row);line.append(nameLabel,valueLabel,button('移除声明',()=>{if(!active())return;const index=rows.indexOf(row);if(index<0)return;rows.splice(index,1);line.remove();update();}));list.append(line);update();
 }
 const addButton=button('添加关系规则',()=>add());const count=e('p');box.append(addButton,count);
 function update(){addButton.disabled=rows.length>=100;count.textContent=`已配置 ${rows.length} / 100 条。移除声明只恢复为“未指定”，不删除知识。`;}
 for(const [name,value] of Object.entries(previousValues.predicates).sort(([a],[b])=>a.localeCompare(b)))add(name,value);
 update();
 const reasonLabel=e('label','关系规则修改原因'),reason=e('input');reason.setAttribute('aria-label','关系规则修改原因');reasonLabel.append(reason);box.append(reasonLabel);
 function renderValues(parent,value){const entries=Object.entries(value.predicates);if(!entries.length){parent.append(e('p','未声明单值或多值规则。'));return;}const table=e('table',undefined,'predicate-review-table'),head=e('tr');head.append(e('th','关系名称'),e('th','取值规则'));table.append(head);for(const [name,v] of entries){const row=e('tr');row.append(e('td',name),e('td',label(v)));table.append(row);}parent.append(table);}
 const actions=e('div',undefined,'actions');box.append(actions);
 actions.append(button('检查关系规则变更',()=>{if(!active())return;const values=predicateValues(rows.map(row=>({name:row.input.value,cardinality:row.select.value})));review({title:'保存关系取值规则',description:'完整替换本空间规则。改为单值可能暂停有不同值的自动知识；取消单值可能解除相应暂停。不会替你选择正确值、合并对象或清除正反极性冲突。',tool:'predicate_policy_configure',values,previousValues,renderValues,revision:data.revision,reason:reason.value,done:refresh});}));
 actions.append(button('查看规则历史',async()=>{
  if(!active())return;const target=modal('关系规则历史');let before;
  const history=e('div'),notice=e('p');target.body.append(notice,history);
  const more=button('加载更多规则历史',load);target.body.append(more);
  async function load(){if(!active()||!target.active())return;const result=await call('predicate_policy_history',{limit:25,...(before?{before_revision:before}:{})});if(!active()||!target.active())return;
   notice.textContent=`查询时当前第 ${result.current_revision} 版；编辑表单仍基于第 ${data.revision} 版，保存时会再次核对。`;
   for(const item of result.items){const card=e('article',undefined,'card');card.append(e('h3',`第 ${item.revision} 版`),e('p',item.reason),e('p',Number.isFinite(item.created_at)?new Date(item.created_at*1000).toLocaleString():'时间未知'));renderValues(card,item.values);history.append(card);}
   before=result.next_before;more.hidden=!result.has_more;if(!history.children.length)history.append(e('p','尚无已保存的规则历史。'));
  }
  await load();
 }));
 box.append(e('p','保存仅限已有管理员权限，需要修改原因和版本核对；不会授予权限或调用模型。'));
}
