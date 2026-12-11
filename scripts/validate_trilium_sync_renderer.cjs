// Production-page flow in an isolated, authenticated loopback HTTPS session.
const {app,BrowserWindow,session}=require('electron');
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const {X509Certificate}=require('node:crypto');
(async()=>{
 const args=JSON.parse(fs.readFileSync(process.argv.at(-1),'utf8')),root=path.resolve(__dirname,'..'),state=fs.realpathSync(args.state);
 if(!state.startsWith(path.join(root,'artifacts')+path.sep)||(fs.statSync(state).mode&0o777)!==0o700||fs.statSync(state).uid!==process.getuid())process.exit(2);
 app.setPath('userData',path.join(state,'browser'));app.setPath('crashDumps',path.join(state,'crashes'));app.disableHardwareAcceleration();
 let window;const errors=[],timeout=setTimeout(()=>app.exit(3),45000);
 try{
  await app.whenReady();const isolated=session.fromPartition('trilium-sync-fixture');
  const fingerprint=new X509Certificate(fs.readFileSync(args.certificate)).fingerprint256;
  isolated.setCertificateVerifyProc((request,done)=>done(request.hostname==='127.0.0.1'&&new X509Certificate(request.certificate.data).fingerprint256===fingerprint?0:-2));
  isolated.webRequest.onBeforeRequest((details,done)=>done({cancel:!details.url.startsWith(args.origin+'/')}));
  window=new BrowserWindow({width:1440,height:1100,show:false,webPreferences:{offscreen:true,session:isolated,nodeIntegration:false,contextIsolation:true,sandbox:true}});
  window.webContents.on('console-message',event=>{if(event.level==='error')errors.push('RENDERER_CONSOLE_ERROR');});
  const run=code=>window.webContents.executeJavaScript(code,true);
  const until=async code=>{const end=Date.now()+15000;while(!await run(code)){if(Date.now()>end)throw Error('BROWSER_STATE_TIMEOUT: '+code+'; '+await run("document.querySelector('#message').textContent"));await new Promise(r=>setTimeout(r,25));}};
  const exists=label=>`[...document.querySelectorAll('button')].some(b=>!b.disabled&&b.textContent===${JSON.stringify(label)})`;
  const click=async label=>{await until(exists(label));return run(`[...document.querySelectorAll('button')].filter(b=>b.textContent===${JSON.stringify(label)}).at(-1).click()`);};
  await window.loadURL(args.origin+'/#graph');await until("!document.querySelector('#login').hidden");
  await run(`document.querySelector('[name=username]').value='admin';document.querySelector('[name=password]').value=${JSON.stringify(args.password)};document.querySelector('#login-form').requestSubmit()`);
  await until("!!document.querySelector('[data-plugin-command=trilium-sync]')");
  assert.equal(await run("document.querySelectorAll('[data-plugin-command=trilium-sync]').length"),1);
  const initialNodes=await run("[...document.querySelectorAll('.kg-node')].map(n=>n.dataset.id).sort()");
  await run("window.__previousGraphAction=document.querySelector('[data-plugin-command=trilium-sync]')");
  await new Promise(r=>setTimeout(r,100));
  fs.writeFileSync(path.join(state,'toolbar.png'),(await window.webContents.capturePage()).toPNG(),{flag:'wx'});
  await run("document.querySelector('[data-plugin-command=trilium-sync]').click()");
  await until(exists('同步状态与复核'));
  await until("!!document.querySelector('[data-plugin-page=trilium-sync]')");
  await click('同步状态与复核');await until(exists('管理逐笔记暂停'));
  for(const [submit,result] of [['确认暂停同步','当前已暂停'],['确认解除单独暂停','当前未设置单独暂停']]){
   await click('管理逐笔记暂停');await until(exists(submit));
   await run(`document.querySelector('[aria-label="暂停状态变更原因（请勿填写凭据）"]').value='Synthetic browser note pause';document.querySelector('[aria-label="确认只改变这篇既有笔记的暂停状态"]').checked=true`);
   await click(submit);await until(`document.querySelector('dialog[open]')?.textContent.includes(${JSON.stringify(result)})`);
   await click('返回同步状态');await until(exists('管理逐笔记暂停'));
  }
  await click('核对身份变更');await until(exists('保存复核计划（只读观察笔记）'));
  await click('选择已有依据');
  const proofButton=`[...document.querySelectorAll('dialog[open] button')].find(b=>b.textContent==='采用此依据'&&b.parentElement.querySelector('p')?.textContent.startsWith(${JSON.stringify(args.proof+' · ')}))`;
  for(let page=0;!await run(`!!(${proofButton})`);page++){
   if(page>=20)throw Error('SYNTHETIC_PROOF_NOT_LISTED');
   await until(`!!(${proofButton})||[...document.querySelectorAll('button')].some(b=>b.textContent==='加载更多依据'&&!b.hidden&&!b.disabled)`);
   if(!await run(`!!(${proofButton})`))await click('加载更多依据');
  }
  await run(`(${proofButton}).parentElement.querySelectorAll('button')[0].click()`);
  await until(`(${proofButton})?.parentElement.querySelector('pre')?.textContent.includes('Synthetic manual same-host identity decision')`);
  assert.equal(await run(`document.querySelector('[aria-label="复核依据的来源编号"]').value`),'');
  await run(`(${proofButton}).click()`);
  assert.equal(await run(`document.querySelector('[aria-label="复核依据的来源编号"]').value`),args.proof);
  await run(`document.querySelector('[aria-label="复核原因（请勿填写凭据）"]').value='Synthetic browser identity review';`);
  await click('保存复核计划（只读观察笔记）');
  await until("document.querySelector('#message').textContent.includes('请填写依据')");
  await run("document.querySelector('[aria-label=\"已核对上述实体、笔记和独立依据\"]').click()");
  await click('保存复核计划（只读观察笔记）');await until(exists('发送到原笔记'));
  await click('发送到原笔记');await until("document.querySelector('#message').textContent.includes('请先确认发送范围')");
  await run("document.querySelector('[aria-label=\"确认将这次变更发送到原笔记\"]').click()");
  await click('发送到原笔记');await until("[...document.querySelectorAll('dialog[open] h3')].some(n=>n.textContent==='已有历史确认')");
  await click('核对当前同步资格');await until("[...document.querySelectorAll('dialog[open] h3')].some(n=>n.textContent==='身份条件已满足')");
  assert.equal(await run("document.querySelectorAll('dialog[open]').length"),1);
  await new Promise(r=>setTimeout(r,100));
  fs.writeFileSync(path.join(state,'sync.png'),(await window.webContents.capturePage()).toPNG(),{flag:'wx'});
  await click('关闭');await run("document.querySelector('[data-page=caches]').click()");
  await until("location.hash==='#caches'&&document.querySelector('#title').textContent==='L1 记忆缓存'");
  await run("window.__previousGraphAction.click()");
  assert.equal(await run("location.hash"),'#caches');
  await run("location.hash='#trilium-sync'");await until(exists('同步状态与复核'));
  await new Promise(r=>{window.webContents.once('did-finish-load',r);window.webContents.reloadIgnoringCache();});
  await until(exists('同步状态与复核'));await click('同步状态与复核');
  await until("[...document.querySelectorAll('dialog[open] h3')].some(n=>n.textContent==='身份条件已满足')");
  // Disable the same existing plugin through its ordinary reviewed UI. Keep
  // every grant and destination unchanged, and retain all graph knowledge.
  await click('关闭');await run("document.querySelector('[data-page=plugins]').click()");
  await until("[...document.querySelectorAll('#view article')].some(n=>n.querySelector('h2')?.textContent==='Trilium 同步')");
  await run("[...document.querySelectorAll('#view article')].find(n=>n.querySelector('h2')?.textContent==='Trilium 同步').querySelectorAll('button').forEach(b=>{if(b.textContent==='配置与授权')b.click()})");
  await until("!!document.querySelector('[aria-label=\"审核后启用插件\"]')");
  assert.equal(await run("document.querySelector('[aria-label=\"审核后启用插件\"]').checked"),true);
  await run("document.querySelector('[aria-label=\"审核后启用插件\"]').click();document.querySelector('[aria-label=\"插件变更原因\"]').value='Synthetic disable without grant changes'");
  await click('检查插件变更');await until(exists('确认并保存插件审核'));await click('确认并保存插件审核');
  await until("document.querySelector('#message').textContent.includes('插件审核已保存')");
  await run("document.querySelector('[data-page=graph]').click()");await until("!!document.querySelector('#knowledge-graph')");
  assert.equal(await run("document.querySelectorAll('[data-plugin-command=trilium-sync]').length"),0);
  assert.deepEqual(await run("[...document.querySelectorAll('.kg-node')].map(n=>n.dataset.id).sort()"),initialNodes);
  assert.deepEqual(errors,[]);
  fs.writeFileSync(path.join(state,'report.json'),JSON.stringify({authenticated_login:true,plugin_navigation:true,graph_contribution_navigation:true,detached_graph_action_inert:true,disabled_plugin_entry_removed:true,existing_graph_preserved:true,review_checkbox_required:true,send_checkbox_required:true,confirmed_original_mapping:true,admission_restored_after_reload:true,real_renderer:true,production_accessed:false}),{flag:'wx'});
  clearTimeout(timeout);window.destroy();app.exit(0);
 }catch(error){clearTimeout(timeout);console.error(error.name+': '+error.message);window?.destroy();app.exit(1);}
})();
