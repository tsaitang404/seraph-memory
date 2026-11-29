// Opt-in isolated renderer test; never opens the user's Trilium application.
const {app,BrowserWindow,session}=require('electron');
const fs=require('node:fs');
const path=require('node:path');
const http=require('node:http');
const crypto=require('node:crypto');
const state=fs.realpathSync(process.argv.at(-1));
const root=path.resolve(__dirname,'../..');
if(!state.startsWith(path.join(root,'artifacts')+path.sep)
    ||(fs.statSync(state).mode&0o777)!==0o700||fs.statSync(state).uid!==process.getuid())throw new Error('PRIVATE_DIRECTORY_REQUIRED');
app.setPath('userData',path.join(state,'renderer-profile'));
app.setPath('crashDumps',path.join(state,'crashes'));
app.disableHardwareAcceleration();
const assets='/usr/lib/triliumnext/app.asar/public';
if(crypto.createHash('sha256').update(fs.readFileSync(assets+'/src/src-DuxYjzQP.js')).digest('hex')
    !=='8a4500d4e6f123d6ddc24b341e9d7a93bbf5897e9b3e70afebf100c509b550cc')process.exit(1);
let server,window,timer;
const finish=(code)=>{clearTimeout(timer);window?.destroy();server?.closeAllConnections();server?.close();app.exit(code);};
app.whenReady().then(async()=>{
    const fixture=fs.readFileSync(path.join(state,'input.html'),'utf8');
    server=http.createServer(async(req,res)=>{
        if(req.url==='/result'&&req.method==='POST'){
            const chunks=[];let size=0;
            for await(const chunk of req){size+=chunk.length;if(size>4194304){res.writeHead(413).end();return finish(1);}chunks.push(chunk);}
            const result=JSON.parse(Buffer.concat(chunks).toString());
            res.end('ok');
            if(result.error){console.log(JSON.stringify({code:'EDITOR_FAILED',error:String(result.error).slice(0,180)}));return finish(1);}
            fs.writeFileSync(path.join(state,'output.html'),result.html,{mode:0o600,flag:'wx'});
            console.log(JSON.stringify({status:'passed',scope:'installed_editor_minimal_config',online_accessed:false}));
            return finish(0);
        }
        if(req.url==='/'){
            res.setHeader('Content-Type','text/html; charset=utf-8');
            res.end('<!doctype html><meta charset="utf-8"><div id="editor"></div><script type="module">'
                +'try {const {n:Editor}=await import("/src/src-DuxYjzQP.js");'
                +'const editor=await Editor.create(document.querySelector("#editor"),{licenseKey:"GPL",toolbar:[]});'
                +'editor.setData('+JSON.stringify(fixture).replaceAll('<','\\u003c')+');'
                +'const html=editor.getData();await editor.destroy();'
                +'await fetch("/result",{method:"POST",body:JSON.stringify({html})});'
                +'}catch(error){await fetch("/result",{method:"POST",body:JSON.stringify({error:error.message})});}'
                +'</script>');return;
        }
        const relative=new URL(req.url,'http://localhost').pathname;
        const target=path.resolve(assets,'.'+relative);
        if(!target.startsWith(assets+path.sep)){res.writeHead(404).end();return;}
        try{const data=fs.readFileSync(target);res.setHeader('Content-Type',target.endsWith('.js')?'application/javascript':target.endsWith('.css')?'text/css':'application/octet-stream');res.end(data);}
        catch{res.writeHead(404).end();}
    });
    await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
    const origin='http://127.0.0.1:'+server.address().port;
    const isolated=session.fromPartition('seraph-editor-fixture');
    isolated.webRequest.onBeforeRequest((details,callback)=>callback({cancel:!details.url.startsWith(origin+'/')}));
    window=new BrowserWindow({show:false,webPreferences:{session:isolated,nodeIntegration:false,contextIsolation:true,sandbox:true}});
    timer=setTimeout(()=>{console.log(JSON.stringify({code:'EDITOR_TIMEOUT'}));finish(1);},20000);
    await window.loadURL(origin+'/');
}).catch(()=>{console.log(JSON.stringify({code:'EDITOR_START_FAILED'}));finish(1);});
