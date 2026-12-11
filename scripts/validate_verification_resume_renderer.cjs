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
  await app.whenReady();const isolated=session.fromPartition('verification-resume-fixture');
  const fingerprint=new X509Certificate(fs.readFileSync(args.certificate)).fingerprint256;
  isolated.setCertificateVerifyProc((request,done)=>done(request.hostname==='127.0.0.1'&&new X509Certificate(request.certificate.data).fingerprint256===fingerprint?0:-2));
  isolated.webRequest.onBeforeRequest((details,done)=>done({cancel:!details.url.startsWith(args.origin+'/')}));
  window=new BrowserWindow({width:1440,height:1100,show:false,webPreferences:{offscreen:true,session:isolated,nodeIntegration:false,contextIsolation:true,sandbox:true}});
  const run=code=>window.webContents.executeJavaScript(code,true);
  const until=async code=>{const end=Date.now()+15000;while(!await run(code)){if(Date.now()>end)throw Error('BROWSER_STATE_TIMEOUT: '+code+'; '+await run("JSON.stringify({message:document.querySelector('#message')?.textContent,error:document.querySelector('#login-error')?.textContent,dialog:document.querySelector('dialog[open]')?.textContent.slice(0,1400),view:document.querySelector('#view')?.textContent.slice(0,300)})"));await new Promise(resolve=>setTimeout(resolve,30));}};
  await window.loadURL(args.origin+'/#memories');await until("!document.querySelector('#login').hidden");
  await run(`document.querySelector('[name=username]').value='admin';document.querySelector('[name=password]').value=${JSON.stringify(args.password)};document.querySelector('#login-form').requestSubmit();`);
  const click=async label=>{await until("[...document.querySelectorAll('button')].some(b=>b.textContent==="+JSON.stringify(label)+"&&!b.disabled)");await run("[...document.querySelectorAll('button')].find(b=>b.textContent==="+JSON.stringify(label)+").click()");};
  await click('查实任务与报告');
  await until("[...document.querySelectorAll('dialog[open] article')].some(c=>c.textContent.includes("+JSON.stringify(args.task_id)+"))");
  await run(`(()=>{const card=[...document.querySelectorAll('dialog[open] article')].find(c=>c.textContent.includes(${JSON.stringify(args.task_id)}));[...card.querySelectorAll('button')].find(b=>b.textContent==='查看保存报告').click();})()`);
  await until("document.querySelector('dialog[open]')?.textContent.includes('本任务尝试预算已耗尽')");
  await run(`(()=>{const card=[...document.querySelectorAll('dialog[open] article')].find(c=>c.textContent.includes(${JSON.stringify(args.task_id)}));[...card.querySelectorAll('button')].find(b=>b.textContent==='核对恢复条件').click();})()`);
  await until("[...document.querySelectorAll('dialog[open] button')].some(b=>b.textContent==='确认追加预算并恢复任务')");
  assert.ok((await run("document.querySelector('dialog[open]').textContent")).includes('保留已用 3 次，上限从 3 次增至 6 次'));
  await run("document.querySelector('[aria-label=恢复理由]').value='Reviewed local synthetic budget resumption'");
  await run("document.querySelector('[aria-label=恢复理由]').scrollIntoView({block:'center'})");
  await run("new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)))");
  fs.writeFileSync(path.join(state,'preview.png'),(await window.webContents.capturePage()).toPNG(),{flag:'wx'});
  await click('确认追加预算并恢复任务');
  await until("document.querySelector('dialog[open]')?.textContent.includes('预算追加回执已确认')");
  await click('刷新任务状态');
  await until("document.querySelector('dialog[open]')?.textContent.includes('保存状态：待领取 · 尝试 3/6')");
  assert.ok(await run("[...document.querySelectorAll('dialog[open] article')].some(c=>c.textContent.includes("+JSON.stringify('待领取 · '+args.task_id)+"))"));
  await run(`(()=>{const card=[...document.querySelectorAll('dialog[open] article')].find(c=>c.textContent.includes(${JSON.stringify(args.task_id)}));card.scrollIntoView({block:'center'});})()`);
  await run("new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)))");
  fs.writeFileSync(path.join(state,'resume.png'),(await window.webContents.capturePage()).toPNG(),{flag:'wx'});
  clearTimeout(timeout);window.destroy();app.exit(0);
 }catch(error){clearTimeout(timeout);console.error(error.name+': '+error.message);window?.destroy();app.exit(1);}
})();
