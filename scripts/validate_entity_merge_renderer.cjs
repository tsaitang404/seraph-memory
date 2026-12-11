// Production-page flow in an isolated, authenticated loopback HTTPS session.
const {app,BrowserWindow,session}=require('electron');
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const {X509Certificate}=require('node:crypto');
(async()=>{
 const args=JSON.parse(fs.readFileSync(process.argv.at(-1),'utf8')),root=path.resolve(__dirname,'..'),state=fs.realpathSync(args.state);
 if(!state.startsWith(path.join(root,'artifacts')+path.sep)||(fs.statSync(state).mode&0o777)!==0o700||fs.statSync(state).uid!==process.getuid())process.exit(2);
 app.setPath('userData',path.join(state,'browser'));app.setPath('crashDumps',path.join(state,'crashes'));app.disableHardwareAcceleration();
 let window;const errors=[],timeout=setTimeout(()=>app.exit(3),60000);
 try{
  await app.whenReady();const isolated=session.fromPartition('entity-merge-fixture');
  const fingerprint=new X509Certificate(fs.readFileSync(args.certificate)).fingerprint256;
  isolated.setCertificateVerifyProc((request,done)=>done(request.hostname==='127.0.0.1'&&new X509Certificate(request.certificate.data).fingerprint256===fingerprint?0:-2));
  isolated.webRequest.onBeforeRequest((details,done)=>done({cancel:!details.url.startsWith(args.origin+'/')}));
  window=new BrowserWindow({width:1440,height:1100,show:false,webPreferences:{offscreen:true,session:isolated,nodeIntegration:false,contextIsolation:true,sandbox:true}});
  window.webContents.on('render-process-gone',()=>errors.push('RENDER_PROCESS_GONE'));
  const run=code=>window.webContents.executeJavaScript(code,true);
  const until=async code=>{const end=Date.now()+15000;while(!await run(code)){if(Date.now()>end)throw Error('BROWSER_STATE_TIMEOUT: '+code+'; '+await run("JSON.stringify({message:document.querySelector('#message').textContent,dialog:document.querySelector('dialog[open]')?.textContent?.slice(0,2200)})"));await new Promise(r=>setTimeout(r,25));}};
  const exists=label=>`[...document.querySelectorAll('button')].some(b=>!b.disabled&&b.textContent===${JSON.stringify(label)})`;
  const click=async label=>{await until(exists(label));return run(`[...document.querySelectorAll('button')].filter(b=>b.textContent===${JSON.stringify(label)}).at(-1).click()`);};

  const dialogText=()=>run("document.querySelector('dialog[open]')?.textContent||''");
  const reload=()=>new Promise(r=>{window.webContents.once('did-finish-load',r);window.webContents.reloadIgnoringCache();});
  const choose=async(id,label)=>run(`[...document.querySelectorAll('dialog[open] article')].find(n=>[...n.querySelectorAll('p')].some(p=>p.textContent===${JSON.stringify(id)})).querySelectorAll('button')[${label==='source'?0:1}].click()`);
  await window.loadURL(args.origin+'/#memories');await until("!document.querySelector('#login').hidden");
  await run(`document.querySelector('[name=username]').value='admin';document.querySelector('[name=password]').value=${JSON.stringify(args.password)};document.querySelector('#login-form').requestSubmit()`);
  await until(exists('实体合并'));
  await run("window.__mergeErrors=[];window.addEventListener('error',e=>{if(e.target===window)window.__mergeErrors.push('SCRIPT_ERROR');});window.addEventListener('unhandledrejection',()=>window.__mergeErrors.push('UNHANDLED_REJECTION'));");
  await click('实体合并');await until("document.querySelectorAll('dialog[open] article').length>=2");
  await choose(args.source,'source');await choose(args.target,'target');await click('读取合并影响');
  await until(exists('保留全部笔记并重新检查'));assert.equal((await dialogText()).includes('竞争笔记'),true);
  await click('保留全部笔记并重新检查');await until(exists('确认合并实体'));
  if(args.identityFacts)assert.equal((await dialogText()).includes('保留 1 条身份声明，保持原登记关系'),true);
  assert.equal((await dialogText()).includes('host-note'),true);assert.equal((await dialogText()).includes('zz-target-note'),true);
  await click('确认合并实体');await until("document.querySelector('#message').textContent.includes('请先读取独立依据')");
  await run(`document.querySelector('[aria-label="已有合并依据编号"]').value=${JSON.stringify(args.proof)};document.querySelector('[aria-label="依据版本"]').value='1'`);
  await click('读取依据原文与核实状态');await until("document.querySelector('dialog[open]').textContent.includes('这是已核实的独立来源')");
  assert.equal(await run("document.querySelectorAll('dialog[open] img,dialog[open] script').length"),0);assert.equal(await run('Boolean(window.__unsafeMerge)'),false);
  await run(`document.querySelector('[aria-label="合并原因（请勿填写凭据）"]').value='Synthetic browser same-host decision';document.querySelector('[aria-label="已核对方向、依据和笔记保留范围，确认是同一真实对象"]').click()`);
  fs.writeFileSync(path.join(state,'plan.png'),(await window.webContents.capturePage()).toPNG(),{flag:'wx'});
  await click('确认合并实体');
  if(args.mode==='lost'){await until(exists('只读核对原操作'));assert.equal((await dialogText()).includes('提交结果尚未核实'),true);await click('只读核对原操作');}
  await until("[...document.querySelectorAll('dialog[open] h3')].some(n=>n.textContent==='合并历史回执')");
  await click('核对当前实体身份');await until(`document.querySelector('dialog[open]').textContent.includes(${JSON.stringify('当前观察：'+args.source+' → '+args.target)})`);
  assert.deepEqual(await run('window.__mergeErrors'),[]);
  await reload();await until(exists('合并与撤销记录'));await click('合并与撤销记录');await until(exists('查看操作记录'));await click('查看操作记录');await until(exists('检查撤销条件'));
  await click('检查撤销条件');
  if(args.mode==='stale'){
   await until(exists('重新检查撤销条件'));assert.equal(await run(`[...document.querySelectorAll('dialog[open] button')].some(b=>b.textContent==='确认撤销合并')`),false);
   assert.equal((await dialogText()).includes('资料已有变化'),true);
  }else{
   await until(exists('确认撤销合并'));await click('确认撤销合并');await until("document.querySelector('#message').textContent.includes('请填写撤销原因')");
   await run(`document.querySelector('[aria-label="撤销合并原因（请勿填写凭据）"]').value='Synthetic browser reviewed compensation';document.querySelector('[aria-label="已核对后续变更，确认追加撤销修订"]').click()`);
   await click('确认撤销合并');await until("[...document.querySelectorAll('dialog[open] h3')].some(n=>n.textContent==='撤销历史回执')");
   await click('核对当前实体身份');await until(`document.querySelector('dialog[open]').textContent.includes(${JSON.stringify('当前观察：'+args.source+' → '+args.source)})`);
   await reload();await until(exists('合并与撤销记录'));await click('合并与撤销记录');await until("document.querySelectorAll('dialog[open] article').length===2");
  }
  fs.writeFileSync(path.join(state,'history.png'),(await window.webContents.capturePage()).toPNG(),{flag:'wx'});
  assert.deepEqual(errors,[]);
  fs.writeFileSync(path.join(state,'report.json'),JSON.stringify({real_authenticated_renderer:true,registration_equivalence_visible:args.identityFacts===true,explicit_preserve_competing_notes:true,independent_source_observed:true,explicit_confirmation:true,history_restored_after_reload:true,later_correction_blocks_undo:args.mode==='stale',read_only_recovery_without_resend:args.mode==='lost',production_accessed:false}),{flag:'wx'});
  clearTimeout(timeout);window.destroy();app.exit(0);
 }catch(error){clearTimeout(timeout);console.error(error.name+': '+error.message);window?.destroy();app.exit(1);}
})();
