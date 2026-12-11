// Authenticated production UI, synthetic loopback server, no external requests.
const {app,BrowserWindow,session}=require('electron');
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const {X509Certificate}=require('node:crypto');
(async()=>{
 const args=JSON.parse(fs.readFileSync(process.argv.at(-1),'utf8')),root=path.resolve(__dirname,'..'),state=fs.realpathSync(args.state);
 if(!state.startsWith(path.join(root,'artifacts')+path.sep)||(fs.statSync(state).mode&0o777)!==0o700||fs.statSync(state).uid!==process.getuid())process.exit(2);
 app.setPath('userData',path.join(state,'browser'));app.setPath('crashDumps',path.join(state,'crashes'));app.disableHardwareAcceleration();
 let window;const timeout=setTimeout(()=>app.exit(3),65000);
 try{
  await app.whenReady();const isolated=session.fromPartition('entity-alias-fixture'),fingerprint=new X509Certificate(fs.readFileSync(args.certificate)).fingerprint256;
  isolated.setCertificateVerifyProc((r,done)=>done(r.hostname==='127.0.0.1'&&new X509Certificate(r.certificate.data).fingerprint256===fingerprint?0:-2));
  isolated.webRequest.onBeforeRequest((r,done)=>done({cancel:!r.url.startsWith(args.origin+'/')}));
  window=new BrowserWindow({width:1440,height:1100,show:false,webPreferences:{offscreen:true,session:isolated,nodeIntegration:false,contextIsolation:true,sandbox:true}});
  let stage='initial page';
  const run=async code=>{try{return await window.webContents.executeJavaScript(code,true);}catch(error){const state=await window.webContents.executeJavaScript("JSON.stringify({route:location.hash,dialog:document.querySelector('dialog[open]')?.textContent?.slice(0,1000),message:document.querySelector('#message')?.textContent})");throw Error('Renderer check failed at '+stage+'; '+state);}};
  const until=async code=>{const end=Date.now()+16000;while(!await run(code)){if(Date.now()>end)throw Error('BROWSER_STATE_TIMEOUT: '+code+'; '+await run("JSON.stringify({message:document.querySelector('#message')?.textContent,dialog:document.querySelector('dialog[open]')?.textContent?.slice(0,1600)})"));await new Promise(r=>setTimeout(r,25));}};
  const exists=label=>`[...document.querySelectorAll('button')].some(b=>!b.disabled&&!b.hidden&&b.textContent===${JSON.stringify(label)})`;
  const click=async label=>{stage='click '+label;await until(exists(label));await run(`[...document.querySelectorAll('button')].filter(b=>!b.disabled&&!b.hidden&&b.textContent===${JSON.stringify(label)}).at(-1).click()`);};
  const contains=s=>`document.querySelector('dialog[open]')?.textContent.includes(${JSON.stringify(s)})`;
  const set=async(label,value)=>{stage='set '+label;await until(`[...document.querySelectorAll('dialog[open] input,dialog[open] textarea,dialog[open] select')].some(n=>n.getAttribute('aria-label')===${JSON.stringify(label)})`);return run(`{const n=[...document.querySelectorAll('dialog[open] input,dialog[open] textarea,dialog[open] select')].find(n=>n.getAttribute('aria-label')===${JSON.stringify(label)});n.value=${JSON.stringify(value)};n.dispatchEvent(new Event('input',{bubbles:true}));}`);};
  const check=async label=>{stage='check '+label;await until(`[...document.querySelectorAll('dialog[open] input')].some(n=>n.getAttribute('aria-label')===${JSON.stringify(label)})`);return run(`[...document.querySelectorAll('dialog[open] input')].find(n=>n.getAttribute('aria-label')===${JSON.stringify(label)}).checked=true`);};
  await window.loadURL(args.origin+'/#memories');await until("!document.querySelector('#login').hidden");
  await run(`document.querySelector('[name=username]').value='admin';document.querySelector('[name=password]').value=${JSON.stringify(args.password)};document.querySelector('#login-form').requestSubmit()`);
  await until("document.querySelector('#app')?.hidden===false");await click('解除实体别名');await click(args.rootLabel||'root');
  await until(`!!document.querySelector('dialog[open] [aria-label=${JSON.stringify('别名处置 '+args.alias)}]')`);
  await set('别名处置 '+args.alias,'release_alias');await check('保留全部已有知识的原解释、评分和 L3 记录');
  if(args.mode.startsWith('mapped')){
   assert.equal(await run(contains('关联笔记 · 2 篇')),true);
   assert.equal(await run(`[...document.querySelectorAll('dialog[open] input')].find(n=>n.getAttribute('aria-label')==='保留全部关联笔记的原绑定和内容，并暂停同步（撤销后仍暂停）').checked`),false);
   await click('检查别名分组');await until("document.querySelector('#message')?.textContent.includes('请确认保留并暂停全部关联笔记')");
   await check('保留全部关联笔记的原绑定和内容，并暂停同步（撤销后仍暂停）');
  }
  await click('检查别名分组');
  await until(exists('核对独立审核依据'));await set('独立身份审核来源编号',args.proof);await click('核对独立审核依据');await click('继续确认解除别名');
  await until(exists('确认解除别名'));await new Promise(r=>setTimeout(r,120));fs.writeFileSync(path.join(state,'plan.png'),(await window.webContents.capturePage()).toPNG());
  if(args.mode.startsWith('empty'))assert.equal(await run(contains('完整盘点未发现需要改变解释的知识版本')),true);
  await set('解除别名原因（请勿填写凭据）','Synthetic complete alias partition');await check('已核对全部分组及历史知识保留范围');await click('确认解除别名');
  if(['lost','empty-lost','mapped-lost'].includes(args.mode)){await click('读取本次操作回执');}
  await until(contains('已解除 1 条别名'));assert.equal(await run("document.querySelectorAll('dialog[open] img,dialog[open] script').length"),0);
  if(['normal','empty','mapped'].includes(args.mode)){
   await run("document.querySelector('dialog[open]').close()");await new Promise(r=>{window.webContents.once('did-finish-load',r);window.webContents.reloadIgnoringCache();});
   await until("document.querySelector('#app')?.hidden===false");await click('别名拆分记录');await click('查看这次别名操作');await until(contains('已解除 1 条别名'));
  }
  if(args.mode.startsWith('mapped'))assert.equal(await run(contains('本次保留 2 篇')),true);
  await click('核对别名撤销条件');
  if(['stale','mapped-resumed'].includes(args.mode)){await until(contains(args.mode==='stale'?'旧撤销不能覆盖后续工作':'暂停状态已有变化'));assert.equal(await run(exists('确认恢复原别名关系')),false);}
  else{await until(exists('确认恢复原别名关系'));if(args.mode.startsWith('mapped'))assert.equal(await run(contains('保留 2 篇笔记的暂停')),true);await set('恢复原别名关系的原因','Synthetic original topology restoration');await check('确认恢复完整原始别名关系');await click('确认恢复原别名关系');await until(contains('已恢复 1 条原直接关系'));}
  await run("document.querySelector('dialog[open]').close()");
  await new Promise(r=>{window.webContents.once('did-finish-load',r);window.webContents.reloadIgnoringCache();});
  await until("document.querySelector('#app')?.hidden===false");await click('别名拆分记录');await until(contains('解除别名'));
  if(!['stale','mapped-resumed'].includes(args.mode))await until(contains('恢复原别名关系'));
  await run("document.querySelector('dialog[open]').close();location.hash='#entities'");await until(exists('解除此实体的别名'));
  fs.writeFileSync(path.join(state,'report.json'),JSON.stringify({real_authenticated_renderer:true,history_restored_after_reload:true,entity_entrypoint:true,read_only_recovery_without_resend:['lost','empty-lost','mapped-lost'].includes(args.mode),mapped_notes_disclosed:args.mode.startsWith('mapped'),later_change_blocks_undo:['stale','mapped-resumed'].includes(args.mode)}));
 }catch(error){process.stderr.write(String(error.stack||error)+'\n');clearTimeout(timeout);app.exit(1);return;}
 finally{if(window&&!window.isDestroyed())window.destroy();}
 clearTimeout(timeout);app.exit(0);
})().catch(()=>app.exit(2));
