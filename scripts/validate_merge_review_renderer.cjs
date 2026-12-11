// Isolated production browser flow. All writes target the synthetic loopback fixture.
const {app,BrowserWindow,session}=require('electron');
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const {X509Certificate}=require('node:crypto');
(async()=>{
 const args=JSON.parse(fs.readFileSync(process.argv.at(-1),'utf8')),root=path.resolve(__dirname,'..'),state=fs.realpathSync(args.state);
 if(!state.startsWith(path.join(root,'artifacts')+path.sep)||(fs.statSync(state).mode&0o777)!==0o700)process.exit(2);
 app.setPath('userData',path.join(state,'browser'));app.setPath('crashDumps',path.join(state,'crashes'));app.disableHardwareAcceleration();
 let window;const timeout=setTimeout(()=>app.exit(3),45000);
 try{
  await app.whenReady();const isolated=session.fromPartition('merge-review-fixture');
  const fingerprint=new X509Certificate(fs.readFileSync(args.certificate)).fingerprint256;
  isolated.setCertificateVerifyProc((request,done)=>done(request.hostname==='127.0.0.1'&&new X509Certificate(request.certificate.data).fingerprint256===fingerprint?0:-2));
  isolated.webRequest.onBeforeRequest((details,done)=>done({cancel:!details.url.startsWith(args.origin+'/')}));
  window=new BrowserWindow({width:1440,height:1100,show:false,webPreferences:{offscreen:true,session:isolated,nodeIntegration:false,contextIsolation:true,sandbox:true}});
  const run=code=>window.webContents.executeJavaScript(code,true);
  const until=async code=>{const end=Date.now()+15000;while(!await run(code)){if(Date.now()>end)throw Error('BROWSER_STATE_TIMEOUT: '+code+'; '+await run("document.querySelector('#message')?.textContent"));await new Promise(resolve=>setTimeout(resolve,30));}};
  const click=async(label,selector='dialog[open]')=>run(`(()=>{const root=document.querySelector(${JSON.stringify(selector)}),b=[...root.querySelectorAll('button')].find(b=>b.textContent===${JSON.stringify(label)});if(!b)throw Error('BUTTON_MISSING');b.click();})()`);
  const fill=(label,value)=>run(`(()=>{const n=[...document.querySelectorAll('dialog[open] [aria-label]')].find(n=>n.getAttribute('aria-label')===${JSON.stringify(label)});if(!n)throw Error('FIELD_MISSING');if(n.type==='checkbox')n.checked=${JSON.stringify(value)};else n.value=${JSON.stringify(value)};n.dispatchEvent(new Event('input',{bubbles:true}));})()`);
  await window.loadURL(args.origin+'/#graph');await until("!document.querySelector('#login').hidden");
  await run(`document.querySelector('[name=username]').value='admin';document.querySelector('[name=password]').value=${JSON.stringify(args.password)};document.querySelector('#login-form').requestSubmit();`);
  await until("document.querySelector('#app')?.hidden===false&&[...document.querySelectorAll('#view button')].some(b=>b.textContent==='实体合并')");
  await click('实体合并','#view');await until("[...document.querySelectorAll('dialog[open] button')].some(b=>b.textContent==='设为待合并对象')");
  for(const [id,label] of [[args.sourceId,'设为待合并对象'],[args.targetId,'设为保留对象']])await run(`(()=>{const card=[...document.querySelectorAll('dialog[open] article')].find(c=>[...c.querySelectorAll('p')].some(n=>n.textContent===${JSON.stringify(id)}));if(!card)throw Error('ENTITY_MISSING');[...card.querySelectorAll('button')].find(b=>b.textContent===${JSON.stringify(label)}).click();})()`);
  await click('读取合并影响');const sourceLabel='审核来源编号 · '+args.assertionId;
  await until(`!![...document.querySelectorAll('dialog[open] input')].find(n=>n.getAttribute('aria-label')===${JSON.stringify(sourceLabel)})`);
  await click('读取这条知识原文');await until("document.querySelector('dialog[open]').textContent.includes('Synthetic fixed counterpart relation')");
  await fill(sourceLabel,args.reviewSource);await click('读取这条审核来源');await until("document.querySelector('dialog[open]').textContent.includes('已读取来源及核实状态')");
  await fill('保留旧版本固定含义与原始身份键',true);await click('重新核对逐条审核');
  const identityReady="!![...document.querySelectorAll('dialog[open] input')].find(n=>n.getAttribute('aria-label')==='已有合并依据编号')";await until(identityReady);
  await fill(sourceLabel,'changed');await fill(sourceLabel,args.reviewSource);
  assert.equal(await run("[...document.querySelectorAll('dialog[open] button')].find(b=>b.textContent==='确认合并实体').disabled"),true);
  await click('重新核对逐条审核');await until(identityReady);
  await fill('已有合并依据编号',args.identitySource);await click('读取依据原文与核实状态');await until("document.querySelector('dialog[open]').textContent.includes('这是已核实的独立来源')");
  await fill('合并原因（请勿填写凭据）','Synthetic browser reviewed identity merge');await fill('已核对方向、依据和笔记保留范围，确认是同一真实对象',true);
  await run("document.querySelector('dialog[open]').scrollTop=0");fs.writeFileSync(path.join(state,'review.png'),(await window.webContents.capturePage()).toPNG(),{flag:'wx'});
  await click('确认合并实体');await until("document.querySelector('dialog[open]').textContent.includes('合并历史回执')");
  assert.ok(!await run("document.querySelector('dialog[open]').textContent.includes('提交结果尚未核实')"));
  fs.writeFileSync(path.join(state,'receipt.png'),(await window.webContents.capturePage()).toPNG(),{flag:'wx'});
  clearTimeout(timeout);window.destroy();app.exit(0);
 }catch(error){clearTimeout(timeout);console.error(error.name+': '+error.message);window?.destroy();app.exit(1);}
})();
