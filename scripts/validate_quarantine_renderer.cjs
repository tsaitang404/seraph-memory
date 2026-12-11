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
  await app.whenReady();const isolated=session.fromPartition('quarantine-fixture');
  const fingerprint=new X509Certificate(fs.readFileSync(args.certificate)).fingerprint256;
  isolated.setCertificateVerifyProc((request,done)=>done(request.hostname==='127.0.0.1'&&new X509Certificate(request.certificate.data).fingerprint256===fingerprint?0:-2));
  isolated.webRequest.onBeforeRequest((details,done)=>done({cancel:!details.url.startsWith(args.origin+'/')}));
  window=new BrowserWindow({width:1440,height:1100,show:false,webPreferences:{offscreen:true,session:isolated,nodeIntegration:false,contextIsolation:true,sandbox:true}});
  window.webContents.on('render-process-gone',()=>errors.push('RENDER_PROCESS_GONE'));
  const run=code=>window.webContents.executeJavaScript(code,true);
  const until=async code=>{const end=Date.now()+15000;while(!await run(code)){if(Date.now()>end)throw Error('BROWSER_STATE_TIMEOUT: '+code+'; '+await run("JSON.stringify({message:document.querySelector('#message').textContent,dialog:document.querySelector('dialog[open]')?.textContent?.slice(0,2200)})"));await new Promise(r=>setTimeout(r,25));}};
  const exists=label=>`[...document.querySelectorAll('button')].some(b=>!b.disabled&&b.textContent===${JSON.stringify(label)})`;
  const click=async label=>{await until(exists(label));return run(`[...document.querySelectorAll('button')].filter(b=>b.textContent===${JSON.stringify(label)}).at(-1).click()`);};

  const reload=()=>new Promise(r=>{window.webContents.once('did-finish-load',r);window.webContents.reloadIgnoringCache();});
  const has=label=>`[...document.querySelectorAll('dialog[open] button')].some(b=>!b.disabled&&b.textContent===${JSON.stringify(label)})`;
  await window.loadURL(args.origin+'/#memories');await until("!document.querySelector('#login').hidden");
  await run(`document.querySelector('[name=username]').value='admin';document.querySelector('[name=password]').value=${JSON.stringify(args.password)};document.querySelector('#login-form').requestSubmit()`);
  await click('迁移身份审核');await until(exists('查看原记录并审核'));await click('查看原记录并审核');await until(has('查看完整原始导入证据'));
  assert.equal(await run(`[...document.querySelectorAll('dialog[open] button')].some(b=>b.textContent==='保存本条身份审核')`),false);
  await run("window.__reviewErrors=[];window.addEventListener('error',e=>{if(e.target===window)window.__reviewErrors.push('SCRIPT_ERROR');});window.addEventListener('unhandledrejection',()=>window.__reviewErrors.push('UNHANDLED_REJECTION'));");
  await click('查看完整原始导入证据');await until(has('保存本条身份审核'));
  assert.equal(await run("document.querySelectorAll('dialog[open] script,dialog[open] img').length"),0);assert.equal(await run('Boolean(window.__quarantineUnsafe)'),false);
  await click('保存本条身份审核');await until("document.querySelector('#message').textContent.includes('请明确处理方式')");
  const choice=args.mode==='independent'?'independent_entity':args.mode==='invalid'?'historical':'bind_entity';
  await run(`(()=>{const n=document.querySelector('[aria-label="身份处理方式"]');n.value=${JSON.stringify(choice)};n.dispatchEvent(new Event('change'));})()`);
  if(choice==='bind_entity'){await click('选择已有实体');await until(has('采用此现有实体'));await click('采用此现有实体');}
  if(args.mode==='invalid')assert.deepEqual(await run("[...document.querySelector('[aria-label=身份处理方式]').options].map(n=>n.value)"),['','historical','retract']);
  await run(`document.querySelector('[aria-label="补充核对依据（每行一条，请勿填写凭据）"]').value='Synthetic manual inventory checked';document.querySelector('[aria-label="身份审核原因（请勿填写凭据）"]').value='Synthetic reviewed original identity';document.querySelector('[aria-label="已查看完整原文并核实处理范围，确认保存身份决策"]').click()`);
  if(choice==='independent_entity'){
   await click('保存本条身份审核');await until("document.querySelector('#message').textContent.includes('需要单独明确授权')");
   await run(`document.querySelector('[aria-label="明确授权按原笔记稳定身份创建或复用独立实体"]').click()`);
  }
  fs.writeFileSync(path.join(state,'plan.png'),(await window.webContents.capturePage()).toPNG(),{flag:'wx'});
  await click('保存本条身份审核');if(args.mode==='lost'){await until(has('只读核对原审核'));await click('只读核对原审核');}
  await until("[...document.querySelectorAll('dialog[open] h3')].some(n=>n.textContent==='身份审核历史回执')");
  assert.equal(await run("document.querySelector('dialog[open]').textContent.includes('不代表知识已核实')"),true);assert.deepEqual(await run('window.__reviewErrors'),[]);
  await reload();await until(exists('查看原记录并审核'));await click('查看原记录并审核');await until("[...document.querySelectorAll('dialog[open] h3')].some(n=>n.textContent==='身份审核历史回执')");
  assert.equal(await run(`[...document.querySelectorAll('dialog[open] button')].some(b=>b.textContent==='保存本条身份审核')`),false);
  fs.writeFileSync(path.join(state,'history.png'),(await window.webContents.capturePage()).toPNG(),{flag:'wx'});assert.deepEqual(errors,[]);
  fs.writeFileSync(path.join(state,'report.json'),JSON.stringify({real_authenticated_renderer:true,explicit_full_evidence_inspection:true,explicit_decision_confirmation:true,explicit_creation_confirmation:choice==='independent_entity',invalid_reference_not_reconstructed:args.mode==='invalid',read_only_recovery_without_resend:args.mode==='lost',history_restored_after_reload:true,production_accessed:false}),{flag:'wx'});
  clearTimeout(timeout);window.destroy();app.exit(0);
 }catch(error){clearTimeout(timeout);console.error(error.name+': '+error.message);window?.destroy();app.exit(1);}
})();
