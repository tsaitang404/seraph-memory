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
  await app.whenReady();const isolated=session.fromPartition('historical-review-fixture'),fingerprint=new X509Certificate(fs.readFileSync(args.certificate)).fingerprint256;
  isolated.setCertificateVerifyProc((request,done)=>{const matches=new X509Certificate(request.certificate.data).fingerprint256===fingerprint;if(request.hostname!=='127.0.0.1'||!matches)process.stderr.write(JSON.stringify({certificate_host:request.hostname,expected_fixture_certificate:matches})+'\n');done(request.hostname==='127.0.0.1'&&matches?0:-2);});
  isolated.webRequest.onBeforeRequest((details,done)=>done({cancel:!details.url.startsWith(args.origin+'/')}));
  window=new BrowserWindow({width:1440,height:1100,show:false,webPreferences:{offscreen:true,session:isolated,nodeIntegration:false,contextIsolation:true,sandbox:true}});
  const run=code=>window.webContents.executeJavaScript(code,true);
  const until=async code=>{const end=Date.now()+16000;while(!await run(code)){if(Date.now()>end)throw Error('BROWSER_STATE_TIMEOUT: '+code+'; '+await run("JSON.stringify({message:document.querySelector('#message')?.textContent,dialog:document.querySelector('dialog[open]')?.textContent?.slice(0,1800)})"));await new Promise(r=>setTimeout(r,25));}};
  const exists=label=>`[...document.querySelectorAll('button')].some(b=>!b.disabled&&b.textContent===${JSON.stringify(label)})`;
  const click=async label=>{await until(exists(label));await run(`[...document.querySelectorAll('button')].filter(b=>b.textContent===${JSON.stringify(label)}).at(-1).click()`);};
  const contains=s=>`document.querySelector('dialog[open]')?.textContent.includes(${JSON.stringify(s)})`;
  const set=async(label,value)=>run(`{const n=[...document.querySelectorAll('dialog[open] input,dialog[open] textarea')].find(n=>n.getAttribute('aria-label')===${JSON.stringify(label)});n.value=${JSON.stringify(value)};n.dispatchEvent(new Event('input',{bubbles:true}));}`);
  const check=async label=>run(`[...document.querySelectorAll('dialog[open] input')].find(n=>n.getAttribute('aria-label')===${JSON.stringify(label)}).checked=true`);
  const reload=()=>new Promise(r=>{window.webContents.once('did-finish-load',r);window.webContents.reloadIgnoringCache();});

  await window.loadURL(args.origin+'/#memories');await until("!document.querySelector('#login').hidden");
  await run(`document.querySelector('[name=username]').value='admin';document.querySelector('[name=password]').value=${JSON.stringify(args.password)};document.querySelector('#login-form').requestSubmit()`);
  await until(exists('历史复核与采信恢复'));await click('历史复核与采信恢复');await until(exists('查看历史报告'));
  await click('查看历史报告');await until(contains('仅为提案'));
  await click('独立审核历史提案');await until(exists('提交独立历史审核'));
  await run("[...document.querySelectorAll('select')].find(n=>n.getAttribute('aria-label')==='独立审核结论').value='verified'");
  await set('独立审核置信度','.8');await set('审核依据（不要填写凭据）','Independent synthetic browser assessment');
  await check(`采用证据 ${args.source} 第 1 版`);await check('已核对历史正文、端点解释和来源原文');
  await click(`查看来源原文 ${args.source} 第 1 版`);await until("document.querySelector('dialog[open] pre')");
  await click('提交独立历史审核');await until(contains('历史回执'));
  await click('预览历史采信恢复');await until(exists('确认恢复历史采信'));
  await set('恢复采信依据（不要填写凭据）','Explicit synthetic historical acceptance restoration');await check('确认恢复该旧修订的采信');
  await click('确认恢复历史采信');await until(contains('acceptance_restored'));
  assert.equal(await run("document.querySelector('dialog[open]').textContent.includes('历史回执')"),true);
  fs.writeFileSync(path.join(state,'history.png'),(await window.webContents.capturePage()).toPNG());
  await run("document.querySelector('dialog[open]').close()");
  await reload();await until(exists('历史复核与采信恢复'));await click('历史复核与采信恢复');await until(exists('预览历史采信恢复'));
  await click('预览历史采信恢复');await until(contains('尚不能恢复采信'));
  fs.writeFileSync(path.join(state,'report.json'),JSON.stringify({real_authenticated_renderer:true,historical_resolution:true,explicit_restoration:true,reload_guards_repeat_restoration:true}));
 }catch(error){process.stderr.write(String(error.stack||error)+'\n');clearTimeout(timeout);app.exit(1);return;}
 finally{if(window&&!window.isDestroyed())window.destroy();}
 clearTimeout(timeout);app.exit(0);
})().catch(()=>app.exit(2));
