// Opt-in production-page acceptance in an isolated Electron session.
const {app,BrowserWindow,session}=require('electron');
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const {X509Certificate}=require('node:crypto');
(async()=>{
 const args=JSON.parse(fs.readFileSync(process.argv.at(-1),'utf8')),root=path.resolve(__dirname,'..'),state=fs.realpathSync(args.state);
 if(!state.startsWith(path.join(root,'artifacts')+path.sep)||fs.statSync(state).uid!==process.getuid()||(fs.statSync(state).mode&0o777)!==0o700)process.exit(2);
 app.setPath('userData',path.join(state,'browser'));app.setPath('crashDumps',path.join(state,'crashes'));app.disableHardwareAcceleration();
 let window;const errors=[];
 const timeout=setTimeout(()=>app.exit(3),45000);
 try{
  await app.whenReady();const isolated=session.fromPartition('graph-fixture');
  const fingerprint=new X509Certificate(fs.readFileSync(args.certificate)).fingerprint256;
  isolated.setCertificateVerifyProc((request,done)=>done(request.hostname==='127.0.0.1'&&new X509Certificate(request.certificate.data).fingerprint256===fingerprint?0:-2));
  isolated.webRequest.onBeforeRequest((details,done)=>done({cancel:!details.url.startsWith(args.origin+'/')}));
  window=new BrowserWindow({width:1440,height:1100,show:false,webPreferences:{offscreen:true,session:isolated,nodeIntegration:false,contextIsolation:true,sandbox:true}});
  window.webContents.on('render-process-gone',()=>errors.push('RENDER_PROCESS_GONE'));
  window.webContents.on('console-message',event=>{if(event.level==='error')errors.push('RENDERER_CONSOLE_ERROR');});
  const run=code=>window.webContents.executeJavaScript(code,true);
  const until=async code=>{const end=Date.now()+15000;while(!await run(code)){if(Date.now()>end)throw Error('BROWSER_STATE_TIMEOUT: '+code+'; '+await run("JSON.stringify({loginHidden:document.querySelector('#login')?.hidden,error:document.querySelector('#login-error')?.textContent,message:document.querySelector('#message')?.textContent,save:document.querySelector('#layout-save-status')?.textContent,probe:window.__graphProbe})"));await new Promise(resolve=>setTimeout(resolve,30));}};
  await window.loadURL(args.origin+'/#memories');await until("!document.querySelector('#login').hidden");
  await run(`document.querySelector('[name=username]').value='admin';document.querySelector('[name=password]').value=${JSON.stringify(args.password)};document.querySelector('#login-form').requestSubmit();`);
  const click=async label=>run(`[...document.querySelectorAll('button')].find(b=>b.textContent===${JSON.stringify(label)}).click()`);
  const waitButton=async label=>until(`[...document.querySelectorAll('button')].some(b=>b.textContent===${JSON.stringify(label)})`);
  await waitButton('自动调整提案任务');await click('自动调整提案任务');
  await waitButton('查看提案任务 '+args.planId);await click('查看提案任务 '+args.planId);
  await waitButton('查看独立复核任务');await click('查看独立复核任务');
  await waitButton('读取复核结果 '+args.assessmentId);await click('读取复核结果 '+args.assessmentId);
  await waitButton('查看知识候选创建任务');await click('查看知识候选创建任务');
  const receipt=args.mixed?'读取混合调整回执 ':'读取候选创建回执 ';await waitButton(receipt+args.taskId);
  assert.equal(await run(`[...document.querySelectorAll('button')].filter(b=>(b.textContent.startsWith('读取候选创建回执 ')||b.textContent.startsWith('读取混合调整回执 '))).length`),25);
  await click('下一页候选创建关联');await until(`[...document.querySelectorAll('button')].filter(b=>(b.textContent.startsWith('读取候选创建回执 ')||b.textContent.startsWith('读取混合调整回执 '))).length===27`);
  await click(receipt+args.taskId);
  const expected=args.held?(args.mixed?'当时整批保留，未修改实体或创建候选。':'当时整批保留，未创建候选。'):'创建时待核实 · 无置信度';
  await until(`document.querySelector('#knowledge-dialog').textContent.includes(${JSON.stringify(expected)})`);
  assert.equal(await run("document.querySelector('#knowledge-dialog').textContent.includes('未更改 L3 采信')"),true);
  assert.equal(await run("document.querySelector('#knowledge-dialog').textContent.includes('仍需独立查实')"),!args.held);
  await run(`[...document.querySelectorAll('#knowledge-dialog p')].find(p=>p.textContent.includes(${JSON.stringify(expected)})).scrollIntoView({block:'center',behavior:'instant'})`);
  if(args.mixed){
   assert.equal(await run("document.querySelector('#knowledge-dialog').textContent.includes('原生混合事务回执已核实')"),true);
   assert.equal(await run("document.querySelector('#knowledge-dialog').textContent.includes('标签修订 0 → 1 · 追加 1 项')"),!args.held);
   assert.equal(await run("document.querySelector('#knowledge-dialog').textContent.includes('别名修订 0 → 1 · 追加 1 项')"),!args.held);
   await run("[...document.querySelectorAll('#knowledge-dialog p')].find(p=>p.textContent.includes('原生混合事务回执已核实')).scrollIntoView({block:'center',behavior:'instant'})");
  }
  if(!args.held&&args.acceptanceMode!=='retracted'){
   await run("[...document.querySelectorAll('#knowledge-dialog button')].find(b=>b.textContent.startsWith('读取关联查实状态 ')).click()");
   const stateText=args.reported?'保存状态：阶段任务完成':'保存状态：排队中';
   await until(`document.querySelector('#knowledge-dialog').textContent.includes(${JSON.stringify(stateText)})`);
   await run("[...document.querySelectorAll('#knowledge-dialog button')].find(b=>b.textContent.startsWith('核对原生报告 ')).click()");
   const proofText=args.reported?'原生报告归属已核实':'尚无保存报告，未显示结论。';
   await until(`document.querySelector('#knowledge-dialog').textContent.includes(${JSON.stringify(proofText)})`);
   if(args.reported){assert.equal(await run("document.querySelector('#knowledge-dialog').textContent.includes('历史报告评分 0.99')"),true);assert.equal(await run("document.querySelector('#knowledge-dialog').textContent.includes('本报告仅为查实提案')"),true);}
   await run(`[...document.querySelectorAll('#knowledge-dialog p, #knowledge-dialog h4')].find(p=>p.textContent.includes(${JSON.stringify(proofText)})).scrollIntoView({block:'center',behavior:'instant'})`);
   if(args.reported){
    await run("[...document.querySelectorAll('#knowledge-dialog button')].find(b=>b.textContent.startsWith('核对裁决创建关联 ')).click()");
    await until("document.querySelector('#knowledge-dialog').textContent.includes('裁决创建关联已核实')");
    await run("[...document.querySelectorAll('#knowledge-dialog button')].find(b=>b.textContent.startsWith('核对裁决原生报告 ')).click()");
    const childText=args.adjudicated?'保存报告记录审核曾应用；请单独核对当前审核。':'尚无保存报告，未显示结论。';
    await until(`document.querySelector('#knowledge-dialog').textContent.includes(${JSON.stringify(childText)})`);
    await run(`[...document.querySelectorAll('#knowledge-dialog p')].find(p=>p.textContent.includes(${JSON.stringify(childText)})).scrollIntoView({block:'center',behavior:'instant'})`);
    if(args.adjudicated){
     await run("[...document.querySelectorAll('#knowledge-dialog button')].find(b=>b.textContent.startsWith('核对当前审核 ')).click()");
     const expectedReview=args.reviewChanged?'当前版本或审核已变化，原评分不能作为当前审核。':'原审核仍是当前版本所选审核。';
     await until(`document.querySelector('#knowledge-dialog').textContent.includes(${JSON.stringify(expectedReview)})`);
     if(args.reviewChanged)assert.equal(await run("document.querySelector('#knowledge-dialog').textContent.includes('已否决 · 评分 0.8')"),true);
     await run(`[...document.querySelectorAll('#knowledge-dialog p')].find(p=>p.textContent.includes(${JSON.stringify(expectedReview)})).scrollIntoView({block:'center',behavior:'instant'})`);
    }
   }
  }

  if(args.acceptanceMode){
   await run("[...document.querySelectorAll('#knowledge-dialog button')].find(b=>b.textContent.startsWith('核对 L3 存储采信 ')).click()");
   await until("document.querySelector('#knowledge-dialog').textContent.includes('L3 存储操作归属已核实')");
   const targetText=args.acceptanceMode==='current'?'指向断言第 2 版':'指向断言第 1 版';
   assert.equal(await run(`document.querySelector('#knowledge-dialog').textContent.includes(${JSON.stringify(targetText)})`),true);
   if(args.acceptanceMode==='retracted')assert.equal(await run("document.querySelector('#knowledge-dialog').textContent.includes('存储为已撤回')"),true);
   await run("[...document.querySelectorAll('#knowledge-dialog h4')].find(p=>p.textContent==='L3 存储操作归属已核实').scrollIntoView({block:'center',behavior:'instant'})");
   await run("[...document.querySelectorAll('#knowledge-dialog button')].find(b=>b.textContent.startsWith('检查当前自动策略 ')).click()");
   const eligibilityText=args.acceptanceMode==='current'?'当前自动策略条件满足':'当前自动策略条件未满足';
   await until(`document.querySelector('#knowledge-dialog').textContent.includes(${JSON.stringify(eligibilityText)})`);
   await run(`[...document.querySelectorAll('#knowledge-dialog h4')].find(p=>p.textContent===${JSON.stringify(eligibilityText)}).scrollIntoView({block:'center',behavior:'instant'})`);

  }

  if(args.acceptanceMode==='current'){
   await run("[...document.querySelectorAll('#knowledge-dialog button')].find(b=>b.textContent.startsWith('核对本报告的自动采信关联 ')).click()");
   const causeText=args.causeReplaced?'当前自动采信关联尚未证明。':'本报告至当前自动采信的事务关联已核实';
   await until(`document.querySelector('#knowledge-dialog').textContent.includes(${JSON.stringify(causeText)})`);
   await run(`[...document.querySelectorAll('#knowledge-dialog h4, #knowledge-dialog p')].find(p=>p.textContent.includes(${JSON.stringify(causeText)})).scrollIntoView({block:'center',behavior:'instant'})`);
  }

  if(args.shape){
   await run("document.querySelector('#knowledge-dialog').close()");
   const row=`[...document.querySelectorAll('#view tbody tr')].find(r=>r.textContent.includes(${JSON.stringify(args.shapeText)}))`;
   await until(`Boolean(${row})`);
   assert.equal(await run(`${row}.textContent.includes('第 2 版')`),true);
   assert.equal(await run(`${row}.textContent.includes('未评估')`),true);
   await run(`[...${row}.querySelectorAll('button')].find(b=>b.textContent==='修正候选').click()`);
   const control=label=>`([...document.querySelectorAll('#knowledge-dialog label')].find(l=>l.firstChild?.textContent===${JSON.stringify(label)})?.querySelector('select,textarea,input'))`;
   const object=args.shape==='entity'?'目标对象':'属性值';
   await until(`Boolean(${control(object)})`);
   if(args.shape==='entity'){
    assert.equal(await run(`${control('目标对象')}.value`),args.shapeObjectId);
    assert.equal(await run(`${control('属性值')}.disabled`),true);
   }else{
    assert.equal(await run(`${control('属性值')}.value`),'shape-property-value');
    assert.equal(await run(`${control('目标对象')}.disabled`),true);
   }
   if(args.manualShape){
    const manualRun=async code=>{const outcome=await run(`(()=>{try{${code};return {ok:true}}catch(e){return {error:e.message}}})()`);assert.equal(outcome.error,undefined);};
    await manualRun(`${control('对象形式')}.value=${JSON.stringify(args.shape==='entity'?'property':'entity')};${control('对象形式')}.dispatchEvent(new Event('change',{bubbles:true}))`);
    if(args.shape==='entity')await manualRun(`${control('属性类型')}.value='boolean';${control('属性类型')}.dispatchEvent(new Event('change',{bubbles:true}));${control('属性值')}.value='false'`);
    else await manualRun(`${control('目标对象')}.value=${JSON.stringify(args.manualObjectId)}`);
    await manualRun(`${control('知识内容')}.value='Synthetic manual shape correction.';${control('修订依据原文（完整留档）')}.value='Synthetic manual correction evidence';${control('修改原因')}.value='Synthetic browser shape switch'`);
    if(args.shape==='entity'){
     await manualRun(`${control('属性值')}.value='1';document.querySelector('#knowledge-dialog form').requestSubmit()`);
     await until("document.querySelector('#knowledge-dialog .error').textContent.includes('属性值与所选类型不匹配')");
     assert.equal(await run("document.querySelector('#knowledge-dialog').open"),true);
     await manualRun(`${control('属性值')}.value='false'`);
    }else{
     await manualRun(`${control('目标对象')}.value=''`);
     assert.equal(await run("document.querySelector('#knowledge-dialog form').checkValidity()"),false);
     await manualRun(`${control('目标对象')}.value=${JSON.stringify(args.manualObjectId)}`);
    }
    await manualRun("document.querySelector('#knowledge-dialog form').requestSubmit()");
    await until("!document.querySelector('#knowledge-dialog').open");
    await window.loadURL(args.origin+'/#memories');
    const savedRow="[...document.querySelectorAll('#view tbody tr')].find(r=>r.textContent.includes('Synthetic manual shape correction.'))";
    await until(`Boolean(${savedRow})`);
    assert.equal(await run(`${savedRow}.textContent.includes('第 3 版')`),true);
    assert.equal(await run(`${savedRow}.textContent.includes('未评估')`),true);
    await run(`[...${savedRow}.querySelectorAll('button')].find(b=>b.textContent==='修正候选').click()`);
    const selected=args.shape==='entity'?'属性值':'目标对象';
    await until(`Boolean(${control(selected)})`);
    assert.equal(await run(`${control('对象形式')}.value`),args.shape==='entity'?'property':'entity');
    assert.equal(await run(`${control(selected)}.value`),args.shape==='entity'?'false':args.manualObjectId);
    assert.equal(await run(`${control(args.shape==='entity'?'目标对象':'属性值')}.disabled`),true);
    await manualRun(`${control(selected)}.scrollIntoView({block:'center',behavior:'instant'})`);
   }else{
   await run(`${control(object)}.scrollIntoView({block:'center',behavior:'instant'})`);
   }
  }
  if(args.mixed)await run("[...document.querySelectorAll('#knowledge-dialog h4')].find(p=>p.textContent.startsWith('混合调整 ')).scrollIntoView({block:'start',behavior:'instant'})");
  await new Promise(resolve=>setTimeout(resolve,100));fs.writeFileSync(path.join(state,'knowledge-history.png'),(await window.webContents.capturePage()).toPNG(),{flag:'wx'});
  if(!args.shape){await click('收起候选创建记录');assert.equal(await run("document.querySelector('#knowledge-dialog').textContent.includes('创建时待核实')"),false);
  await click('查看知识候选创建任务');await waitButton(receipt+args.taskId);await click('刷新候选创建关联');await waitButton(receipt+args.taskId);
  }
  assert.deepEqual(errors,[]);fs.writeFileSync(path.join(state,'report.json'),JSON.stringify({authenticated:true,paged:27,read_only:!args.manualShape,manual_shape_saved:!!args.manualShape,creation_not_verification:true}));
  clearTimeout(timeout);window.destroy();app.exit(0);
 }catch(error){clearTimeout(timeout);console.error('KNOWLEDGE_HISTORY_ACCEPTANCE: '+error.message);window?.destroy();app.exit(1);}
})();
