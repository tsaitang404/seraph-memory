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
  await app.whenReady();const isolated=session.fromPartition('promotion-fixture');
  const fingerprint=new X509Certificate(fs.readFileSync(args.certificate)).fingerprint256;
  isolated.setCertificateVerifyProc((request,done)=>done(request.hostname==='127.0.0.1'&&new X509Certificate(request.certificate.data).fingerprint256===fingerprint?0:-2));
  isolated.webRequest.onBeforeRequest((details,done)=>done({cancel:!details.url.startsWith(args.origin+'/')}));
  window=new BrowserWindow({width:1440,height:1100,show:false,webPreferences:{offscreen:true,session:isolated,nodeIntegration:false,contextIsolation:true,sandbox:true}});
  const run=code=>window.webContents.executeJavaScript(code,true);
  const until=async code=>{const end=Date.now()+15000;while(!await run(code)){if(Date.now()>end)throw Error('BROWSER_STATE_TIMEOUT: '+code+'; '+await run("JSON.stringify({message:document.querySelector('#message')?.textContent,error:document.querySelector('#login-error')?.textContent,view:document.querySelector('#view')?.textContent.slice(0,300)})"));await new Promise(resolve=>setTimeout(resolve,30));}};
  await window.loadURL(args.origin+'/#memories');await until("!document.querySelector('#login').hidden");
  await run(`document.querySelector('[name=username]').value='admin';document.querySelector('[name=password]').value=${JSON.stringify(args.password)};document.querySelector('#login-form').requestSubmit();`);
  await until("[...document.querySelectorAll('#view tr')].some(r=>r.textContent.includes("+JSON.stringify(args.quote)+"))");
  await run(`(()=>{const row=[...document.querySelectorAll('#view tr')].find(r=>r.textContent.includes(${JSON.stringify(args.quote)}));[...row.querySelectorAll('button')].find(b=>b.textContent==='详情与证据').click();})()`);
  await until("[...document.querySelectorAll('dialog[open] button')].some(b=>b.textContent==='查看当前晋升依据')");
  assert.equal(await run("document.querySelector('dialog[open] .promotion-evidence')===null"),true);
  await run("[...document.querySelectorAll('dialog[open] button')].find(b=>b.textContent==='查看当前晋升依据').click()");
  await until("document.querySelector('dialog[open] .promotion-evidence')?.textContent.includes('2 个独立组')");
  await run("document.querySelectorAll('.promotion-evidence details').forEach(e=>e.open=true);document.querySelector('.promotion-evidence').scrollIntoView({block:'center'})");
  const visible=await run("document.querySelector('dialog[open] .promotion-evidence').textContent");
  for(const label of ['人工关联（决定 1）','2 个独立组','不代表已经采信','原文第','旧摘要没有因此成为独立原始证据'])assert.ok(visible.includes(label),label);
  assert.ok(await run("document.querySelector('#connection').textContent.includes('已认证')"));
  await run("new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)))");
  fs.writeFileSync(path.join(state,'promotion.png'),(await window.webContents.capturePage()).toPNG(),{flag:'wx'});
  clearTimeout(timeout);window.destroy();app.exit(0);
 }catch(error){clearTimeout(timeout);console.error(error.name+': '+error.message);window?.destroy();app.exit(1);}
})();
