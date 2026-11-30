import test from 'node:test';
import assert from 'node:assert/strict';
import {createKnowledgeUI} from '../seraph_platform/web_assets/knowledge-ui.mjs';
function deferred(){let resolve;const promise=new Promise(done=>resolve=done);return {promise,resolve};}
function node(){return {children:[],append(...nodes){this.children.push(...nodes);},replaceChildren(...nodes){this.children=nodes;},setAttribute(){},addEventListener(){}};}
function dependencies(call){return {call,view:node(),element:()=>node(),button:()=>node(),message(){},navigate(){}};}
test('a late L2 response cannot render into a newly selected page',async()=>{
 const transport=deferred(),ui=createKnowledgeUI(dependencies(()=>transport.promise));
 const pending=ui.renderL2();ui.deactivate();
 transport.resolve(new Proxy({}, {get(target,key){if(key==='then')return undefined;throw new Error('Stale knowledge response was consumed');}}));
 await pending;
});
test('a late graph response cannot request layout or draw into another page',async()=>{
 const transport=deferred();let calls=0;const ui=createKnowledgeUI(dependencies(name=>{calls++;assert.equal(name,'knowledge_graph');return transport.promise;}));
 const pending=ui.renderGraph();ui.deactivate();transport.resolve(new Proxy({}, {get(target,key){if(key==='then')return undefined;throw new Error('Stale graph was consumed');}}));
 await pending;assert.equal(calls,1);
});
test('a late layout response does not retain a half-initialized workspace',async()=>{
 const first=deferred(),second=deferred();let views=0;
 const ui=createKnowledgeUI(dependencies(name=>name==='knowledge_graph'?Promise.resolve({nodes:[],edges:[]}):++views===1?first.promise:second.promise));
 const pending=ui.renderGraph();await Promise.resolve();ui.deactivate();first.resolve(new Proxy({}, {get(target,key){if(key==='then')return undefined;throw new Error('Stale layout was consumed');}}));await pending;
 const retry=ui.renderGraph();await Promise.resolve();assert.equal(views,2);ui.deactivate();second.resolve({revision:0,value:null});await retry;
});
import {createProcessingUI} from '../seraph_platform/web_assets/processing-ui.mjs';
for(const method of ['renderCaches','renderSkills'])test(`a late ${method} response cannot cross page or logout boundaries`,async()=>{
 const transport=deferred(),ui=createProcessingUI(dependencies(()=>transport.promise));
 const pending=ui[method]();ui.clear();transport.resolve(new Proxy({}, {get(target,key){if(key==='then')return undefined;throw Error('Stale L1 data consumed');}}));await pending;
});
