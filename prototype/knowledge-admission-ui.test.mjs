import test from 'node:test';
import assert from 'node:assert/strict';
import {describeEndpointDependencies as describe} from '../seraph_platform/web_assets/knowledge-admission-ui.mjs';
const context={id:'synthetic',revision:3};
const valid=()=>({schema:'seraph.endpoint-review-dependencies/1',assertion_id:'synthetic',assertion_revision:3,metadata_only:true,applicable:true,required_revisions:[2],inactive_revisions:[],bindings_checked:1,input_digest:'a'.repeat(64)});
test('inherited inactive approval is blocked while historical decisions remain records',()=>{
 const value={...valid(),applicable:false,inactive_revisions:[2]};const result=describe(value,context);
 assert.equal(result.kind,'blocked');assert.match(result.text,/第 3 版依赖的第 2 版/);assert.match(result.text,/历史分数和采信记录保留/);
});
test('positive dependency check and no binding never claim overall verification',()=>{
 const active=describe(valid(),context);assert.equal(active.kind,'clear');assert.match(active.text,/仅本项依赖检查通过/);
 const empty=describe({...valid(),required_revisions:[],bindings_checked:0},context);assert.equal(empty.kind,'none');assert.match(empty.text,/不代表知识已经核实/);
});
test('missing and protected metadata remain unknown',()=>{
 for(const value of [null,undefined])assert.equal(describe(value,context).kind,'unknown');
 assert.equal(describe(valid(),{...context,protectedContent:true}).kind,'unknown');
});
test('malformed or mismatched metadata cannot become a positive check',()=>{
 for(const change of [{schema:'other'},{assertion_id:'other'},{assertion_revision:2},{metadata_only:false},{bindings_checked:2},{required_revisions:[2,2]},
  {required_revisions:[4]},{required_revisions:[1]},{inactive_revisions:[3]},{inactive_revisions:[2]},{applicable:false},{input_digest:'secret-untrusted-value'},
  {required_revisions:null},{inactive_revisions:null},{applicable:'true'}]){
  const result=describe({...valid(),...change},context);assert.equal(result.kind,'unknown',JSON.stringify(change));assert.doesNotMatch(result.text,/secret-untrusted-value/);
 }
});
