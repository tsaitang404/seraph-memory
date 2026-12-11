// Production UI against an isolated, authenticated loopback HTTPS fixture.
const {app,BrowserWindow,session}=require('electron');
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const {X509Certificate}=require('node:crypto');
(async()=>{
 const args=JSON.parse(fs.readFileSync(process.argv.at(-1),'utf8')),root=path.resolve(__dirname,'..'),state=fs.realpathSync(args.state);
 if(!state.startsWith(path.join(root,'artifacts')+path.sep)||(fs.statSync(state).mode&0o777)!==0o700||fs.statSync(state).uid!==process.getuid())process.exit(2);
 app.setPath('userData',path.join(state,'browser'));app.setPath('crashDumps',path.join(state,'crashes'));app.disableHardwareAcceleration();
 let window;const timeout=setTimeout(()=>app.exit(3),65000);
 try{
  await app.whenReady();const isolated=session.fromPartition('entity-split-fixture'),fingerprint=new X509Certificate(fs.readFileSync(args.certificate)).fingerprint256;
  isolated.setCertificateVerifyProc((request,done)=>done(request.hostname==='127.0.0.1'&&new X509Certificate(request.certificate.data).fingerprint256===fingerprint?0:-2));
  isolated.webRequest.onBeforeRequest((details,done)=>done({cancel:!details.url.startsWith(args.origin+'/')}));
  window=new BrowserWindow({width:1440,height:1100,show:false,webPreferences:{offscreen:true,session:isolated,nodeIntegration:false,contextIsolation:true,sandbox:true}});
  const run=code=>window.webContents.executeJavaScript(code,true);
  const until=async code=>{const end=Date.now()+16000;while(!await run(code)){if(Date.now()>end)throw Error('BROWSER_STATE_TIMEOUT: '+code+'; '+await run("JSON.stringify({message:document.querySelector('#message')?.textContent,dialog:document.querySelector('dialog[open]')?.textContent?.slice(0,1800)})"));await new Promise(r=>setTimeout(r,25));}};
  const exists=label=>`[...document.querySelectorAll('button')].some(b=>!b.disabled&&b.textContent===${JSON.stringify(label)})`;
  const click=async label=>{await until(exists(label));await run(`[...document.querySelectorAll('button')].filter(b=>b.textContent===${JSON.stringify(label)}).at(-1).click()`);};
  const contains=s=>`document.querySelector('dialog[open]')?.textContent.includes(${JSON.stringify(s)})`;
  const set=async(label,value)=>run(`{const n=[...document.querySelectorAll('dialog[open] input,dialog[open] textarea')].find(n=>n.getAttribute('aria-label')===${JSON.stringify(label)});n.value=${JSON.stringify(value)};n.dispatchEvent(new Event('input',{bubbles:true}));}`);
  const check=async label=>run(`[...document.querySelectorAll('dialog[open] input')].find(n=>n.getAttribute('aria-label')===${JSON.stringify(label)}).checked=true`);
  const choose=async(id,label)=>run(`{const c=[...document.querySelectorAll('dialog[open] article')].find(n=>[...n.querySelectorAll('p')].some(p=>p.textContent===${JSON.stringify(id)}));[...c.querySelectorAll('button')].find(b=>b.textContent===${JSON.stringify(label)}).click();}`);
  const reload=()=>new Promise(r=>{window.webContents.once('did-finish-load',r);window.webContents.reloadIgnoringCache();});
  await window.loadURL(args.origin+'/#memories');await until("!document.querySelector('#login').hidden");
  await run(`document.querySelector('[name=username]').value='admin';document.querySelector('[name=password]').value=${JSON.stringify(args.password)};document.querySelector('#login-form').requestSubmit()`);
  await until(exists('拆分知识归属'));await run("window.__splitErrors=[];window.addEventListener('error',e=>{if(e.target===window)window.__splitErrors.push('SCRIPT_ERROR')});window.addEventListener('unhandledrejection',()=>window.__splitErrors.push('UNHANDLED_REJECTION'));");
  await click('拆分知识归属');await until("document.querySelectorAll('dialog[open] article').length>=2");
  assert.equal(await run("document.querySelectorAll('dialog[open] img,dialog[open] script').length"),0);
  await choose(args.source,'设为原对象');await choose(args.target,'加入目标对象');for(const target of args.targets||[])if(target.entity_id!==args.target)await choose(target.entity_id,'加入目标对象');await click('读取待分配关系');
  await until(`document.querySelectorAll('dialog[open] select').length===${args.routes?.length||1}`);await click('查看这条知识原文');
  if(args.routes){for(const route of args.routes)await run(`{const n=[...document.querySelectorAll('dialog[open] select')].find(n=>n.getAttribute('aria-label')===${JSON.stringify(route.assertion_id+' '+route.field)});n.value=${JSON.stringify(route.target_entity_id)};}`);}
  else await run(`document.querySelector('dialog[open] select').value=${JSON.stringify(args.target)}`);
  if(args.preserve_notes)await check('保留全部现有笔记并暂停同步，不移动或改写笔记');
  await click('检查分配与证据');
  if(args.endpoint_reviews){
   await until(exists('读取固定端点审核来源'));
   for(const ref of args.endpoint_reviews){
    await set('固定审核来源编号 · '+ref.assertion_id,ref.source_id);await set('固定审核来源版本 · '+ref.assertion_id,String(ref.source_revision));
    await run(`{const input=[...document.querySelectorAll('dialog[open] input')].find(n=>n.getAttribute('aria-label')===${JSON.stringify('固定审核来源编号 · '+ref.assertion_id)});[...input.closest('article').querySelectorAll('button')].find(b=>b.textContent==='读取固定端点审核来源').click();}`);
    await until(`[...document.querySelectorAll('dialog[open] input')].find(n=>n.getAttribute('aria-label')===${JSON.stringify('固定审核来源编号 · '+ref.assertion_id)})?.closest('article').textContent.includes('来源已读取，仍需由平台重新核对')`);
   }
   await check('保留旧固定含义和审批，确认只为当前版本新增候选');
   fs.writeFileSync(path.join(state,'fixed-review.png'),(await window.webContents.capturePage()).toPNG());
   await click('重新核对固定端点审核');
  }
  await until(exists('读取并核对依据'));await set('已有独立依据编号',args.bad_proof);await run("{const input=[...document.querySelectorAll('dialog[open] input')].find(n=>n.getAttribute('aria-label')==='已有独立依据编号');[...input.closest('article').querySelectorAll('button')].find(b=>b.textContent==='读取并核对依据').click();}");
  await until(contains('unsafe-split'));assert.equal(await run("document.querySelectorAll('dialog[open] img,dialog[open] script').length"),0);
  await until(contains('精确审核模板不一致'));await click('重新核对全部条件');assert.equal(await run(exists('确认拆分知识')),false);
  if(args.support_reviews){
   for(const ref of args.support_reviews){
    const card=`[...document.querySelectorAll('dialog[open] article')].find(n=>n.querySelector('h3')?.textContent===${JSON.stringify('关系 '+ref.assertion_id)})`;
    await run(`{const c=${card},key=c.querySelector('[aria-label="已有独立依据编号"]'),version=c.querySelector('[aria-label="依据版本"]');key.value=${JSON.stringify(ref.decision_source_id)};version.value=${JSON.stringify(String(ref.decision_source_revision))};key.dispatchEvent(new Event('input',{bubbles:true}));[...c.querySelectorAll('button')].find(b=>b.textContent==='读取并核对依据').click();}`);
    await until(`${card}?.textContent.includes('已读到独立核实来源')`);
   }
  }else{
   await set('已有独立依据编号',args.proof);await click('读取并核对依据');await until(contains('已读到独立核实来源'));
   await set('已有独立依据编号','changed');await set('已有独立依据编号',args.proof);await click('重新核对全部条件');assert.equal(await run(exists('确认拆分知识')),false);
   await click('读取并核对依据');await until(contains('已读到独立核实来源'));
  }
  await click('重新核对全部条件');await until("[...document.querySelectorAll('dialog[open] button')].some(b=>!b.disabled&&b.textContent==='确认拆分知识')");
  await new Promise(r=>setTimeout(r,120));
  fs.writeFileSync(path.join(state,'plan.png'),(await window.webContents.capturePage()).toPNG());
  await set('拆分原因（请勿填写凭据）','Synthetic browser split');await check(args.preserve_notes?'已核对知识归属、独立依据和全部笔记保留暂停范围，确认新增候选修订':'已逐条核对归属与独立依据，确认新增候选修订');await click('确认拆分知识');
  if(['lost','reviewed-lost','mapped-lost'].includes(args.mode)){await until(contains('提交结果尚未核实'));await click('只读核对原操作');}
  await until(contains('拆分历史回执'));assert.deepEqual(await run('window.__splitErrors'),[]);await reload();await until(exists('拆分与撤销记录'));
  await run("window.__splitErrors=[];window.addEventListener('error',e=>{if(e.target===window)window.__splitErrors.push('SCRIPT_ERROR')});window.addEventListener('unhandledrejection',()=>window.__splitErrors.push('UNHANDLED_REJECTION'));");await click('拆分与撤销记录');
  await click('查看拆分回执');await until(contains('拆分历史回执'));
  fs.writeFileSync(path.join(state,'history.png'),(await window.webContents.capturePage()).toPNG());
  await click('检查撤销条件');
  if(args.mode==='stale'){await until(contains('资料已有变化'));assert.equal(await run(exists('确认撤销拆分')),false);}
  else{await until(exists('确认撤销拆分'));await set('撤销拆分原因（请勿填写凭据）','Synthetic browser undo');await check('已核对后续变更，确认追加撤销修订');await click('确认撤销拆分');await until(contains('撤销历史回执'));}
  await run("document.querySelector('dialog[open]').close();location.hash='#graph'");await until(exists('拆分知识归属'));await click('拆分知识归属');await until(exists('读取待分配关系'));
  await run("document.querySelector('dialog[open]').close();location.hash='#entities'");await until(exists('拆分此实体的知识'));
  await run(`[...document.querySelectorAll('article')].find(n=>n.querySelector('h2')?.textContent===${JSON.stringify(args.sourceName||'source')}).querySelectorAll('button')[1].click()`);
  await until(contains(args.source));assert.deepEqual(await run('window.__splitErrors'),[]);
  fs.writeFileSync(path.join(state,'report.json'),JSON.stringify({real_authenticated_renderer:true,history_restored_after_reload:true,inert_source_content:true,graph_and_entity_entrypoints:true,read_only_recovery_without_resend:['lost','reviewed-lost','mapped-lost'].includes(args.mode),later_correction_blocks_undo:args.mode==='stale',fixed_endpoint_review:!!args.endpoint_reviews}));
 }catch(error){process.stderr.write(String(error.stack||error)+'\n');clearTimeout(timeout);app.exit(1);return;}
 finally{if(window&&!window.isDestroyed())window.destroy();}
 clearTimeout(timeout);app.exit(0);
})().catch(()=>app.exit(2));
