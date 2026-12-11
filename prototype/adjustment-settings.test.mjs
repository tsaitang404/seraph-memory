import test from 'node:test';
import assert from 'node:assert/strict';
import {adjustmentValues,renderAdjustmentSettings} from '../seraph_platform/web_assets/adjustment-settings.mjs';
class Node{
 constructor(tag,text){this.tag=tag;this.textContent=text??'';this.children=[];this.attrs={};}
 append(...n){this.children.push(...n);}prepend(...n){this.children.unshift(...n);}setAttribute(k,v){this.attrs[k]=v;}
}
const walk=n=>[n,...n.children.flatMap(walk)];
const empty={schema:'seraph.adjustment-policy/1',revision:0,source_id:null,reason:null,read_only:true,values:{enabled:true,skill_id:'memory.adjust'}};
function fixture(response=empty){
 const view=new Node('main'),reviews=[],calls=[];let active=true;
 const config={view,call:async(name,args)=>{calls.push({name,args});return typeof response==='function'?response():structuredClone(response);},element:(...a)=>new Node(...a),button:(label,fn)=>{const n=new Node('button',label);n.click=fn;return n;},active:()=>active,review:r=>reviews.push(r),refresh:()=>{},verificationThreshold:.65,promotionThreshold:.95};
 return {view,calls,reviews,config,render:()=>renderAdjustmentSettings(config),clear(){active=false;},find:t=>walk(view).find(n=>n.textContent===t),field:t=>walk(view).find(n=>n.attrs['aria-label']===t),text:()=>walk(view).map(n=>n.textContent).join('\n')};
}
test('reading inherited execution defaults is read-only and explicitly labelled',async()=>{
 const f=fixture();await f.render();assert.deepEqual(f.calls,[{name:'adjustment_policy_get',args:undefined}]);
 assert.equal(f.field('自动调整阈值（0–1）').value,.85);assert.equal(f.field('自动追加名称别名').checked,true);
 assert.match(f.text(),/当前合同默认值/);assert.equal(f.reviews.length,0);
});
test('complete reviewed settings include original revision and separate action switches',async()=>{
 const f=fixture();await f.render();f.field('自动追加名称别名').checked=false;f.field('自动调整阈值（0–1）').value='.9';f.field('自动调整策略修改原因').value='Reviewed actions';
 await f.find('检查自动调整策略变更').click();const r=f.reviews[0];
 assert.equal(r.tool,'adjustment_policy_configure');assert.equal(r.revision,0);assert.equal(r.reason,'Reviewed actions');
 assert.deepEqual(r.values,{enabled:true,skill_id:'memory.adjust',execution:{adjust_at:.9,auto_description:true,auto_tags:true,auto_aliases:false}});
 assert.equal(r.previousValues.execution.auto_aliases,true);assert.equal(f.calls.length,1);
 f.field('自动追加名称别名').checked=true;assert.equal(r.values.execution.auto_aliases,false);
});
test('explicit existing execution settings do not revert to default actions',async()=>{
 const values={enabled:false,skill_id:'memory.adjust',execution:{adjust_at:.7,auto_description:false,auto_tags:false,auto_aliases:false}};
 const f=fixture({...empty,revision:4,source_id:'source',reason:'Existing',values});await f.render();assert.equal(f.field('启用自动调整提案').checked,false);assert.equal(f.field('自动调整阈值（0–1）').value,.7);assert.doesNotMatch(f.text(),/当前合同默认值/);
});
test('blank nonfinite and unordered thresholds cannot open a review',async()=>{
 const f=fixture();await f.render();
 for(const value of ['',NaN,Infinity,-.1,1.1,.6,.96]){f.field('自动调整阈值（0–1）').value=value;assert.throws(()=>f.find('检查自动调整策略变更').click());}
 assert.equal(f.reviews.length,0);assert.equal(f.calls.length,1);
});
test('unsupported fields and malformed policies never become a default form',async()=>{
 for(const v of [{...empty,schema:'unknown'},{...empty,revision:true},{...empty,source_id:'unexpected'},{...empty,values:{...empty.values,extra:true}},{...empty,revision:1,source_id:'source',reason:'Existing',values:{...empty.values,execution:{adjust_at:.8}}}]){
  const f=fixture(v);await f.render();assert.match(f.text(),/未使用空配置/);assert.equal(f.field('自动调整阈值（0–1）'),undefined);
 }
 const f=fixture(()=>{throw Error('Private upstream');});await f.render();assert.doesNotMatch(f.text(),/Private upstream/);
});
test('closed scope blocks late reads and retained action callbacks',async()=>{
 let resolve;const f=fixture(()=>new Promise(r=>resolve=r));const pending=f.render();f.clear();resolve(empty);await pending;assert.equal(f.view.children.length,0);
 const g=fixture();await g.render();const action=g.find('检查自动调整策略变更');g.clear();await action.click();assert.equal(g.reviews.length,0);
});
test('values reject unknown actions and invalid stable Skill names',()=>{
 const good={enabled:true,skill_id:'memory.adjust',execution:{adjust_at:.85,auto_description:true,auto_tags:true,auto_aliases:true}};
 for(const v of [{...good,skill_id:'../other'},{...good,execution:{...good.execution,auto_merge:true}},{...good,execution:{...good.execution,auto_aliases:1}},{...good,enabled:1}])assert.throws(()=>adjustmentValues(v));
 assert.deepEqual(adjustmentValues(good),good);
});
test('existing high-impact configuration survives editing low-impact controls',async()=>{
 const high_impact={rename:true,retype:false,knowledge_revision:false,merge:false,split:false};const f=fixture({...empty,revision:1,source_id:'policy',reason:'Saved',values:{...empty.values,high_impact}});await f.render();f.field('自动调整策略修改原因').value='Keep existing policy';await f.find('检查自动调整策略变更').click();assert.deepEqual(f.reviews[0].values.high_impact,high_impact);assert.deepEqual(f.reviews[0].previousValues.high_impact,high_impact);
});
test('malformed high-impact settings fail closed instead of dropping them',async()=>{
 const f=fixture({...empty,revision:1,source_id:'policy',reason:'Saved',values:{...empty.values,high_impact:{rename:true}}});await f.render();assert.match(f.text(),/策略读取失败/);assert.equal(f.find('检查自动调整策略变更'),undefined);
});

test('high metadata controls inherit disabled defaults without writing or changing legacy shape',async()=>{
 const f=fixture();await f.render();assert.equal(f.field('允许自动纠正实体名称').checked,false);assert.equal(f.field('允许自动纠正实体类型').checked,false);assert.equal(f.calls.length,1);assert.equal(f.reviews.length,0);await f.find('检查自动调整策略变更').click();assert.equal(Object.hasOwn(f.reviews[0].values,'high_impact'),false);
});
test('enabling supported metadata controls requires full separate reviewed policy',async()=>{
 const f=fixture();await f.render();f.field('允许自动纠正实体名称').checked=true;f.field('允许自动纠正实体类型').checked=true;await f.find('检查自动调整策略变更').click();const r=f.reviews[0];assert.deepEqual(r.values.high_impact,{rename:true,retype:true,knowledge_revision:false,merge:false,split:false});assert.equal(Object.hasOwn(r.previousValues,'high_impact'),false);assert.equal(f.calls.length,1);const original=new Node('div');r.renderValues(original,r.previousValues);assert.match(walk(original).map(n=>n.textContent).join(' '),/默认关闭.*改名：关闭.*改类型：关闭/);const summary=new Node('div');r.renderValues(summary,r.values);assert.match(walk(summary).map(n=>n.textContent).join(' '),/改名：策略允许.*改类型：策略允许/);f.field('允许自动纠正实体名称').checked=false;assert.equal(r.values.high_impact.rename,true);
});
test('editing supported controls preserves unsupported existing action intent',async()=>{
 const high_impact={rename:true,retype:false,knowledge_revision:true,merge:true,split:true};const f=fixture({...empty,revision:2,source_id:'policy',reason:'Existing',values:{...empty.values,high_impact}});await f.render();f.field('允许自动纠正实体名称').checked=false;f.field('允许自动纠正实体类型').checked=true;await f.find('检查自动调整策略变更').click();assert.deepEqual(f.reviews[0].values.high_impact,{...high_impact,rename:false,retype:true});assert.deepEqual(f.reviews[0].previousValues.high_impact,high_impact);
});
