// Real production UI against a private, authenticated synthetic loopback fixture.
const {app,BrowserWindow,session}=require('electron');
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const {X509Certificate}=require('node:crypto');
(async()=>{
 const args=JSON.parse(fs.readFileSync(process.argv.at(-1),'utf8')),root=path.resolve(__dirname,'..'),state=fs.realpathSync(args.state);
 if(!state.startsWith(path.join(root,'artifacts')+path.sep)||(fs.statSync(state).mode&0o777)!==0o700||fs.statSync(state).uid!==process.getuid())process.exit(2);
 app.setPath('userData',path.join(state,'browser'));app.setPath('crashDumps',path.join(state,'crashes'));app.disableHardwareAcceleration();
 let window;const timeout=setTimeout(()=>app.exit(3),60000);
 try{
  await app.whenReady();const isolated=session.fromPartition('processing-summary-fixture'),fingerprint=new X509Certificate(fs.readFileSync(args.certificate)).fingerprint256;
  isolated.setCertificateVerifyProc((request,done)=>done(request.hostname==='127.0.0.1'&&new X509Certificate(request.certificate.data).fingerprint256===fingerprint?0:-2));
  isolated.webRequest.onBeforeRequest((details,done)=>done({cancel:!details.url.startsWith(args.origin+'/')}));
  window=new BrowserWindow({width:1400,height:1100,show:false,webPreferences:{offscreen:true,session:isolated,nodeIntegration:false,contextIsolation:true,sandbox:true}});
  const run=code=>window.webContents.executeJavaScript(code,true);
  const until=async code=>{const end=Date.now()+15000;while(!await run(code)){if(Date.now()>end)throw Error('PROCESSING_UI_TIMEOUT: '+code+'; '+await run("JSON.stringify({message:document.querySelector('#message')?.textContent,view:document.querySelector('#view')?.textContent.slice(0,300)})"));await new Promise(r=>setTimeout(r,30));}};
  const exists=label=>`[...document.querySelectorAll('button')].some(b=>!b.disabled&&b.textContent===${JSON.stringify(label)})`;
  const click=async label=>{await until(exists(label));await run(`[...document.querySelectorAll('button')].filter(b=>b.textContent===${JSON.stringify(label)}).at(-1).click()`);};
  const set=async(label,value)=>run(`{const n=[...document.querySelectorAll('dialog[open] input,dialog[open] textarea')].find(n=>n.getAttribute('aria-label')===${JSON.stringify(label)});n.value=${JSON.stringify(value)};n.dispatchEvent(new Event('input',{bubbles:true}));}`);
  const submit=async()=>{await click('手动总结');await set('更短的摘要','Keep decision.');await set('总结原因','Synthetic browser summary');await click('归档原文并保存摘要');};
  await window.loadURL(args.origin+'/#caches');await until("!document.querySelector('#login').hidden");
  await run(`document.querySelector('[name=username]').value='admin';document.querySelector('[name=password]').value=${JSON.stringify(args.password)};document.querySelector('#login-form').requestSubmit()`);
  await until(exists('手动总结'));
  if(args.adjustment_skill){
   await run("location.hash='#skills'");await click('新建处理 Skill');
   await run("document.querySelector('dialog[open] select[aria-label=处理用途]').value='adjust'");
   await click('填入所选用途的系统模板');
   await until("document.querySelector('dialog[open] textarea[aria-label=\"新 Skill 提示词\"]').value.includes('Propose evidence-grounded')");
   await set('Skill 标识（小写字母、数字、点或短横线）','synthetic.adjust');await set('创建原因','Synthetic browser adjustment template');
   await click('保存为新草稿');await until("[...document.querySelectorAll('#view article')].some(n=>n.textContent.includes('synthetic.adjust'))");
   const custom="[...document.querySelectorAll('#view article')].find(n=>n.querySelector('h2,h3')?.textContent==='synthetic.adjust')";
   await until(`Boolean(${custom})`);
   await run(`{const c=${custom};c.querySelector('input[aria-label=\"发布版本（如 1.0.0）\"]').value='1.0.0';c.querySelector('input[aria-label=\"修改或发布原因\"]').value='Synthetic browser publication';}`);
   await click('发布当前已保存草稿');await until(`(${custom})?.textContent.includes('已发布 1.0.0')`);
   fs.writeFileSync(path.join(state,'adjustment-skill.png'),(await window.webContents.capturePage()).toPNG());
   fs.writeFileSync(path.join(state,'report.json'),JSON.stringify({real_authenticated_renderer:true,adjustment_template_selected:true,draft_saved:true,release_published:true}));
   clearTimeout(timeout);window.destroy();app.exit(0);return;
  }
  if(args.policy){
   await click('压缩策略');await until("[...document.querySelectorAll('dialog[open] input')].some(n=>n.getAttribute('aria-label')==='目标容量（%）')");
   await set('目标容量（%）','25');await set('冷却时间（秒）','120');await set('最小净增长（字符）','64');await set('策略修改原因','Synthetic browser policy');await click('保存压缩策略');
   await until("document.querySelector('#message').textContent.includes('压缩策略已保存')");
   await click('压缩策略');await until("document.querySelector('dialog[open]').textContent.includes('策略第 1 版')");
   for(const [label,value] of [['目标容量（%）',25],['冷却时间（秒）',120],['最小净增长（字符）',64]])assert.equal(await run(`Number([...document.querySelectorAll('dialog[open] input')].find(n=>n.getAttribute('aria-label')===${JSON.stringify(label)}).value)`),value);
   await run("new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)))");
   fs.writeFileSync(path.join(state,'policy.png'),(await window.webContents.capturePage()).toPNG());
   fs.writeFileSync(path.join(state,'report.json'),JSON.stringify({real_authenticated_renderer:true,policy_saved:true,persisted_values_reloaded:true,cache_content_not_edited:true}));
   clearTimeout(timeout);window.destroy();app.exit(0);return;
  }
  if(args.budget){
   await run("document.querySelector('#view details summary').click()");
   await until("document.querySelector('#view details').open&&[...document.querySelectorAll('#view details p')].some(n=>n.getBoundingClientRect().height>0&&n.textContent.startsWith('memory.compress · queued')&&n.textContent.includes('最早执行'))");
   assert.ok(await run(`[...document.querySelectorAll('#view details p')].some(n=>n.textContent.startsWith('memory.compress · queued')&&n.textContent.includes(new Date(${JSON.stringify(args.not_before)}*1000).toLocaleString()))`));
   await until(`document.querySelector('#view').textContent.includes(${JSON.stringify(args.original)})`);
   await run("new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)))");
   fs.writeFileSync(path.join(state,'budget.png'),(await window.webContents.capturePage()).toPNG());
   fs.writeFileSync(path.join(state,'report.json'),JSON.stringify({real_authenticated_renderer:true,delayed_task_time_visible:true,queued_not_completed:true,original_still_visible:true}));
   clearTimeout(timeout);window.destroy();app.exit(0);return;
  }
  await submit();
  if(args.queued){
   await until("document.querySelector('#message').textContent.includes('等待原文提取完成')");
   assert.ok(!await run("document.querySelector('#message').textContent.includes('摘要已保存')"));
   await until(`document.querySelector('#view').textContent.includes(${JSON.stringify(args.original)})`);
   fs.writeFileSync(path.join(state,'queued.png'),(await window.webContents.capturePage()).toPNG());
   fs.writeFileSync(path.join(state,'report.json'),JSON.stringify({real_authenticated_renderer:true,queued_not_saved:true,original_still_visible:true}));
   clearTimeout(timeout);window.destroy();app.exit(0);return;
  }
  await until("document.querySelector('#message').textContent.includes('本次摘要未保存')");
  const stale=await run("document.querySelector('#message').textContent");assert.ok(!stale.includes('摘要已保存'));
  await until(`document.querySelector('#view').textContent.includes(${JSON.stringify(args.original)})`);
  fs.writeFileSync(path.join(state,'superseded.png'),(await window.webContents.capturePage()).toPNG());
  await submit();await until("document.querySelector('#message').textContent.includes('摘要已保存')");
  const success=await run("document.querySelector('#message').textContent");assert.ok(!success.includes('已排队'));
  await until("[...document.querySelectorAll('#view pre')].some(n=>n.textContent==='Keep decision.')");
  fs.writeFileSync(path.join(state,'saved.png'),(await window.webContents.capturePage()).toPNG());
  fs.writeFileSync(path.join(state,'report.json'),JSON.stringify({real_authenticated_renderer:true,superseded_not_saved:true,successful_retry_visible:true,extraction_completion_not_claimed:true}));
  clearTimeout(timeout);window.destroy();app.exit(0);
 }catch(error){clearTimeout(timeout);console.error(error.name+': '+error.message);window?.destroy();app.exit(1);}
})();
