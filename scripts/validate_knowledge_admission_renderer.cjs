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
  await app.whenReady();const isolated=session.fromPartition('admission-fixture');
  const fingerprint=new X509Certificate(fs.readFileSync(args.certificate)).fingerprint256;
  isolated.setCertificateVerifyProc((request,done)=>done(request.hostname==='127.0.0.1'&&new X509Certificate(request.certificate.data).fingerprint256===fingerprint?0:-2));
  isolated.webRequest.onBeforeRequest((details,done)=>done({cancel:!details.url.startsWith(args.origin+'/')}));
  window=new BrowserWindow({width:1440,height:1100,show:false,webPreferences:{offscreen:true,session:isolated,nodeIntegration:false,contextIsolation:true,sandbox:true}});
  const run=code=>window.webContents.executeJavaScript(code,true);
  const until=async code=>{const end=Date.now()+15000;while(!await run(code)){if(Date.now()>end)throw Error('BROWSER_STATE_TIMEOUT: '+code+'; '+await run("JSON.stringify({message:document.querySelector('#message')?.textContent,error:document.querySelector('#login-error')?.textContent,view:document.querySelector('#view')?.textContent.slice(0,300)})"));await new Promise(resolve=>setTimeout(resolve,30));}};
  await window.loadURL(args.origin+(args.graph?'/#graph':'/#memories'));await until("!document.querySelector('#login').hidden");
  await run(`document.querySelector('[name=username]').value='admin';document.querySelector('[name=password]').value=${JSON.stringify(args.password)};document.querySelector('#login-form').requestSubmit();`);
  if(args.graph){
   await until("document.querySelector('.kg-edge.kg-admission-blocked')!==null");
   const edge=await run("(()=>{const e=document.querySelector('.kg-edge.kg-admission-blocked');return {label:e.textContent,id:e.dataset.id,candidate:e.classList.contains('kg-candidate')};})()");
   assert.ok(edge.label.includes('审核依据已失效'));assert.ok(edge.id.endsWith(':3'));assert.equal(edge.candidate,true);assert.ok(!edge.label.includes('已证实'));
   await run("document.querySelector('#knowledge-graph').scrollIntoView({block:'center'})");
   await until("document.querySelector('.kg-edge.kg-admission-blocked .kg-edge-floating-label').getAttribute('visibility')==='visible'");
   const labels=await run(`(()=>{const e=document.querySelector('.kg-edge.kg-admission-blocked'),label=e.querySelector('.kg-edge-floating-label').getBoundingClientRect(),notice=e.querySelector('.kg-edge-admission-label').getBoundingClientRect();
    const nodes=[...document.querySelectorAll('.kg-node')].filter(n=>[e.dataset.from,e.dataset.to].includes(n.dataset.id)).map(n=>n.getBoundingClientRect());
    const overlaps=r=>label.left<r.right&&label.right>r.left&&label.top<r.bottom&&label.bottom>r.top;
    return {visible:e.querySelector('.kg-edge-label').getAttribute('visibility'),text:e.querySelector('.kg-edge-floating-label').textContent,overlaps:nodes.some(overlaps)||overlaps(notice)};})()`);
   assert.equal(labels.visible,'hidden');assert.ok(labels.text.includes('uses'));assert.equal(labels.overlaps,false);
   const nodeBox=()=>run(`(()=>{const e=document.querySelector('.kg-edge.kg-admission-blocked'),node=[...document.querySelectorAll('.kg-node')].find(n=>n.dataset.id===e.dataset.from),other=[...document.querySelectorAll('.kg-node')].find(n=>n.dataset.id===e.dataset.to),r=node.getBoundingClientRect();return {x:Math.round(r.x+r.width/2),y:Math.round(r.y+r.height/2),direction:Number(node.dataset.x)>=Number(other.dataset.x)?1:-1};})()`);
   const drag=async(delta)=>{const p=await nodeBox();window.focus();for(const event of [{type:'mouseMove',x:p.x,y:p.y},{type:'mouseDown',x:p.x,y:p.y,button:'left',clickCount:1},{type:'mouseMove',x:p.x+delta,y:p.y,button:'left'},{type:'mouseUp',x:p.x+delta,y:p.y,button:'left',clickCount:1}]){window.webContents.sendInputEvent(event);await new Promise(resolve=>setTimeout(resolve,50));}};
   const direction=(await nodeBox()).direction;
   await drag(280*direction);await until("document.querySelector('.kg-edge.kg-admission-blocked .kg-edge-label').getAttribute('visibility')==='visible'");
   await drag(-280*direction);await until("document.querySelector('.kg-edge.kg-admission-blocked .kg-edge-floating-label').getAttribute('visibility')==='visible'");
   fs.writeFileSync(path.join(state,'graph.png'),(await window.webContents.capturePage()).toPNG(),{flag:'wx'});
   await run("document.querySelector('.kg-edge.kg-admission-blocked').dispatchEvent(new MouseEvent('click',{bubbles:true}))");
  }else{
   await until("document.querySelector('#view .knowledge-admission-blocked')!==null");
   await run(`(()=>{const box=document.querySelector('#view .knowledge-admission-blocked');const row=box.closest('tr');[...row.querySelectorAll('button')].find(b=>b.textContent==='详情与证据').click();})()`);
  }
  await until("document.querySelector('dialog[open] .knowledge-admission-blocked')!==null");
  const visible=await run("document.querySelector('dialog[open]').textContent");
  for(const label of args.graph?['第 3 版依赖的第 2 版','修正候选知识（L2）','保存新版本']:['第 3 版依赖的第 2 版','已记录置信度 1','非当前可用性证明'])assert.ok(visible.includes(label),label);
  assert.ok(await run("document.querySelector('#connection').textContent.includes('已认证')"));
  fs.writeFileSync(path.join(state,'admission.png'),(await window.webContents.capturePage()).toPNG(),{flag:'wx'});
  clearTimeout(timeout);window.destroy();app.exit(0);
 }catch(error){clearTimeout(timeout);console.error(error.name+': '+error.message);window?.destroy();app.exit(1);}
})();
