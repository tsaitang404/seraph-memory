import test from 'node:test';
import assert from 'node:assert/strict';
import { GatewayPrototype } from './gateway.mjs';
test('gateway simulation enforces actor grants and service availability',()=>{
  const g=new GatewayPrototype();
  assert.match(g.call('images','dsh'),/无此工具权限/);
  g.allow('images','dsh',true);assert.match(g.call('images','dsh'),/路由通过/);
  g.toggle('images');assert.match(g.call('images','dsh'),/已停用/);
  g.allow('images','hermes',false);assert.match(g.call('images','hermes'),/无此工具权限/);
  assert.equal(g.calls.length,4);
});
