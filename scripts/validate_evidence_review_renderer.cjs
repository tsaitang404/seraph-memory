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
  await app.whenReady();const isolated=session.fromPartition('evidence-review-fixture');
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
  await until("document.querySelector('dialog[open]')?.textContent.includes('模型观察：支持')");
  await click('读取准确来源原文');await until("document.querySelector('dialog[open] pre')");
  await click('准备人工批准');await until("document.querySelector('[aria-label=证据批准原因]')");
  await click('确认记录批准');await until("document.querySelector('dialog[open]')?.textContent.includes('请填写原因并明确勾选检查确认')");
  await run("document.querySelector('dialog[open] input[type=checkbox]').checked=true;document.querySelector('[aria-label=证据批准原因]').value='Synthetic reviewed source';");
  await click('确认记录批准');await until("document.querySelector('dialog[open]')?.textContent.includes('批准已记录，证据尚未追加')");
  // Reload loses the form; continuation must discover the durable original approval.
  await window.reload();await click('待审来源与证据复核');
  await until("[...document.querySelectorAll('dialog[open] article')].some(c=>c.textContent.includes("+JSON.stringify(args.source_id)+"))");
  await run(`(()=>{const card=[...document.querySelectorAll('dialog[open] article')].find(c=>c.textContent.includes(${JSON.stringify(args.source_id)}));[...card.querySelectorAll('button')].find(b=>b.textContent==='查看来源复核').click();})()`);
  await click('批准记录与续办');await click('核对这次批准');await click('继续追加这次批准');
  assert.equal(await run("document.querySelector('dialog[open] input[type=checkbox]').checked"),false);
  await run("document.querySelector('dialog[open] input[type=checkbox]').checked=true;document.querySelector('[aria-label=证据追加原因]').value='Synthetic exact source append';");
  await click('确认追加证据');await until("document.querySelector('dialog[open]')?.textContent.includes('追加回执已保存')");
  await click('重新核对当前复核');await until("document.querySelector('dialog[open]')?.textContent.includes('已加入活动支持')");
  assert.equal(await run("[...document.querySelectorAll('dialog[open] button')].some(b=>b.textContent==='准备人工批准')"),false);
  await run("new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)))");
  fs.writeFileSync(path.join(state,'review.png'),(await window.webContents.capturePage()).toPNG(),{flag:'wx'});
  clearTimeout(timeout);window.destroy();app.exit(0);
 }catch(error){clearTimeout(timeout);console.error(error.name+': '+error.message);window?.destroy();app.exit(1);}
})();
