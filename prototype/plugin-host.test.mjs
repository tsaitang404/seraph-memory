import test from 'node:test';
import assert from 'node:assert/strict';
import { PluginHost } from './plugin-host.mjs';
import { MemoryWorkbench } from './workbench.mjs';
const manifest={apiVersion:1,id:'example',name:'Example',version:'1.0.0',capabilities:['example.read'],contributions:[{slot:'navigation',id:'page',route:'example',label:'Example'}]};
test('registry rejects duplicate identity, incompatible API and reserved route',()=>{
  const h=new PluginHost({reservedRoutes:['graph']});h.register({manifest});assert.throws(()=>h.register({manifest}));assert.throws(()=>h.register({manifest:{...manifest,id:'other',apiVersion:2}}));assert.throws(()=>h.register({manifest:{...manifest,id:'other',contributions:[{slot:'navigation',id:'x',route:'graph',label:'x'}]}}));
});
test('grants gate activation; lifecycle revokes commands, pages and contributions',()=>{
  const h=new PluginHost();h.register({manifest,activate(ctx){ctx.registerCommand('example.read','example.read',()=>42);ctx.registerPage('example',()=>'<p>Example</p>');}});
  assert.throws(()=>h.start('example'));h.start('example',['example.read']);assert.equal(h.invoke('example.read'),42);assert.equal(h.contributions('navigation').length,1);assert.match(h.renderPage('example'),/Example/);
  h.stop('example');assert.throws(()=>h.invoke('example.read'));assert.throws(()=>h.renderPage('example'));assert.equal(h.contributions('navigation').length,0);
  h.start('example',['example.read']);assert.equal(h.invoke('example.read'),42);
});
test('activation failure rolls back registrations and does not expose error contents',()=>{
  const h=new PluginHost();h.register({manifest,activate(ctx){ctx.registerCommand('example.read','example.read',()=>42);throw new Error('private error detail');}});
  assert.throws(()=>h.start('example',['example.read']),e=>!e.message.includes('private error detail'));assert.equal(h.commands.size,0);assert.equal(h.get('example').state,'error');
});
test('gateway is optional and its stop does not mutate memory data',()=>{
  const p=new MemoryWorkbench(),before=structuredClone(p.state.memories);assert.equal(p.pluginHost.contributions('navigation')[0].route,'gateway');p.pluginHost.stop('mcp-gateway');assert.equal(p.pluginHost.contributions('navigation').length,0);assert.throws(()=>p.pluginHost.invoke('mcp-gateway.call',{id:'notes',actor:'hermes'}));assert.deepEqual(p.state.memories,before);
});
