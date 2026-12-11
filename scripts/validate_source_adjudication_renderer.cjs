// Real production page, synthetic data, loopback HTTPS only.
const {app,BrowserWindow,session}=require('electron');
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const {X509Certificate}=require('node:crypto');
(async()=>{
 const args=JSON.parse(fs.readFileSync(process.argv.at(-1),'utf8')),root=path.resolve(__dirname,'..'),state=fs.realpathSync(args.state);
 if(!state.startsWith(path.join(root,'artifacts')+path.sep)||(fs.statSync(state).mode&0o777)!==0o700)process.exit(2);
 app.setPath('userData',path.join(state,'browser'));app.setPath('crashDumps',path.join(state,'crashes'));app.disableHardwareAcceleration();
 let window;const timeout=setTimeout(()=>app.exit(3),45000);
 try{
  await app.whenReady();const isolated=session.fromPartition('source-adjudication-fixture');
  const fingerprint=new X509Certificate(fs.readFileSync(args.certificate)).fingerprint256;
  isolated.setCertificateVerifyProc((request,done)=>done(request.hostname==='127.0.0.1'&&new X509Certificate(request.certificate.data).fingerprint256===fingerprint?0:-2));
  isolated.webRequest.onBeforeRequest((details,done)=>done({cancel:!details.url.startsWith(args.origin+'/')}));
  window=new BrowserWindow({width:1440,height:1100,show:false,webPreferences:{offscreen:true,session:isolated,nodeIntegration:false,contextIsolation:true,sandbox:true}});
  const run=code=>window.webContents.executeJavaScript(code,true);
  const until=async code=>{const end=Date.now()+15000;while(!await run(code)){if(Date.now()>end)throw Error('BROWSER_STATE_TIMEOUT: '+code+'; '+await run("JSON.stringify({message:document.querySelector('#message')?.textContent,error:document.querySelector('#login-error')?.textContent,view:document.querySelector('#view')?.textContent.slice(0,300)})"));await new Promise(resolve=>setTimeout(resolve,30));}};
  await window.loadURL(args.origin+'/#memories');await until("!document.querySelector('#login').hidden");
  await run(`document.querySelector('[name=username]').value='admin';document.querySelector('[name=password]').value=${JSON.stringify(args.password)};document.querySelector('#login-form').requestSubmit();`);
  const click=async label=>{await until("[...document.querySelectorAll('button')].some(b=>b.textContent==="+JSON.stringify(label)+"&&!b.disabled)");await run("[...document.querySelectorAll('button')].find(b=>b.textContent==="+JSON.stringify(label)+").click()");};
  await click('待审来源与证据复核');
  await until("[...document.querySelectorAll('dialog[open] article')].some(c=>c.textContent.includes("+JSON.stringify(args.source_id)+"))");
  await run(`(()=>{const card=[...document.querySelectorAll('dialog[open] article')].find(c=>c.textContent.includes(${JSON.stringify(args.source_id)}));[...card.querySelectorAll('button')].find(b=>b.textContent==='查看来源复核').click();})()`);
  await until("document.querySelector('dialog[open]')?.textContent.includes('模型观察：反驳')");
  await click('查看 Agent 来源复核');await until("document.querySelector('dialog[open]')?.textContent.includes('Agent 判断：反驳')");
  const visible=await run("document.querySelector('dialog[open]').textContent");
  for(const text of ['独立观察','不覆盖原模型观察','不批准证据','The host state is ready.'])assert.ok(visible.includes(text),text);
  assert.equal(await run("[...document.querySelectorAll('dialog[open] button')].some(b=>b.textContent==='准备人工批准')"),false);
  await click('查看独立裁决');await until("!!document.querySelector('[aria-label=来源独立裁决结论]')");
  await run("document.querySelector('[aria-label=来源裁决原因]').scrollIntoView({block:'center'});new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)))");
  fs.writeFileSync(path.join(state,'source-decision-form.png'),(await window.webContents.capturePage()).toPNG(),{flag:'wx'});
  await click('确认记录来源裁决');await until("document.querySelector('dialog[open]')?.textContent.includes('请填写原因、必要的准确引文并明确勾选确认')");
  await run("document.querySelector('[aria-label=来源独立裁决结论]').value='supports';document.querySelector('[aria-label=裁决引用的准确原文]').value='The host state is ready.';document.querySelector('[aria-label=来源裁决原因]').value='Synthetic independent owner decision';document.querySelector('dialog[open] input[type=checkbox]').checked=true;");
  await click('确认记录来源裁决');await until("document.querySelector('dialog[open]')?.textContent.includes('已保存的独立裁决')");
  if(args.lifecycle){
   await click('撤回或重新评估');await until("!!document.querySelector('[aria-label=裁决撤回原因]')");
   assert.equal(await run("document.querySelector('dialog[open] input[type=checkbox]').checked"),false);
   await run("document.querySelector('[aria-label=裁决撤回原因]').value='Synthetic cancellation from authenticated UI';document.querySelector('dialog[open] input[type=checkbox]').checked=true;");
   await click('确认撤回未消费裁决');await until("document.querySelector('dialog[open]')?.textContent.includes('裁决已撤回')");
   const reopen=async()=>{
    const loaded=new Promise(resolve=>window.webContents.once('did-finish-load',resolve));window.webContents.reload();await loaded;await click('待审来源与证据复核');
    await until("[...document.querySelectorAll('dialog[open] article')].some(c=>c.textContent.includes("+JSON.stringify(args.source_id)+"))");
    await run(`(()=>{const card=[...document.querySelectorAll('dialog[open] article')].find(c=>c.textContent.includes(${JSON.stringify(args.source_id)}));[...card.querySelectorAll('button')].find(b=>b.textContent==='查看来源复核').click();})()`);
    await click('来源复核历史');await until("document.querySelector('dialog[open]')?.textContent.includes('当前历史读取完成')");
   };
   await reopen();await click('核对这次来源裁决');await click('撤回或重新评估');await until("document.querySelector('dialog[open]')?.textContent.includes('裁决已撤回')");
   await click('预览重新评估');await until("!!document.querySelector('[aria-label=重新评估原因]')");
   assert.equal(await run("document.querySelector('dialog[open] input[type=checkbox]').checked"),false);
   await run("document.querySelector('[aria-label=重新评估原因]').value='Synthetic explicit fresh round from UI';document.querySelector('dialog[open] input[type=checkbox]').checked=true;");
   await click('确认请求新一轮评估');await until("document.querySelector('dialog[open]')?.textContent.includes('新任务当前已排队')");
   assert.equal((await run("document.querySelector('dialog[open]').textContent")).includes('正在核对新任务'),false);
   await run("new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)))");
   fs.writeFileSync(path.join(state,'source-lifecycle-request.png'),(await window.webContents.capturePage()).toPNG(),{flag:'wx'});
   await reopen();assert.ok((await run("document.querySelector('dialog[open]').textContent")).includes('共 2 次来源复核'));
   await click('核对这次来源裁决');await click('撤回或重新评估');await click('预览重新评估');await until("document.querySelector('dialog[open]')?.textContent.includes('已有后续轮次')");
   assert.equal(await run("[...document.querySelectorAll('dialog[open] button')].some(b=>b.textContent==='确认请求新一轮评估')"),false);
   await run("new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)))");
   fs.writeFileSync(path.join(state,'source-lifecycle-history.png'),(await window.webContents.capturePage()).toPNG(),{flag:'wx'});
   clearTimeout(timeout);window.destroy();app.exit(0);return;
  }
  await click('按裁决准备批准');await until("!!document.querySelector('[aria-label=证据批准原因]')");
  assert.equal(await run("document.querySelector('dialog[open] input[type=checkbox]').checked"),false);
  await run("document.querySelector('dialog[open] input[type=checkbox]').checked=true;document.querySelector('[aria-label=证据批准原因]').value='Synthetic explicit source approval';");
  await click('确认记录批准');await until("!!document.querySelector('[aria-label=证据追加原因]')");
  assert.equal(await run("document.querySelector('dialog[open] input[type=checkbox]').checked"),false);
  await run("document.querySelector('dialog[open] input[type=checkbox]').checked=true;document.querySelector('[aria-label=证据追加原因]').value='Synthetic decided source append';");
  await click('确认追加证据');await until("document.querySelector('dialog[open]')?.textContent.includes('追加回执已保存')");
  await click('重新核对当前复核');await until("document.querySelector('dialog[open]')?.textContent.includes('已加入活动支持')");
  if(args.compensation){
   await click('来源复核历史');await click('核对这次来源裁决');await click('撤回或重新评估');await click('预览补偿撤回');await until("!!document.querySelector('[aria-label=补偿撤回原因]')");
   const preview=await run("document.querySelector('dialog[open]').textContent");for(const text of ['补偿撤回影响预览','当前版本','受影响评分需要重新核实','物理历史保留'])assert.ok(preview.includes(text),text);
   assert.equal(await run("[...document.querySelectorAll('dialog[open] button')].some(b=>b.textContent==='查看这个知识版本')"),true);
   assert.equal(await run("document.querySelector('dialog[open] input[type=checkbox]').checked"),false);
   await run("document.querySelector('[aria-label=补偿撤回原因]').scrollIntoView({block:'center'});new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)))");
   fs.writeFileSync(path.join(state,'source-compensation-preview.png'),(await window.webContents.capturePage()).toPNG(),{flag:'wx'});
   await click('确认补偿撤回');await until("document.querySelector('dialog[open]')?.textContent.includes('请填写原因并明确确认全部影响')");
   await run("document.querySelector('[aria-label=补偿撤回原因]').value='Synthetic explicit complete compensation from UI';document.querySelector('dialog[open] input[type=checkbox]').checked=true;");
   await click('确认补偿撤回');await until("document.querySelector('dialog[open]')?.textContent.includes('补偿撤回回执已保存')");
   const loaded=new Promise(resolve=>window.webContents.once('did-finish-load',resolve));window.webContents.reload();await loaded;await click('待审来源与证据复核');
   await until("[...document.querySelectorAll('dialog[open] article')].some(c=>c.textContent.includes("+JSON.stringify(args.source_id)+"))");
   await run(`(()=>{const card=[...document.querySelectorAll('dialog[open] article')].find(c=>c.textContent.includes(${JSON.stringify(args.source_id)}));[...card.querySelectorAll('button')].find(b=>b.textContent==='查看来源复核').click();})()`);
   await click('来源复核历史');await click('核对这次来源裁决');await click('撤回或重新评估');await click('查看补偿回执');await until("document.querySelector('dialog[open]')?.textContent.includes('已保存的补偿回执')");
   assert.ok((await run("document.querySelector('dialog[open]').textContent")).includes('当前评分、接受状态和任务尚未重新核对'));
   assert.equal(await run("[...document.querySelectorAll('dialog[open] button')].some(b=>b.textContent==='确认补偿撤回')"),false);
   await run("new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)))");
   fs.writeFileSync(path.join(state,'source-compensation-recovered.png'),(await window.webContents.capturePage()).toPNG(),{flag:'wx'});
   clearTimeout(timeout);window.destroy();app.exit(0);return;
  }
  await run("new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)))");
  fs.writeFileSync(path.join(state,'source-decision.png'),(await window.webContents.capturePage()).toPNG(),{flag:'wx'});
  clearTimeout(timeout);window.destroy();app.exit(0);
 }catch(error){clearTimeout(timeout);console.error(error.name+': '+error.message);window?.destroy();app.exit(1);}
})();
