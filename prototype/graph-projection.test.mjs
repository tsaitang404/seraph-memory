import test from 'node:test';
import assert from 'node:assert/strict';
import {graphView} from './shared/graph-view.mjs';
import {GraphWorkspace} from './shared/graph-scope.mjs';
import {describeEndpointDependencies} from '../seraph_platform/web_assets/knowledge-admission-ui.mjs';
const esc=value=>String(value).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;');
function render(self=false){
 const nodes=[{id:'a',name:'Canonical',type:'host',tags:[],alias_entity_ids:['old<host>']},{id:'b',name:'Service',type:'service',tags:[]}];
 const edges=[{id:'edge',subject:'a',target:self?'a':'b',predicate:'uses',text:'Original relationship',status:'confirmed',endpoint_projection:'canonical-id/1',original_subject:'old<host>',original_target:'b',canonical_self_relation:self}];
 return graphView({graph:()=>edges,graphEntities:()=>nodes},null,{esc,heading:()=>'',button:()=>'',badge:esc,filter:'',offset:0,workspace:new GraphWorkspace()});
}
test('canonical graph labels projection and original acceptance without raw HTML',()=>{
 const html=render();assert.match(html,/uses · 原 ID 投影/);assert.match(html,/原版本已接受/);assert.match(html,/关联 1 个原 ID/);
 assert.match(html,/old&lt;host&gt;/);assert.doesNotMatch(html,/old<host>/);
});
test('canonical self relations have visible review labels',()=>{assert.match(render(true),/uses · 自指待核实/);});

test('revision-bound edges and separately retained identities have visible labels',()=>{
 const nodes=[{id:'old',name:'Old <host>',type:'host',tags:[],has_revision_bound_references:true,current_canonical_id:'new'},
  {id:'new',name:'Current',type:'host',tags:[]}];
 const edges=[{id:'pinned',subject:'old',target:'new',predicate:'uses',text:'Immutable relationship',status:'confirmed',endpoint_projection:'revision-bound/1'}];
 const html=graphView({graph:()=>edges,graphEntities:()=>nodes},null,{esc,heading:()=>'',button:()=>'',badge:esc,filter:'',offset:0,workspace:new GraphWorkspace()});
 assert.match(html,/uses · 历史解释/);assert.match(html,/保留历史身份/);assert.match(html,/host · 历史身份/);
 assert.match(html,/原版本已接受/);assert.doesNotMatch(html,/Old <host>|原端点 undefined| · 已证实/);
});

test('renderer uses alias layout without persisting a canonical position or transferring tags',()=>{
 const workspace=new GraphWorkspace();workspace.savePosition('old',300,320);
 const nodes=[{id:'root',name:'Root',type:'host',tags:[],alias_entity_ids:['old']}];
 const html=graphView({graph:()=>[],graphEntities:()=>nodes},null,{esc,heading:()=>'',button:()=>'',badge:esc,filter:'',offset:0,workspace});
 assert.match(html,/translate\(300,320\)/);assert.equal(workspace.positions.has('root'),false);assert.deepEqual(workspace.positions.get('old'),{x:300,y:320});
});

test('graph warns about inactive or malformed exact-version dependencies without claiming confirmation',()=>{
 const nodes=[{id:'a',name:'Host',type:'host',tags:[]},{id:'b',name:'Service',type:'service',tags:[]}];
 const dependency={schema:'seraph.endpoint-review-dependencies/1',assertion_id:'claim',assertion_revision:3,metadata_only:true,
  applicable:false,bindings_checked:1,required_revisions:[2],inactive_revisions:[2],input_digest:'a'.repeat(64)};
 for(const [value,label,kind] of [[dependency,'审核依据已失效','blocked'],[{...dependency,assertion_revision:2},'审核状态无法核实','unknown'],[undefined,'当前审核依据未提供','unknown']]){
  const edge={id:'claim:3',assertion_id:'claim',revision:3,subject:'a',target:'b',predicate:'uses',text:'Synthetic relationship',status:'confirmed',endpoint_dependencies:value};
  const html=graphView({graph:()=>[edge],graphEntities:()=>nodes},null,{esc,heading:()=>'',button:()=>'',badge:esc,filter:'',offset:0,workspace:new GraphWorkspace(),
   edgeAdmission:e=>describeEndpointDependencies(e.endpoint_dependencies,{id:e.assertion_id,revision:e.revision})});
  assert.match(html,new RegExp('kg-edge-admission-label[^>]*>'+label));assert.match(html,new RegExp('kg-admission-'+kind));assert.doesNotMatch(html,/已证实/);
  assert.match(html,/data-id="claim:3"/);
 }
});
