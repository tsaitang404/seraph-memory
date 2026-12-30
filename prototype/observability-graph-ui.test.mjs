import test from 'node:test';
import assert from 'node:assert/strict';
import {renderGraphChanges} from '../seraph_platform/web_assets/observability-graph-ui.mjs';
class Node{
 constructor(tag,text){this.tag=tag;this.textContent=text??'';this.children=[];this.classList={add(){}};}
 append(...children){this.children.push(...children);}
}
const e=(tag,text)=>new Node(tag,text),walk=n=>[n,...n.children.flatMap(walk)],text=n=>walk(n).map(n=>n.textContent).join(' ');
const layer=()=>({node_count:0,edge_count:0,nodes:[],edges:[],node_type_counts:[],relation_type_counts:[]});
function graph(){return {events:[],event_counts:[],type_event_counts:[],snapshots:{start:null,end:{as_of:1000,exclusive:false,layers:{L2:layer(),L3:layer()}}},difference:null};}
function render(value){let active=true;const host=e('main');renderGraphChanges({graph:value,element:e,card:(title,description)=>{const c=e('section');c.append(e('h2',title),e('p',description));host.append(c);return c;},button:(title,click)=>Object.assign(e('button',title),{click}),active:()=>active});return {host,close(){active=false;}};}
test('bounded graph has an explicit unavailable state',()=>{
 const {host}=render({unavailable:'too_much_graph_history'});assert.match(text(host),/暂无统计/);assert.doesNotMatch(text(host),/期末节点 0/);
});
test('empty retained inventory has no fabricated starting point or recall result',()=>{
 const {host}=render(graph());assert.match(text(host),/期末节点 0 · 关系 0/);assert.match(text(host),/暂无净增与增删差异/);assert.match(text(host),/暂无可见图谱变化/);assert.match(text(host),/历史召回资格暂无数据/);assert.doesNotMatch(text(host),/100%|已完成合并/);
});
test('layer stock, net differences and authorized IDs remain separate from events',()=>{
 const value=graph(),delta=()=>({added:[],removed:[],updated:[],net:0});
 value.snapshots.start={as_of:900,exclusive:true,layers:{L2:layer(),L3:layer()}};
 value.difference={L2:{nodes:delta(),edges:delta()},L3:{nodes:delta(),edges:delta()}};
 value.difference.L2.nodes.added=[{id:'node-a',revision:2,type:'host'}];value.difference.L2.nodes.net=1;
 value.snapshots.end.layers.L2.node_count=1;
 value.events=[{at:999,kind:'entity_redirect',change:'released',id:'node-a',target_id:'node-b',revision:2,type:null}];
 value.event_counts=[{kind:'entity_redirect',change:'released',count:1}];
 const {host}=render(value);assert.match(text(host),/期初时点 1970/);assert.match(text(host),/节点净增 1 · 新增 1/);assert.match(text(host),/L2 节点新增（1）/);assert.match(text(host),/身份重定向 · 解除：1 次/);assert.match(text(host),/node-a.*→ node-b/);assert.match(text(host),/不等于合并已完成/);
});
test('large drilldown has explicit pagination and stale views cannot append rows',()=>{
 const value=graph();value.events=Array.from({length:101},(_,i)=>({at:1000,kind:'entity_revision',change:'updated',id:'node-'+i,revision:2,type:'host'}));
 const f=render(value),detail=walk(f.host).find(n=>n.tag==='details'&&n.children[0]?.textContent==='图谱事件明细（101）');
 const count=()=>walk(detail).filter(n=>n.tag==='li').length,button=walk(detail).find(n=>n.tag==='button');
 assert.equal(count(),50);button.click();assert.equal(count(),100);button.click();assert.equal(count(),101);assert.equal(button.hidden,true);
 const other=render(value),otherDetail=walk(other.host).find(n=>n.tag==='details'&&n.children[0]?.textContent==='图谱事件明细（101）');other.close();walk(otherDetail).find(n=>n.tag==='button').click();assert.equal(walk(otherDetail).filter(n=>n.tag==='li').length,50);
});
