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
  await window.loadURL(args.origin+'/#graph');await until("!document.querySelector('#login').hidden");
  await run(`document.querySelector('[name=username]').value='admin';document.querySelector('[name=password]').value=${JSON.stringify(args.password)};document.querySelector('#login-form').requestSubmit();`);
  await until("document.querySelectorAll('.kg-node').length===3");
  assert.equal(await run("document.querySelector('#connection').textContent.includes('已认证')"),true,'authenticated label');
  const snapshot=()=>run(`({positions:[...document.querySelectorAll('.kg-node')].map(n=>({id:n.dataset.id,x:Number(n.dataset.x),y:Number(n.dataset.y)})),regions:[...document.querySelectorAll('.kg-tag-region')].map(n=>n.dataset.tag),message:document.querySelector('#message').textContent})`);
  const first=await snapshot();assert.equal(first.message,'');
  const checkInterpretation=async()=>{
   if(!args.retainedEntityId)return;
   const state=await run(`(()=>{const n=[...document.querySelectorAll('.kg-node')].find(n=>n.dataset.id===${JSON.stringify(args.retainedEntityId)}),e=[...document.querySelectorAll('.kg-edge')].find(e=>e.dataset.id===${JSON.stringify(args.retainedEdgeId)});return {node:!!n,historical:n?.textContent.includes('历史身份'),from:e?.dataset.from,label:e?.textContent.includes('历史解释')};})()`);
   assert.equal(state.node,true);assert.equal(state.historical,true);assert.equal(state.from,args.retainedEntityId);assert.equal(state.label,true);
  };
  await checkInterpretation();
  // Exercise the real node pointer handlers and debounce/CAS save.
  await run(`document.querySelector('#knowledge-graph').scrollIntoView({block:'center'});`);
  window.focus();await run("window.__graphProbe=[];for(const kind of ['pointerdown','pointermove','pointerup'])document.addEventListener(kind,e=>window.__graphProbe.push([kind,e.target.tagName,e.target.getAttribute('class'),e.clientX,e.clientY]));");
  const box=await run(`(()=>{const r=document.querySelector('.kg-node').getBoundingClientRect();const box={x:Math.round(r.x+r.width/2),y:Math.round(r.y+r.height/2)};window.__graphProbe.push(['box',box,window.innerWidth,window.innerHeight,document.elementFromPoint(box.x,box.y)?.tagName]);return box;})()`);
  for(const event of [{type:'mouseMove',x:box.x,y:box.y},{type:'mouseDown',x:box.x,y:box.y,button:'left',clickCount:1},{type:'mouseMove',x:box.x+25,y:box.y+18,button:'left'},{type:'mouseUp',x:box.x+25,y:box.y+18,button:'left',clickCount:1}]){
   window.webContents.sendInputEvent(event);await new Promise(resolve=>setTimeout(resolve,50));
  }

  await until("document.querySelector('#layout-save-status')?.textContent.includes('已保存到平台')");
  const moved=await snapshot();assert.notDeepEqual(moved.positions,first.positions);
  // Real form controls change region visibility and radius, then persist.
  await run(`(()=>{document.querySelector('.region-display-settings').open=true;const r=document.querySelector('[data-region-radius=host]');r.value='330';r.dispatchEvent(new Event('change',{bubbles:true}));})()`);
  await new Promise(resolve=>setTimeout(resolve,800));
  const resized=await snapshot();
  await run(`(()=>{const d=document.querySelector('.region-display-settings');if(d)d.open=true;const c=document.querySelector('[data-tag-region="host"]');c.checked=false;c.dispatchEvent(new Event('change',{bubbles:true}));})()`);
  await new Promise(resolve=>setTimeout(resolve,800));
  await new Promise(resolve=>{window.webContents.once('did-finish-load',resolve);window.webContents.reloadIgnoringCache();});await until("document.querySelectorAll('.kg-node').length===3");
  const reloaded=await snapshot();assert.deepEqual(reloaded.positions,resized.positions);
  await checkInterpretation();
  assert.equal(await run("document.querySelector('[data-tag-region=host]').checked"),false);
  assert.equal(await run("document.querySelector('[data-region-radius=host]').value"),'330');
  assert.equal(await run("document.querySelector('#layout-save-status').textContent.includes('已恢复')"),true,'reload status: '+await run("document.querySelector('#layout-save-status').textContent"));
  // Show the group again for the visual artifact, without changing geometry.
  await run(`(()=>{document.querySelector('.region-display-settings').open=true;const c=document.querySelector('[data-tag-region="host"]');c.checked=true;c.dispatchEvent(new Event('change',{bubbles:true}));document.querySelector('#knowledge-graph').scrollIntoView({block:'center'});})()`);
  await new Promise(resolve=>setTimeout(resolve,850));
  fs.writeFileSync(path.join(state,'graph.png'),(await window.webContents.capturePage()).toPNG(),{flag:'wx'});
  if(args.nameAliasEntityId){
   const openAliases=async()=>{
    await run(`document.querySelector('.kg-node[data-id="'+${JSON.stringify(args.nameAliasEntityId)}+'"]')?.dispatchEvent(new MouseEvent('click',{bubbles:true}));`);
    await until("[...document.querySelectorAll('#knowledge-dialog button')].some(b=>b.textContent==='名称别名')");
    await run("[...document.querySelectorAll('#knowledge-dialog button')].find(b=>b.textContent==='名称别名').click()");
    await until("document.querySelector('#knowledge-dialog textarea')!==null");
   };
   await openAliases();
   await run(`(()=>{const d=document.querySelector('#knowledge-dialog');d.querySelector('textarea').value='Synthetic alias, with comma\\n合成名称';d.querySelector('input[type=text]').value='Synthetic reviewed aliases';d.querySelector('form').requestSubmit();})()`);
   await until("!document.querySelector('#knowledge-dialog').open");
   assert.equal(await run("document.querySelector('#message').textContent.includes('当前版本已核对')"),true,'name alias save status: '+await run("document.querySelector('#message').textContent"));
   await new Promise(resolve=>{window.webContents.once('did-finish-load',resolve);window.webContents.reloadIgnoringCache();});
   await until("document.querySelectorAll('.kg-node').length===3");await openAliases();
   assert.equal(await run("document.querySelector('#knowledge-dialog textarea').value"),'Synthetic alias, with comma\n合成名称');
   assert.equal(await run("document.querySelector('#knowledge-dialog').textContent.includes('不改变')||document.querySelector('#knowledge-dialog').textContent.includes('不会合并')"),true,'name alias semantics visible');
   fs.writeFileSync(path.join(state,'name-alias.png'),(await window.webContents.capturePage()).toPNG(),{flag:'wx'});
   await run("document.querySelector('#knowledge-dialog').close()");
  }
  if(args.adjustmentTaskId){
   const inspectTask=async()=>{
    await until(`[...document.querySelectorAll('#knowledge-dialog button')].some(b=>b.textContent===${JSON.stringify('查看提案任务 '+args.adjustmentTaskId)})`);
    await run(`[...document.querySelectorAll('#knowledge-dialog button')].find(b=>b.textContent===${JSON.stringify('查看提案任务 '+args.adjustmentTaskId)}).click()`);
    await until("document.querySelector('#knowledge-dialog').textContent.includes('保存的提案可读')");
    assert.equal(await run(`document.querySelector('#knowledge-dialog').textContent.includes(${JSON.stringify((args.stageApplied||args.entityTaskId)?'输入已变化':'当前输入仍有效')})`),true);
    assert.equal(await run("document.querySelector('#knowledge-dialog pre').textContent.includes('Synthetic planning clarification')"),true);
    assert.equal(await run("document.querySelector('#knowledge-dialog').textContent.includes('尚不代表执行')"),true);
   };
   const inspectStages=async(capture=false)=>{
    if(!args.assessmentTaskId)return;
    await run("[...document.querySelectorAll('#knowledge-dialog button')].find(b=>b.textContent==='查看独立复核任务').click()");
    await until(`[...document.querySelectorAll('#knowledge-dialog button')].some(b=>b.textContent===${JSON.stringify('读取复核结果 '+args.assessmentTaskId)})`);
    await run(`[...document.querySelectorAll('#knowledge-dialog button')].find(b=>b.textContent===${JSON.stringify('读取复核结果 '+args.assessmentTaskId)}).click()`);
    await until(`document.querySelector('#knowledge-dialog').textContent.includes(${JSON.stringify(args.stageApplied?'原意等价':'含义有变化')})`);
    assert.equal(await run("document.querySelector('#knowledge-dialog').textContent.includes('不是事实置信度')"),true);
    await run("[...document.querySelectorAll('#knowledge-dialog button')].find(b=>b.textContent==='查找执行任务').click()");
    await until(`[...document.querySelectorAll('#knowledge-dialog button')].some(b=>b.textContent===${JSON.stringify('读取执行回执 '+args.executionTaskId)})`);
    await run(`[...document.querySelectorAll('#knowledge-dialog button')].find(b=>b.textContent===${JSON.stringify('读取执行回执 '+args.executionTaskId)}).click()`);
    await until(`document.querySelector('#knowledge-dialog').textContent.includes(${JSON.stringify('原生回执记录：知识'+(args.stageApplied?'曾修改':'未修改'))})`);
    assert.equal(await run(`document.querySelector('#knowledge-dialog').textContent.includes(${JSON.stringify(args.stageApplied?'写入第 3 版':'未确认原意等价')})`),true);
    assert.equal(await run("document.querySelector('#knowledge-dialog').textContent.includes('不代表当前正文')"),true);
    if(capture){await run("[...document.querySelectorAll('#knowledge-dialog p')].find(p=>p.textContent.startsWith('原生回执记录：')).scrollIntoView({block:'center',behavior:'instant'})");await new Promise(resolve=>setTimeout(resolve,100));fs.writeFileSync(path.join(state,'adjustment-stages.png'),(await window.webContents.capturePage()).toPNG(),{flag:'wx'});}
   };
   await run(`document.querySelector('.kg-node[data-id="'+${JSON.stringify(args.adjustmentTaskEntityId)}+'"]')?.dispatchEvent(new MouseEvent('click',{bubbles:true}));`);
   await until("[...document.querySelectorAll('#knowledge-dialog button')].some(b=>b.textContent==='自动调整提案任务')");
   await run("[...document.querySelectorAll('#knowledge-dialog button')].find(b=>b.textContent==='自动调整提案任务').click()");
   await inspectTask();assert.equal(await run("document.querySelector('#knowledge-dialog').textContent.includes('按实体稳定 ID 筛选')"),true);
   await inspectStages();
   await run("document.querySelector('#knowledge-dialog').close();location.hash='memories'");
   await until("[...document.querySelectorAll('#view button')].some(b=>b.textContent==='自动调整提案任务')");
   await run("[...document.querySelectorAll('#view button')].find(b=>b.textContent==='自动调整提案任务').click()");await inspectTask();
   await inspectStages(true);
   if(args.scanTaskIds){
    const click=async label=>run(`[...document.querySelectorAll('#knowledge-dialog button')].find(b=>b.textContent===${JSON.stringify(label)}).click()`);
    await click('查看扫描与追补');
    for(const [phase,id] of Object.entries(args.scanTaskIds)){
     await run(`(()=>{const s=document.querySelector('select[aria-label="扫描阶段"]');s.value=${JSON.stringify(phase)};s.dispatchEvent(new Event('change',{bubbles:true}));})()`);
     await until(`[...document.querySelectorAll('#knowledge-dialog button')].some(b=>b.textContent===${JSON.stringify('查看扫描任务 '+id)})`);
     await click('查看扫描任务 '+id);
     await until("document.querySelector('#knowledge-dialog').textContent.includes('本次仅查看；不证明历史知识效果')");
     assert.equal(await run("document.querySelector('#knowledge-dialog').textContent.includes('报告内容及下游关联未经独立验证')"),phase==='planning');
     await click('核实扫描报告');
     await until("document.querySelector('#knowledge-dialog').textContent.includes('核实只证明这份历史分发报告')");
     assert.equal(await run("document.querySelector('#knowledge-dialog').textContent.includes('原生扫描报告已核实')"),phase==='planning');
     if(phase==='planning'){
      await run("[...document.querySelectorAll('#knowledge-dialog p')].find(p=>p.textContent.startsWith('核实只证明这份历史分发报告')).scrollIntoView({block:'center',behavior:'instant'})");await new Promise(resolve=>setTimeout(resolve,100));fs.writeFileSync(path.join(state,'adjustment-scans.png'),(await window.webContents.capturePage()).toPNG(),{flag:'wx'});
     }
    }
    await run("(()=>{const s=document.querySelector('select[aria-label=\"扫描任务状态\"]');s.value='failed';s.dispatchEvent(new Event('change',{bubbles:true}));})()");
    await until("document.querySelector('#knowledge-dialog').textContent.includes('本页没有匹配任务，不代表后台健康')");
    await run("(()=>{const s=document.querySelector('select[aria-label=\"扫描任务状态\"]');s.value='';s.dispatchEvent(new Event('change',{bubbles:true}));})()");
    await until(`[...document.querySelectorAll('#knowledge-dialog button')].some(b=>b.textContent===${JSON.stringify('查看扫描任务 '+args.scanTaskIds.execution)})`);
    await click('刷新扫描任务');
    await until(`[...document.querySelectorAll('#knowledge-dialog button')].some(b=>b.textContent===${JSON.stringify('查看扫描任务 '+args.scanTaskIds.execution)})`);
    await click('收起扫描与追补');assert.equal(await run("!!document.querySelector('select[aria-label=\"扫描阶段\"]')"),false);
    await click('查看扫描与追补');await until("!!document.querySelector('select[aria-label=\"扫描阶段\"]')");
    await click('收起扫描与追补');
   }

   await run("document.querySelector('#knowledge-dialog pre').scrollIntoView({block:'center'})");
   fs.writeFileSync(path.join(state,'adjustment-tasks.png'),(await window.webContents.capturePage()).toPNG(),{flag:'wx'});
   await run("document.querySelector('#knowledge-dialog').close()");
   await run("[...document.querySelectorAll('#view button')].find(b=>b.textContent==='详情与证据').click()");
   await until("[...document.querySelectorAll('#knowledge-dialog button')].some(b=>b.textContent==='自动调整提案任务')");
   await run("[...document.querySelectorAll('#knowledge-dialog button')].find(b=>b.textContent==='自动调整提案任务').click()");
   await until("document.querySelector('#knowledge-dialog').textContent.includes('此页没有匹配任务')||document.querySelector('#knowledge-dialog').textContent.includes('已读取本页任务')");
   assert.equal(await run("document.querySelector('#knowledge-dialog').textContent.includes('按知识稳定 ID 筛选')"),true);
   await run("document.querySelector('#knowledge-dialog').close()");
  }
  if(args.lockEditorEntityId){
   const field=label=>`document.querySelector('[aria-label="${label}"]')`;
   const enterLock=async()=>{await until("[...document.querySelectorAll('#knowledge-dialog button')].some(b=>b.textContent==='自动修改锁')");await run("[...document.querySelectorAll('#knowledge-dialog button')].find(b=>b.textContent==='自动修改锁').click()");await until(field('禁止自动修改此对象'));};
   const openEntityLock=async()=>{await run(`document.querySelector('.kg-node[data-id="'+${JSON.stringify(args.lockEditorEntityId)}+'"]')?.dispatchEvent(new MouseEvent('click',{bubbles:true}));`);await enterLock();};
   const submit=async(locked,reason,release=false)=>{await run(`${field('禁止自动修改此对象')}.checked=${locked};${field('锁修改原因')}.value=${JSON.stringify(reason)};${field('确认解除自动修改锁')}.checked=${release};document.querySelector('#knowledge-dialog form').requestSubmit();`);await until("!document.querySelector('#knowledge-dialog').open");};
   await openEntityLock();await submit(true,'Synthetic entity hold');
   await new Promise(resolve=>{window.webContents.once('did-finish-load',resolve);window.webContents.reloadIgnoringCache();});await until("document.querySelectorAll('.kg-node').length===3");
   await openEntityLock();assert.equal(await run(`${field('禁止自动修改此对象')}.checked`),true,'entity lock persisted');
   await submit(false,'Synthetic entity release',true);
   await run("location.hash='memories'");await until("[...document.querySelectorAll('button')].some(b=>b.textContent==='详情与证据')");
   const openAssertionLock=async()=>{await run("[...document.querySelectorAll('button')].find(b=>b.textContent==='详情与证据').click()");await enterLock();};
   await openAssertionLock();await submit(true,'Synthetic assertion hold');await openAssertionLock();
   assert.equal(await run(`${field('禁止自动修改此对象')}.checked`),true,'assertion lock persisted');
   fs.writeFileSync(path.join(state,'knowledge-lock.png'),(await window.webContents.capturePage()).toPNG(),{flag:'wx'});
   await run("document.querySelector('#knowledge-dialog').close()");
  }
  if(args.entityTaskId){
   const composite=!!args.compositeHistory,label=composite?'组合':'实体';
   const open=composite?'查看组合修改执行任务':'查看改名与改类型执行任务',heading=composite?'组合修改执行记录':'实体名称与类型执行记录';
   const receipt='读取'+label+'执行回执 ',refresh='刷新'+label+'执行关联',close='收起'+label+'执行记录';
   const click=async label=>run(`[...document.querySelectorAll('#knowledge-dialog button')].find(b=>b.textContent===${JSON.stringify(label)}).click()`);
   const waitButton=async label=>until(`[...document.querySelectorAll('#knowledge-dialog button')].some(b=>b.textContent===${JSON.stringify(label)})`);
   await run("location.hash='memories'");await until("[...document.querySelectorAll('#view button')].some(b=>b.textContent==='自动调整提案任务')");
   await run("[...document.querySelectorAll('#view button')].find(b=>b.textContent==='自动调整提案任务').click()");
   await waitButton('查看提案任务 '+args.entityPlanId);await click('查看提案任务 '+args.entityPlanId);
   await waitButton('查看独立复核任务');await click('查看独立复核任务');await waitButton('读取复核结果 '+args.entityAssessmentId);await click('读取复核结果 '+args.entityAssessmentId);
   await waitButton(open);await click(open);await waitButton(receipt+args.entityTaskId);await click(receipt+args.entityTaskId);
   if(args.entityPaging){
    assert.equal(await run(`[...document.querySelectorAll('#knowledge-dialog button')].filter(b=>b.textContent.startsWith(${JSON.stringify(receipt)})).length`),25);
    await click('下一页'+label+'执行关联');await until(`[...document.querySelectorAll('#knowledge-dialog button')].filter(b=>b.textContent.startsWith(${JSON.stringify(receipt)})).length===27`);await click(receipt+args.entityTaskId);
   }
   const expected=composite?(args.entityHeld?'当时整批保留，未执行修改。':'历史记录：实体曾修订；标签曾追加；名称别名曾追加。'):(args.entityHeld?'历史记录：当时未修改实体。':'历史记录：当时有实体修订。');await until(`document.querySelector('#knowledge-dialog').textContent.includes(${JSON.stringify(expected)})`);
   assert.equal(await run("document.querySelector('#knowledge-dialog').textContent.includes('这一段父关联及原生回执已核实')"),true);
   if(composite&&!args.entityHeld){assert.equal(await run("document.querySelector('#knowledge-dialog').textContent.includes('当时第 4 版')"),true);assert.equal(await run("document.querySelector('#knowledge-dialog').textContent.includes('名称别名 · 原第 0 版 → 当时第 1 版 · 新增 1 项')"),true);}
   await run(`[...document.querySelectorAll('#knowledge-dialog p')].find(p=>p.textContent===${JSON.stringify(expected)}).scrollIntoView({block:'center',behavior:'instant'})`);await new Promise(resolve=>setTimeout(resolve,100));fs.writeFileSync(path.join(state,'entity-history.png'),(await window.webContents.capturePage()).toPNG(),{flag:'wx'});
   await click(close);assert.equal(await run(`document.querySelector('#knowledge-dialog').textContent.includes(${JSON.stringify(heading)})`),false);await click(open);await waitButton(receipt+args.entityTaskId);await click(refresh);await waitButton(receipt+args.entityTaskId);await run("document.querySelector('#knowledge-dialog').close()");
  }
  if(args.adjustmentSettings){
   const field=label=>`document.querySelector('[aria-label="${label}"]')`;
   await run("location.hash='settings'");await until(field('自动调整阈值（0–1）'));
   await run(`${field('自动调整阈值（0–1）')}.value='.9';${field('自动追加名称别名')}.checked=false;${field('允许自动纠正实体名称')}.checked=true;${field('允许自动纠正实体类型')}.checked=true;${field('自动调整策略修改原因')}.value='Synthetic reviewed adjustment policy';[...document.querySelectorAll('button')].find(b=>b.textContent==='检查自动调整策略变更').click();`);
   await until("[...document.querySelectorAll('dialog[open] button')].some(b=>b.textContent==='确认保存')");
   assert.equal(await run("document.querySelector('dialog[open]').textContent.includes('原有规则')&&document.querySelector('dialog[open]').textContent.includes('拟保存规则')"),true,'complete adjustment review');
   await run("[...document.querySelectorAll('dialog[open] button')].find(b=>b.textContent==='确认保存').click()");
   await until(`!document.querySelector('dialog[open]')&&${field('自动追加名称别名')}?.checked===false`);
   await new Promise(resolve=>{window.webContents.once('did-finish-load',resolve);window.webContents.reloadIgnoringCache();});await until(field('自动调整阈值（0–1）'));
   assert.equal(await run(`${field('自动调整阈值（0–1）')}.value`),'.9'.replace(/^\./,'0.'));
   assert.equal(await run(`${field('自动追加名称别名')}.checked`),false);
   assert.equal(await run(`${field('自动追加标签')}.checked`),true);
   assert.equal(await run(`${field('允许自动纠正实体名称')}.checked`),true);
   assert.equal(await run(`${field('允许自动纠正实体类型')}.checked`),true);
   await run(`${field('自动调整阈值（0–1）')}.closest('section').scrollIntoView({block:'center'})`);
   fs.writeFileSync(path.join(state,'adjustment-settings.png'),(await window.webContents.capturePage()).toPNG(),{flag:'wx'});
  }
  assert.deepEqual(errors,[]);
  fs.writeFileSync(path.join(state,'report.json'),JSON.stringify({real_renderer:true,authenticated_login:true,node_drag_persisted:true,region_visibility_restored:true,region_radius_restored:true,revision_bound_identity_verified:!!args.retainedEntityId,name_aliases_saved_and_reloaded:!!args.nameAliasEntityId,adjustment_settings_saved_and_reloaded:!!args.adjustmentSettings,knowledge_locks_saved_and_reloaded:!!args.lockEditorEntityId,adjustment_tasks_read_only:!!args.adjustmentTaskId,adjustment_stages_read_only:!!args.assessmentTaskId,adjustment_scans_read_only:!!args.scanTaskIds,entity_history_read_only:!!args.entityTaskId,model_called:false,production_accessed:false}),{flag:'wx'});
  clearTimeout(timeout);window.destroy();app.exit(0);
 }catch(error){clearTimeout(timeout);console.error(error.name+': '+error.message);window?.destroy();app.exit(1);}
})();
