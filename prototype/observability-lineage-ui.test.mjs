import test from 'node:test';
import assert from 'node:assert/strict';
import {renderSourceLineage} from '../seraph_platform/web_assets/observability-lineage-ui.mjs';
class Node{
 constructor(tag,text){this.tag=tag;this.textContent=text??'';this.children=[];this.classList={add(){}};}
 append(...children){this.children.push(...children);}
}
const e=(tag,text)=>new Node(tag,text),walk=n=>[n,...n.children.flatMap(walk)],text=n=>walk(n).map(n=>n.textContent).join(' ');
function data(){return {
 file_activity:{created_files:1,modified_files:1,source_version_events:2,retained_files:1,size_increase_characters:8,size_decrease_characters:3,unknown_size_deltas:0,unattributed_operation_events:2},
 extraction_funnel:{source_versions:2,triggered_versions:1,untriggered_versions:1,distinct_candidates:1,empty_successful_jobs:0,observed_retry_claims:1,jobs_with_incomplete_history:0,measured_duration_seconds:3,attempts_with_measured_duration:1,job_state_counts:{succeeded:1},versions:[{source_id:'source',source_revision:1,job_ids:['job'],candidate_ids:['candidate']}]},
 files:[{name:'visible.md',cache_id:'cache',last_source_change_at:1000,period_source_versions:2}],
 source_changes:[{cache_id:'cache',source_id:'source',source_revision:1,at:900,change:'created',delta_characters:8,candidate_ids:['candidate']},
  {cache_id:'cache',source_id:'source',source_revision:2,at:1000,change:'modified',delta_characters:-3,candidate_ids:[]}],
 extraction_jobs:[{job_id:'job',state:'succeeded',queued_at:900,last_updated_at:903,error_code:null,candidate_ids:['candidate'],outcome:'visible_candidates',attempt_history:[{event:'succeeded',attempt:2,at:903,duration_seconds:3}]}],
 candidate_states:[{assertion_id:'candidate',current_revision:1,review_status:'unassessed',confidence:null,acceptance_status:'not_accepted',known_promotion_blockers:['REVIEW_REQUIRED'],as_of:1000}],
 graph_changes:{snapshots:{end:{layers:{L2:{edges:[{id:'candidate',subject_id:'node-a',object_entity_id:'node-b',type:'uses'}]}}}}}
};}
function render(value=data()){
 let active=true;const host=e('main');
 renderSourceLineage({data:value,element:e,card:(title,description)=>{const c=e('article');c.append(e('h2',title),e('p',description));host.append(c);return c;},
  button:(title,click)=>Object.assign(e('button',title),{click}),active:()=>active});
 return {host,close(){active=false;}};
}
test('file sizes, event counts, unknown removals and operation ownership are explicit',()=>{
 const f=render();assert.match(text(f.host),/新增文件 1 · 修改文件 1 · 源版本变化 2/);
 assert.match(text(f.host),/大小增加 8 字符 · 减少 3/);assert.match(text(f.host),/移除文件：暂无历史数据/);
 assert.match(text(f.host),/不能归因于任一投影实例/);assert.match(text(f.host),/已观测重试领取 1/);
 assert.match(text(f.host),/不是端到端总耗时/);assert.doesNotMatch(text(f.host),/原文|PRIVATE/);
});
test('source version expands only its authorized task, candidate state and graph edge',()=>{
 const f=render(),detail=walk(f.host).find(n=>n.tag==='details'&&n.children[0]?.textContent.includes('源版本 1'));
 const click=walk(detail).find(n=>n.tag==='button'&&n.textContent==='载入该源版本链路').click;
 assert.doesNotMatch(text(detail),/任务 job|候选 candidate/);click();
 assert.match(text(detail),/任务 job · 成功/);assert.match(text(detail),/候选 candidate/);
 assert.match(text(detail),/未评估.*未接受/);assert.match(text(detail),/当前版本尚未通过审核/);
 assert.match(text(detail),/node-a → node-b · uses/);assert.match(text(detail),/耗时 3 秒/);
 const count=walk(detail).length;click();assert.equal(walk(detail).length,count);
});
test('zero visible candidates is not classified as empty and missing links remain unknown',()=>{
 const f=render(),detail=walk(f.host).find(n=>n.tag==='details'&&n.children[0]?.textContent.includes('源版本 2'));
 walk(detail).find(n=>n.tag==='button').click();
 assert.match(text(detail),/暂无关联抽取任务/);assert.match(text(detail),/不能据此判断抽取为空/);
});
test('all source versions can be paged and a departed view cannot append drilldown',()=>{
 const value=data();value.source_changes=Array.from({length:60},(_,i)=>({...value.source_changes[0],source_revision:i+1}));
 const f=render(value),detail=walk(f.host).find(n=>n.tag==='details'&&n.children[0]?.textContent==='源版本明细（60）');
 const count=()=>walk(detail).filter(n=>n.tag==='li').length;
 const more=walk(detail).find(n=>n.tag==='button'&&n.textContent==='继续显示 源版本明细');
 assert.equal(count(),25);more.click();assert.equal(count(),50);more.click();assert.equal(count(),60);assert.equal(more.hidden,true);
 const g=render(),first=walk(g.host).find(n=>n.tag==='details'&&n.children[0]?.textContent.includes('源版本 1'));
 g.close();walk(first).find(n=>n.tag==='button').click();assert.doesNotMatch(text(first),/任务 job/);
});
