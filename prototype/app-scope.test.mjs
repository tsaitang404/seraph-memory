import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import vm from 'node:vm';
import {createPluginManifestReader} from '../seraph_platform/web_assets/plugin-contributions.mjs';
import {renderRecoveryStatus} from '../seraph_platform/web_assets/recovery-ui.mjs';
import {renderGraphChanges} from '../seraph_platform/web_assets/observability-graph-ui.mjs';
import {renderSourceLineage} from '../seraph_platform/web_assets/observability-lineage-ui.mjs';
import {renderOperations} from '../seraph_platform/web_assets/observability-operations-ui.mjs';
import {renderRecallObservations} from '../seraph_platform/web_assets/recall-observations-ui.mjs';
import {createScopeSession,savedScope,saveScope} from '../seraph_platform/web_assets/scope-session.mjs';
class Node {
 constructor(tag='div',text){this.tagName=tag.toUpperCase();this.textContent=text??'';this.children=[];this.listeners={};this.dataset={};this.classList={add(){},toggle(){},contains(){return false;}};this.value='';}
 setAttribute(name,value){this[name]=value;}
 focus(){}
 append(...items){for(const item of items){item.parent=this;this.children.push(item);}}
 replaceChildren(...items){this.children=[];this.append(...items);}
 remove(){if(this.parent)this.parent.children=this.parent.children.filter(n=>n!==this);}
 addEventListener(type,fn){this.listeners[type]=fn;}
 querySelector(selector){return this.children.find(n=>selector==='[data-page="plugins"]'?n.dataset.page==='plugins':selector.includes('data-plugin-page=')?n.dataset.pluginPage===selector.split('"')[1]:false);}
 insertBefore(item,other){item.parent=this;this.children.splice(this.children.indexOf(other),0,item);}
}
const walk=n=>[n,...n.children.flatMap(walk)];
const flush=()=>new Promise(setImmediate);
async function until(predicate){for(let i=0;i<30&&!predicate();i++)await flush();assert.ok(predicate(),'application did not reach the expected state');}
function harness({saved=null,empty=false,deferA=false,blockedStorage=false,reverseList=false,recoveryA=false,denyRecoveryA=false,denySourceA=false,recoveryError=null,deferRecovery=false,deferPluginsA=false,overview=false,deferObservationA=false}={}){
 const elements=new Map(),get=selector=>{if(!elements.has(selector))elements.set(selector,new Node());return elements.get(selector);};
 const nav=get('nav');for(const page of ['overview','profiles','caches','memories','graph','skills','documents','plugins']){const n=new Node('button');n.dataset.page=page;nav.append(n);}
 const storage=new Map(saved?[['seraph.selected-scope/fixture',saved]]:[]),bindings=[],sent=[];let resolveA,resolveRecovery,resolvePlugins,resolveObservation,pluginDeferredIssued=false,observationDeferredIssued=false;
 const window={addEventListener(){},scrollTo(){}};Object.defineProperty(window,'sessionStorage',{get(){if(blockedStorage)throw Error('blocked');return {getItem:k=>storage.get(k),setItem:(k,v)=>storage.set(k,v)};}});
 function factory(type){return deps=>{const binding={type,deps,manifests:null};bindings.push(binding);return {clear(){binding.manifests=null;},deactivate(){},setPluginManifests(items){binding.manifests=structuredClone(items);},async renderCaches(){const value=await deps.call('memory_cache_list');for(const row of value.items)deps.view.append(new Node('p',row.name));},async render(){},async renderSkills(){}};};}
 const globals={matchMedia:()=>({matches:false,addEventListener(){}}),document:{body:new Node('body'),addEventListener(){},querySelector:get,querySelectorAll:selector=>selector==='[data-page]'?walk(nav).filter(n=>n.dataset.page):walk(nav).filter(n=>n.dataset.pluginPage),createElement:(tag)=>new Node(tag)},window,location:{hash:overview?'#overview':'#caches'},crypto:{randomUUID:()=> 'fixture-operation'},createScopeSession,savedScope,saveScope,renderRecoveryStatus,renderGraphChanges,renderSourceLineage,renderOperations,renderRecallObservations,createPluginManifestReader,
  fetch:async(path,options={})=>{const body=options.body?JSON.parse(options.body):undefined;sent.push({path,body});let value;
   if(path==='/api/session')value={username:'fixture',scope_ids:['a','b'],csrf:'synthetic-csrf'};
   else if(path==='/api/scopes')value={username:'fixture',items:empty?[]:(reverseList?[{id:'b',name:'空间 B'},{id:'a',name:'空间 A',recovery_required:recoveryA}]:[{id:'a',name:'空间 A',recovery_required:recoveryA},{id:'b',name:'空间 B'}])};
   else if(path.startsWith('/api/observability?')){
    const selected=new URLSearchParams(path.split('?')[1]).get('scope');
    value={available_instances:[selected+'-instance'],summary:{l1_files:1,source_change_events:0,distinct_l2_candidates:0,extraction_jobs:0,extraction_claim_candidates:0},promotion:{value:null,numerator:0,denominator:0,as_of:1000,items:[]},current_review:null,source_changes:[],files:[],extraction_jobs:[],projections:{summary:{documents:1,delivery_attempts:0,synced:0,failed:0,pending:0,conflict_documents:0},events:[]}};
    const filters=new URLSearchParams(path.split('?')[1]);
    const hasSamples=!filters.has('instance')||filters.has('start');
    value.operations={unavailable:[],native_mcp:hasSamples?{calls:1,actors:1,unattributed_calls:0,
      error_rate:{value:0,numerator:0,denominator:1},latency:{samples:1,p50_ms:0,p95_ms:0},tools:[],tool_count:0}:null};
    if(selected==='a'&&deferObservationA&&!observationDeferredIssued){observationDeferredIssued=true;value=await new Promise(resolve=>resolveObservation=resolve);}
   }else if(path==='/api/call'){if(denySourceA&&body.name==='memory_cache_list'&&body.arguments.scope_id==='a')return {ok:false,status:400,json:async()=>({error:'SOURCE_USE_BLOCKED'})};if(denyRecoveryA&&body.name==='memory_cache_list'&&body.arguments.scope_id==='a')return {ok:false,status:400,json:async()=>({error:'SCOPE_RECOVERY_REQUIRED'})};
    if(body.name==='forgetting_recovery_status'){
     if(recoveryError)return {ok:false,status:403,json:async()=>({error:recoveryError})};
     const status={state:'armed',revision:1,frozen_revision:1,manifest_digest:'a'.repeat(64),history:[],current_check:{source_stop_count:2,ready_for_local_unfreeze:false,blockers:['MISSING_STOP_JOURNALS'],missing_request_ids:['fictional-missing-log'],conflicting_request_ids:[],unaccounted_current_request_ids:[],incomplete_current_coverage:[]}};
     value=deferRecovery?await new Promise(resolve=>resolveRecovery=resolve):{result:status};
    }
    else if(body.name==='plugin_list'&&body.arguments.scope_id==='a'&&deferPluginsA&&!pluginDeferredIssued){pluginDeferredIssued=true;value=await new Promise(resolve=>resolvePlugins=resolve);}
    else if(body.name==='memory_cache_list'&&body.arguments.scope_id==='a'&&deferA)value=await new Promise(resolve=>resolveA=resolve);
    else value={result:body.name==='plugin_list'?{items:body.arguments.scope_id==='a'?[{manifest:{contributions:['settings.gateway']}}]:[]}:{items:[{name:'cache:'+body.arguments.scope_id}]}};
   }else if(path==='/auth/logout')value={ok:true};else throw Error('Unexpected request '+path);
   return {ok:!value?.__status,status:value?.__status??200,json:async()=>structuredClone(value?.__status?value.body:value)};
  }};
 for(const [name,type] of Object.entries({createTriliumSyncUI:'trilium-sync',createKnowledgeUI:'knowledge',createProcessingUI:'processing',createSettingsUI:'settings',createProfilesUI:'profiles',createPluginsUI:'plugins',createGatewayUI:'gateway',createGitPublicationsUI:'git'}))globals[name]=factory(type);
 const source=readFileSync(new URL('../seraph_platform/web_assets/app.js',import.meta.url),'utf8').replace(/^import .*;\n/gm,'');vm.runInNewContext(source,globals,{filename:'app.js'});
 return {get,nav,sent,storage,bindings,hasObservationDeferred:()=>!!resolveObservation,resolveObservation:value=>resolveObservation(value),hasPluginDeferred:()=>!!resolvePlugins,resolvePlugins:value=>resolvePlugins(value),currentManifests:()=>bindings.filter(v=>v.type==='knowledge').at(-1)?.manifests,resolveA:value=>resolveA(value),hasDeferred:()=>!!resolveA,hasRecoveryDeferred:()=>!!resolveRecovery,resolveRecovery:value=>resolveRecovery(value),current:type=>bindings.filter(v=>v.type===type).at(-1)?.deps,async select(id){const select=get('#scope-selector');select.value=id;select.listeners.change({currentTarget:select});await flush();}};
}
test('overview uses only fenced observability counts across instance and period changes',async()=>{
 const h=harness({overview:true});await until(()=>walk(h.get('#view')).some(n=>n.textContent==='可见 L1 文件'));
 assert.equal(h.sent.some(r=>r.path==='/api/overview'),false);
 assert.equal(walk(h.get('#view')).some(n=>n.textContent==='后台任务'),false);
 const displays=text=>walk(h.get('#view')).some(n=>n.textContent===text);
 assert.ok(displays('0.0%（0/1）'));
 const picker=()=>walk(h.get('#view')).find(n=>n['aria-label']==='记忆变化实例筛选');picker().value='a-instance';picker().listeners.change();
 await until(()=>h.sent.some(r=>r.path.includes('&instance=a-instance')));
 await until(()=>displays('所选范围暂无数据。'));
 assert.equal(displays('0.0%（0/1）'),false);
 const period=walk(h.get('#view')).find(n=>n['aria-label']==='观测时间范围');period.value='7';period.listeners.change();
 await until(()=>h.sent.some(r=>r.path.includes('&instance=a-instance&start=')));
 await until(()=>displays('0.0%（0/1）'));
 assert.equal(h.sent.some(r=>r.path==='/api/overview'),false);
});
test('late denied observation cannot log out a newly selected scope',async()=>{
 const h=harness({overview:true,deferObservationA:true});await until(h.hasObservationDeferred);
 await h.select('b');await until(()=>walk(h.get('#view')).some(n=>n.textContent==='可见 L1 文件'));
 h.resolveObservation({__status:401,body:{error:'LOGIN_REQUIRED'}});await flush();
 assert.equal(h.get('#app').hidden,false);assert.equal(h.get('#scope-selector').value,'b');
 assert.equal(walk(h.get('#view')).some(n=>n.textContent==='可见 L1 文件'),true);
});
test('actual app wiring replaces scoped controllers, old buttons and plugin navigation',async()=>{const h=harness();await until(()=>h.get('#scope-selector').value==='a'&&h.current('processing')&&h.nav.children.some(n=>n.dataset.pluginPage));const old=h.current('processing');const oldButton=old.button('stale action',()=>old.call('plugin_configure',{}));await h.select('b');await until(()=>h.get('#view').children.some(n=>n.textContent==='cache:b'));const count=h.sent.length;await oldButton.listeners.click();await assert.rejects(old.call('plugin_configure',{}));await assert.rejects(old.request('/api/upstream-oauth/begin',{}));assert.equal(h.sent.length,count);assert.equal(h.nav.children.some(n=>n.dataset.pluginPage),false);assert.equal(h.storage.get('seraph.selected-scope/fixture'),'b');assert.equal(h.sent.filter(v=>v.body?.name==='memory_cache_list').at(-1).body.arguments.scope_id,'b');});
test('late first-space render cannot redraw or log out the selected second space',async()=>{const h=harness({deferA:true});await until(h.hasDeferred);await h.select('b');await until(()=>h.get('#view').children.some(n=>n.textContent==='cache:b'));h.resolveA({result:{items:[{name:'old-a-should-not-return'}]}});await flush();assert.equal(h.get('#scope-selector').value,'b');assert.equal(h.get('#app').hidden,false);assert.equal(h.get('#message').textContent,'');assert.equal(h.get('#view').children.some(n=>n.textContent==='old-a-should-not-return'),false);});
test('refresh preference selects a permitted space and blocked storage falls back safely',async()=>{const saved=harness({saved:'b'});await until(()=>saved.get('#view').children.some(n=>n.textContent==='cache:b'));assert.equal(saved.sent.some(v=>v.body?.arguments?.scope_id==='a'),false);const blocked=harness({blockedStorage:true});await until(()=>blocked.get('#view').children.some(n=>n.textContent==='cache:a'));assert.equal(blocked.get('#app').hidden,false);});
test('no readable spaces displays an empty state without making scoped calls',async()=>{const h=harness({empty:true});await until(()=>h.get('#message').textContent.includes('没有可访问'));assert.equal(h.get('#scope-selector').disabled,true);assert.equal(h.sent.some(v=>v.path==='/api/call'),false);});

test('late unauthorized reply from a discarded space cannot log out the current space',async()=>{const h=harness({deferA:true});await until(h.hasDeferred);await h.select('b');await until(()=>h.get('#view').children.some(n=>n.textContent==='cache:b'));h.resolveA({__status:401,body:{error:'LOGIN_REQUIRED'}});await flush();assert.equal(h.get('#app').hidden,false);assert.equal(h.get('#login').hidden,true);assert.equal(h.get('#scope-selector').value,'b');assert.equal(h.get('#view').children.some(n=>n.textContent==='cache:b'),true);});

test('new display sorting preserves the previous account default when no preference exists',async()=>{const h=harness({reverseList:true});await until(()=>h.get('#view').children.some(n=>n.textContent==='cache:a'));assert.equal(h.get('#scope-selector').value,'a');assert.equal(h.get('#scope-selector').children[0].value,'b');});

test('recovery-pinned space remains authenticated and does not request content or plugin data',async()=>{const h=harness({recoveryA:true});await until(()=>h.get('#view').children.some(n=>walk(n).some(v=>v.textContent==='恢复核对中')));assert.equal(h.get('#app').hidden,false);assert.equal(h.get('#login').hidden,true);assert.deepEqual(h.sent.filter(v=>v.path==='/api/call').map(v=>v.body.name),['forgetting_recovery_status']);assert.equal(h.get('#scope-selector').value,'a');await h.select('b');await until(()=>h.get('#view').children.some(n=>n.textContent==='cache:b'));});
test('new recovery denial after session loading pauses the space instead of logging out',async()=>{const h=harness({denyRecoveryA:true});await until(()=>h.get('#view').children.some(n=>walk(n).some(v=>v.textContent==='恢复核对中')));assert.equal(h.get('#app').hidden,false);assert.equal(h.get('#login').hidden,true);assert.equal(h.sent.filter(v=>v.path==='/api/call'&&v.body.name==='memory_cache_list').length,1);assert.equal(h.sent.some(v=>v.path==='/api/call'&&v.body.name==='plugin_list'),false);});

test('stopped content during initial rendering does not invalidate a successful login',async()=>{const h=harness({denySourceA:true});await until(()=>h.get('#message').textContent.includes('已停止使用'));assert.equal(h.get('#app').hidden,false);assert.equal(h.get('#login').hidden,true);await h.select('b');await until(()=>h.get('#view').children.some(n=>n.textContent==='cache:b'));});

test('recovery details are maintenance metadata only and do not end the authenticated session on denial',async()=>{const h=harness({recoveryA:true,recoveryError:'FORBIDDEN'});await until(()=>walk(h.get('#view')).some(n=>n.textContent.includes('仅供有维护权限')));assert.equal(h.get('#app').hidden,false);assert.equal(h.get('#login').hidden,true);assert.deepEqual(h.sent.filter(v=>v.path==='/api/call').map(v=>v.body.name),['forgetting_recovery_status']);});
test('late recovery response cannot replace another scope or send follow-up content requests',async()=>{const h=harness({recoveryA:true,deferRecovery:true});await until(h.hasRecoveryDeferred);await h.select('b');await until(()=>h.get('#view').children.some(n=>n.textContent==='cache:b'));const before=h.sent.length;h.resolveRecovery({result:{state:'released'}});await flush();assert.equal(h.sent.length,before);assert.equal(h.get('#scope-selector').value,'b');assert.equal(walk(h.get('#view')).some(n=>n.textContent.includes('闸门已有释放')),false);});
test('recovery diagnostics show pinned missing records without requesting their bodies',async()=>{const h=harness({recoveryA:true});await until(()=>walk(h.get('#view')).some(n=>n.textContent==='fictional-missing-log'));assert.ok(walk(h.get('#view')).some(n=>n.textContent==='缺失日志（1）'));assert.equal(h.sent.some(v=>['source_get','forgetting_stop_journal_export','scope_maintenance_configure','forgetting_stop_replay_apply'].includes(v.body?.name)),false);});
test('an old scope plugin list cannot inject navigation or graph contributions into the new scope',async()=>{const h=harness({deferPluginsA:true});await until(h.hasPluginDeferred);const old=h.current('plugins');await h.select('b');await until(()=>h.currentManifests()!==null);h.resolvePlugins({result:{items:[{manifest:{contributions:['settings.trilium','graph.toolbar']}}]}});await flush();assert.deepEqual(h.currentManifests(),[]);assert.equal(h.nav.children.some(n=>n.dataset.pluginPage==='trilium-sync'),false);const count=h.sent.length;await assert.rejects(old.call('plugin_list'),{name:'ScopeChangedError'});assert.equal(h.sent.length,count);});
test('a newer same-scope plugin read wins without an older completion removing or restoring entries',async()=>{const h=harness({deferPluginsA:true});await until(h.hasPluginDeferred);await h.current('plugins').call('plugin_list');await until(()=>h.currentManifests()!==null);const current=structuredClone(h.currentManifests());h.resolvePlugins({result:{items:[{manifest:{contributions:['settings.trilium','graph.toolbar']}}]}});await flush();assert.deepEqual(h.currentManifests(),current);assert.equal(h.nav.children.some(n=>n.dataset.pluginPage==='trilium-sync'),false);assert.equal(h.get('#message').textContent,'');});
