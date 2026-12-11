/* Read-only dependency display. A positive check never certifies overall eligibility. */
export function describeEndpointDependencies(value,{id,revision,protectedContent=false}){
 if(protectedContent)return {kind:'unknown',title:'受保护内容未展示当前审核状态',text:'这里只显示已保存记录，请按权限核对来源与历史。'};
 if(value===undefined||value===null)return {kind:'unknown',title:'当前审核依据未提供',text:'这是存储记录，不能据此判断当前可用性。请重新读取核对。'};
 const versions=a=>Array.isArray(a)&&a.length<=2000&&a.every(n=>Number.isSafeInteger(n)&&n>=2&&n<=revision)&&new Set(a).size===a.length;
 const required=value.required_revisions,inactive=value.inactive_revisions;
 if(value.schema!=='seraph.endpoint-review-dependencies/1'||value.assertion_id!==id||!Number.isSafeInteger(revision)||revision<1||value.assertion_revision!==revision
  ||value.metadata_only!==true||typeof value.applicable!=='boolean'||!versions(required)||!versions(inactive)
  ||!Number.isSafeInteger(value.bindings_checked)||value.bindings_checked!==required.length||inactive.some(n=>!required.includes(n))
  ||value.applicable!==(inactive.length===0)||typeof value.input_digest!=='string'||!/^[0-9a-f]{64}$/.test(value.input_digest))
  return {kind:'unknown',title:'审核状态无法核实',text:'返回的身份、版本或依赖关系不完整。仅展示存储记录，请重新读取。'};
 if(!value.applicable)return {kind:'blocked',title:'审核依据已失效',text:`第 ${revision} 版依赖的第 ${inactive.join('、')} 版对象审核已失效，已暂停普通检索。历史分数和采信记录保留，不代表当前可用。`};
 return required.length?{kind:'clear',title:'对象审核依据未见失效',text:`仅本项依赖检查通过。第 ${revision} 版的来源、复核及采信仍需分别核对。`}
  :{kind:'none',title:'本版本没有绑定的对象审核',text:'这不代表知识已经核实，来源、复核及采信仍需分别核对。'};
}

export function renderEndpointDependencies({parent,value,id,revision,protectedContent,element:e,compact=false}){
 const status=describeEndpointDependencies(value,{id,revision,protectedContent});
 const box=e('section',undefined,`knowledge-admission knowledge-admission-${status.kind}`);
 box.setAttribute('aria-label','当前审核依赖检查');box.append(e('strong',status.title));
 if(!compact)box.append(e('p',status.text));
 parent.append(box);return status;
}
