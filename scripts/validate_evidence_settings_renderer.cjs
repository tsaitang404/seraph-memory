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
  await app.whenReady();const isolated=session.fromPartition('evidence-settings-fixture');
  const fingerprint=new X509Certificate(fs.readFileSync(args.certificate)).fingerprint256;
  isolated.setCertificateVerifyProc((request,done)=>done(request.hostname==='127.0.0.1'&&new X509Certificate(request.certificate.data).fingerprint256===fingerprint?0:-2));
  isolated.webRequest.onBeforeRequest((details,done)=>done({cancel:!details.url.startsWith(args.origin+'/')}));
  window=new BrowserWindow({width:1440,height:1100,show:false,webPreferences:{offscreen:true,session:isolated,nodeIntegration:false,contextIsolation:true,sandbox:true}});
  const run=code=>window.webContents.executeJavaScript(code,true);
  const until=async code=>{const end=Date.now()+15000;while(!await run(code)){if(Date.now()>end)throw Error('BROWSER_STATE_TIMEOUT: '+code+'; '+await run("JSON.stringify({message:document.querySelector('#message')?.textContent,error:document.querySelector('#login-error')?.textContent,view:document.querySelector('#view')?.textContent.slice(0,300)})"));await new Promise(resolve=>setTimeout(resolve,30));}};
  await window.loadURL(args.origin+'/#settings');await until("!document.querySelector('#login').hidden");
  await run(`document.querySelector('[name=username]').value='admin';document.querySelector('[name=password]').value=${JSON.stringify(args.password)};document.querySelector('#login-form').requestSubmit();`);
  const click=async label=>{await until("[...document.querySelectorAll('button')].some(b=>b.textContent==="+JSON.stringify(label)+"&&!b.disabled)");await run("[...document.querySelectorAll('button')].find(b=>b.textContent==="+JSON.stringify(label)+").click()");};
  const field=label=>`document.querySelector('[aria-label="${label}"]')`;
  await until(field('启用自动追加已验证证据'));
  assert.equal(await run(field('启用自动追加已验证证据')+'.checked'),false);
  await run(field('启用自动追加已验证证据')+'.checked=true;'+field('证据追加阈值（0–1）')+".value='.96';"+field('证据追加前查实阈值（0–1）')+".value='.7';"+field('证据追加策略修改原因')+".value='Synthetic reviewed settings';");
  await click('检查证据追加策略变更');await until("document.querySelector('dialog[open]')?.textContent.includes('拟保存规则')");
  const visible=await run("document.querySelector('dialog[open]').textContent");
  for(const label of ['原有规则','自动追加：关闭','自动追加：开启','0.96','0.7','第 0 版'])assert.ok(visible.includes(label),label);
  await click('确认保存');await until("!document.querySelector('dialog[open]')&&document.querySelector('#view')?.textContent.includes('策略第 1 版')");
  await window.reload();await until(field('启用自动追加已验证证据'));
  assert.equal(await run(field('启用自动追加已验证证据')+'.checked'),true);
  assert.equal(await run(field('证据追加阈值（0–1）')+'.value'),'0.96');
  assert.equal(await run(field('自动请求 Agent 查实')+'.checked'),true);
  await run(field('启用自动追加已验证证据')+".closest('section').scrollIntoView({block:'center'});");
  await run("new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)))");
  fs.writeFileSync(path.join(state,'settings.png'),(await window.webContents.capturePage()).toPNG(),{flag:'wx'});
  // A concurrent native save must not be overwritten by this stale form.
  await run(field('证据追加阈值（0–1）')+".value='.99';"+field('证据追加策略修改原因')+".value='Stale synthetic form';");
  await click('检查证据追加策略变更');await until("document.querySelector('dialog[open]')");
  const concurrent=await run(`(async()=>{const identity=await (await fetch('/api/session')).json();const scopes=await (await fetch('/api/scopes')).json();const response=await fetch('/api/call',{method:'POST',headers:{'Content-Type':'application/json','X-CSRF-Token':identity.csrf},body:JSON.stringify({name:'evidence_append_policy_configure',arguments:{scope_id:scopes.items[0].id,values:{enabled:false,append_at:.97,confirm_below:.7},expected_revision:1,reason:'Concurrent synthetic settings',operation_id:crypto.randomUUID()}})});return response.status;})()`);
  assert.equal(concurrent,200);await click('确认保存');
  await until("document.querySelector('dialog[open]')?.textContent.includes('本次没有覆盖')");
  assert.equal(await run(field('证据追加阈值（0–1）')+'.value'),'.99');
  await click('放弃未保存表单并重新读取设置');
  await until(field('启用自动追加已验证证据')+"&&!"+field('启用自动追加已验证证据')+".checked&&"+field('证据追加阈值（0–1）')+".value==='0.97'");
  clearTimeout(timeout);window.destroy();app.exit(0);
 }catch(error){clearTimeout(timeout);console.error(error.name+': '+error.message);window?.destroy();app.exit(1);}
})();
