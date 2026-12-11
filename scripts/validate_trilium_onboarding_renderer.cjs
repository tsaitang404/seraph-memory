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
  let errorLevel=null;
  window.webContents.on('console-message',(event,...legacy)=>{
   const level=event.level??legacy[0],message=typeof event.message==='string'?event.message:legacy[1];
   if(message==='SERAPH_CONSOLE_ERROR_PROBE'){errorLevel=level;errors.push('PROBE');return;}
   if(level==='error'||level===3||errorLevel!==null&&level===errorLevel)errors.push(/status of 500/.test(message||'')?'EXPECTED_HTTP_500':'RENDERER_CONSOLE_ERROR');
  });
  const run=code=>window.webContents.executeJavaScript(code,true);
  const until=async code=>{const end=Date.now()+15000;while(!await run(code)){if(Date.now()>end)throw Error('BROWSER_STATE_TIMEOUT: '+code+'; '+await run("document.querySelector('#message').textContent"));await new Promise(r=>setTimeout(r,25));}};
  const exists=label=>`[...document.querySelectorAll('button')].some(b=>!b.disabled&&b.textContent===${JSON.stringify(label)})`;
  const click=async label=>{await until(exists(label));return run(`[...document.querySelectorAll('button')].filter(b=>b.textContent===${JSON.stringify(label)}).at(-1).click()`);};

  const start=async()=>{await click('接入已有笔记');await click('检查并接入：Service');await until(exists('准备接入计划（只读检查）'));};
  const fill=async()=>run(`document.querySelector('[aria-label="接入原因（请勿填写凭据）"]').value='Synthetic exact existing note onboarding';document.querySelector('[aria-label="确认将这篇现有笔记接入对应实体"]').click()`);
  const prepare=async()=>{await start();await click('准备接入计划（只读检查）');await until("document.querySelector('#message').textContent.includes('请填写接入原因')");await fill();await click('准备接入计划（只读检查）');await until(exists('发送到这篇现有笔记'));};
  const ready=async()=>{await until("[...document.querySelectorAll('dialog[open] h3')].some(n=>n.textContent==='身份条件已满足')");};
  await window.loadURL(args.origin+'/#trilium-sync');await until("!document.querySelector('#login').hidden");
  await run("console.error('SERAPH_CONSOLE_ERROR_PROBE')");await new Promise(r=>setTimeout(r,50));assert.notEqual(errorLevel,null);assert.deepEqual(errors,['PROBE']);errors.length=0;
  await run(`document.querySelector('[name=username]').value='admin';document.querySelector('[name=password]').value=${JSON.stringify(args.password)};document.querySelector('#login-form').requestSubmit()`);
  await until(exists('接入已有笔记'));
  if(args.mode==='managed'){
   await start();await fill();await click('已有同步内容，检查后直接绑定');await ready();
  }else{
   await prepare();await click('查看保存前后的完整内容');
   await until("[...document.querySelectorAll('dialog[open] pre')].some(n=>n.textContent.includes('原始'))");
   assert.equal(await run("document.querySelectorAll('dialog[open] img,dialog[open] script').length"),0);
   assert.equal(await run("window.__noteInjected===undefined"),true);
   fs.writeFileSync(path.join(state,'plan.png'),(await window.webContents.capturePage()).toPNG(),{flag:'wx'});
   await new Promise(r=>{window.webContents.once('did-finish-load',r);window.webContents.reloadIgnoringCache();});
   await until(exists('接入已有笔记'));await click('接入已有笔记');await click('复用已有接入计划');await until(exists('发送到这篇现有笔记'));
   if(args.mode==='adopt'){
    await click('取消未发送的接入计划');await until("document.querySelector('#message').textContent.includes('请填写取消原因')");
    await run(`document.querySelector('[aria-label="取消接入计划的原因"]').value='Synthetic cancelled before any delivery';document.querySelector('[aria-label="确认取消未发送的接入计划"]').click()`);
    await click('取消未发送的接入计划');await until("[...document.querySelectorAll('dialog[open] h3')].some(n=>n.textContent==='接入计划已取消')");await click('关闭');await prepare();
   }
   await click('发送到这篇现有笔记');await until("document.querySelector('#message').textContent.includes('请先确认保留原文')");
   await run(`document.querySelector('[aria-label="确认保留完整原文并写入同步内容"]').click()`);await click('发送到这篇现有笔记');
   if(args.mode==='unknown'){
    await until(exists('重新观察接入结果'));
    assert.equal(await run("[...document.querySelectorAll('dialog[open] button')].some(n=>n.textContent==='发送到这篇现有笔记'||n.textContent==='取消未发送的接入计划')"),false);
    await click('重新观察接入结果');
   }
   await until(exists('查看接入后的同步状态'));await click('查看接入后的同步状态');await ready();
  }
  await new Promise(r=>{window.webContents.once('did-finish-load',r);window.webContents.reloadIgnoringCache();});
  await click('同步状态与复核');await ready();
  fs.writeFileSync(path.join(state,'ready.png'),(await window.webContents.capturePage()).toPNG(),{flag:'wx'});
  // An expected transport error in the crash scenario must not become a new write.
  if(args.mode==='unknown'){assert.ok(errors.length<=1&&errors.every(value=>value==='EXPECTED_HTTP_500'));}else assert.deepEqual(errors,[]);
  fs.writeFileSync(path.join(state,'report.json'),JSON.stringify({authenticated_login:true,existing_note_only:true,mode:args.mode,archive_inert:true,ready_after_reload:true,real_renderer:true,production_accessed:false}),{flag:'wx'});
  clearTimeout(timeout);window.destroy();app.exit(0);
 }catch(error){clearTimeout(timeout);console.error(error.name+': '+error.message);window?.destroy();app.exit(1);}
})();
