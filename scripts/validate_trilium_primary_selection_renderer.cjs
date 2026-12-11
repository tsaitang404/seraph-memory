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

  const openMapping=async()=>{
   await until(`[...document.querySelectorAll('#view article')].some(n=>[...n.querySelectorAll('p')].some(p=>p.textContent.startsWith(${JSON.stringify('笔记 '+args.note+' ·')})))`);
   await run(`[...document.querySelectorAll('#view article')].find(n=>[...n.querySelectorAll('p')].some(p=>p.textContent.startsWith(${JSON.stringify('笔记 '+args.note+' ·')}))).querySelector('button').click()`);
   await until(exists('管理主同步笔记'));
  };
  const fillEvidence=()=>run(`document.querySelector('[aria-label="复核依据的来源编号"]').value=${JSON.stringify(args.proof)};document.querySelector('[aria-label="依据修订号"]').value='1';document.querySelector('[aria-label="复核原因（请勿填写凭据）"]').value='Synthetic browser primary choice and review'`);
  const selectPrimary=async()=>{
   await click('管理主同步笔记');await click('设为主笔记：'+args.note);await until(exists('保存主笔记选择'));
   await fillEvidence();await click('保存主笔记选择');await until("document.querySelector('#message').textContent.includes('请填写依据')");
   await run(`document.querySelector('[aria-label="已确认主笔记，其他笔记保留并暂停"]').click()`);
   await click('保存主笔记选择');await until("document.querySelector('#message').textContent.includes('主笔记选择已保存')");await until(exists('管理主同步笔记'));
  };
  await window.loadURL(args.origin+'/#trilium-sync');await until("!document.querySelector('#login').hidden");
  await run(`document.querySelector('[name=username]').value='admin';document.querySelector('[name=password]').value=${JSON.stringify(args.password)};document.querySelector('#login-form').requestSubmit()`);
  await openMapping();await selectPrimary();
  await new Promise(r=>{window.webContents.once('did-finish-load',r);window.webContents.reloadIgnoringCache();});
  await openMapping();await click('管理主同步笔记');
  await until("document.querySelector('dialog[open]').textContent.includes('已记录主笔记：')");
  fs.writeFileSync(path.join(state,'choice.png'),(await window.webContents.capturePage()).toPNG(),{flag:'wx'});
  await click('取消主笔记选择');await until("document.querySelector('#message').textContent.includes('请填写取消原因')");
  await run(`document.querySelector('[aria-label="取消主笔记选择的原因"]').value='Synthetic browser cancellation';document.querySelector('[aria-label="确认取消选择，所有竞争笔记暂停"]').click()`);
  await click('取消主笔记选择');await until("document.querySelector('#message').textContent.includes('主笔记选择已取消')");await until(exists('管理主同步笔记'));
  await selectPrimary();await click('核对身份变更');await until(exists('保存复核计划（只读观察笔记）'));await fillEvidence();
  await run(`document.querySelector('[aria-label="已核对上述实体、笔记和独立依据"]').click()`);
  await click('保存复核计划（只读观察笔记）');await until(exists('发送到原笔记'));
  await run(`document.querySelector('[aria-label="确认将这次变更发送到原笔记"]').click()`);
  await click('发送到原笔记');await until("[...document.querySelectorAll('dialog[open] h3')].some(n=>n.textContent==='已有历史确认')");
  await click('核对当前同步资格');await until("[...document.querySelectorAll('dialog[open] h3')].some(n=>n.textContent==='身份条件已满足')");
  assert.equal(await run("document.querySelector('dialog[open]').textContent.includes('当前角色：主同步笔记')"),true);
  await new Promise(r=>{window.webContents.once('did-finish-load',r);window.webContents.reloadIgnoringCache();});await openMapping();
  await until("[...document.querySelectorAll('dialog[open] h3')].some(n=>n.textContent==='身份条件已满足')");
  fs.writeFileSync(path.join(state,'confirmed.png'),(await window.webContents.capturePage()).toPNG(),{flag:'wx'});
  assert.deepEqual(errors,[]);
  fs.writeFileSync(path.join(state,'report.json'),JSON.stringify({authenticated_login:true,explicit_selection:true,selection_restored_after_reload:true,explicit_cancellation:true,reselection:true,separate_identity_review:true,primary_ready_after_reload:true,real_renderer:true,production_accessed:false}),{flag:'wx'});
  clearTimeout(timeout);window.destroy();app.exit(0);
 }catch(error){clearTimeout(timeout);console.error(error.name+': '+error.message);window?.destroy();app.exit(1);}
})();
