// Real production assets and authenticated loopback HTTPS; synthetic only.
const {app,BrowserWindow,session}=require('electron');
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const {X509Certificate}=require('node:crypto');
(async()=>{
 const args=JSON.parse(fs.readFileSync(process.argv.at(-1),'utf8')),root=path.resolve(__dirname,'..'),state=fs.realpathSync(args.state);
 if(!state.startsWith(path.join(root,'artifacts')+path.sep)||(fs.statSync(state).mode&0o777)!==0o700)process.exit(2);
 app.setPath('userData',path.join(state,'browser'));app.setPath('crashDumps',path.join(state,'crashes'));app.disableHardwareAcceleration();
 let window;const timeout=setTimeout(()=>app.exit(3),45000);
 try{
  await app.whenReady();const isolated=session.fromPartition('vector-status-fixture');
  const fingerprint=new X509Certificate(fs.readFileSync(args.certificate)).fingerprint256;
  isolated.setCertificateVerifyProc((request,done)=>done(request.hostname==='127.0.0.1'&&new X509Certificate(request.certificate.data).fingerprint256===fingerprint?0:-2));
  isolated.webRequest.onBeforeRequest((details,done)=>done({cancel:!details.url.startsWith(args.origin+'/')}));
  window=new BrowserWindow({width:1440,height:1100,show:false,webPreferences:{offscreen:true,session:isolated,nodeIntegration:false,contextIsolation:true,sandbox:true}});
  const run=code=>window.webContents.executeJavaScript(code,true);
  const until=async code=>{const end=Date.now()+15000;while(!await run(code)){if(Date.now()>end)throw Error('BROWSER_STATE_TIMEOUT: '+code);await new Promise(resolve=>setTimeout(resolve,30));}};
  await window.loadURL(args.origin+'/#memories');await until("!document.querySelector('#login').hidden");
  await run(`document.querySelector('[name=username]').value='reader';document.querySelector('[name=password]').value=${JSON.stringify(args.password)};document.querySelector('#login-form').requestSubmit();`);
  const panel="document.querySelector('[aria-label=\"向量存储覆盖\"]')";
  await until(`${panel}?.textContent.includes('当前代次 2 · 2 维')`);
  const rows=()=>run(`[...${panel}.querySelectorAll('tbody tr')].map(r=>[...r.cells].map(c=>c.textContent))`);
  assert.deepEqual(await rows(),[['L2 当前版本','2','1','1'],['L3 采信记录','1','0','1']]);
  assert.ok(await run(`${panel}.textContent.includes('历史代次 2 条')`));
  assert.ok(await run(`${panel}.textContent.includes('召回仍需通过来源、审核和有效期检查')`));
  await run(`document.querySelector('[aria-label="搜索 L2 知识"]').value='no-such-fictional-content';document.querySelector('[aria-label="搜索 L2 知识"]').closest('form').requestSubmit();`);
  await until("document.querySelector('#view')?.textContent.includes('没有符合条件的知识')");
  await until(`${panel}?.textContent.includes('当前代次 2 · 2 维')`);
  assert.deepEqual(await rows(),[['L2 当前版本','2','1','1'],['L3 采信记录','1','0','1']]);
  await run(`[...${panel}.querySelectorAll('button')].find(b=>b.textContent==='刷新向量状态').click()`);
  await until(`${panel}?.querySelector('button')?.disabled===false`);
  assert.deepEqual(await rows(),[['L2 当前版本','2','1','1'],['L3 采信记录','1','0','1']]);
  await window.reload();await until(`${panel}?.textContent.includes('当前代次 2 · 2 维')`);
  assert.deepEqual(await rows(),[['L2 当前版本','2','1','1'],['L3 采信记录','1','0','1']]);
  await run("new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)))");
  fs.writeFileSync(path.join(state,'status.png'),(await window.webContents.capturePage()).toPNG(),{flag:'wx'});
  clearTimeout(timeout);window.destroy();app.exit(0);
 }catch(error){clearTimeout(timeout);console.error(error.name+': '+error.message);window?.destroy();app.exit(1);}
})();
