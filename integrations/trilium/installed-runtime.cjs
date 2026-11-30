// Explicit installed-package Core test. Never reads an existing Trilium database.
const fs = require('node:fs');
const path = require('node:path');
const crypto = require('node:crypto');
const {AsyncLocalStorage} = require('node:async_hooks');
const assert = require('node:assert/strict');
const {pathToFileURL}=require('node:url');
const testModuleRoot=process.env.SERAPH_TRILIUM_TEST_MODULE_DIR||__dirname;
const companionModule=file=>import(pathToFileURL(path.join(testModuleRoot,file)).href);
const testPythonPath=(root,tests=false)=>[process.env.SERAPH_PLATFORM_TEST_SITE,root,
    ...(tests?[path.join(root,'tests')]:[])].filter(Boolean).join(path.delimiter);

const PINNED = {
    'chunks/chunk-P3M4PK4N.mjs':'6fd2cf5859b3282ff7266237d42d54819b3a4a59e9b0e6d64310f9928dcf2b78',
    'chunks/chunk-BGX44GYP.mjs':'144a88adcb182b1289f49f02b12defc33c598de67ba0768d9eebf5f89712008e',
    'chunks/chunk-JT7SVQEP.mjs':'4f66718bbb854dc71aa1dd8cfdb2b74a26343abe110b038cd2b8d9de79078581'
};

async function main() {
    const root = path.resolve(__dirname,'../..');
    const state = fs.realpathSync(process.argv[2]);
    if (!state.startsWith(path.join(root,'artifacts')+path.sep) || (fs.statSync(state).mode & 0o777) !== 0o700
        || fs.statSync(state).uid !== process.getuid()) {
        throw new Error('PRIVATE_TEST_DIRECTORY_REQUIRED');
    }
    process.env.TRILIUM_DATA_DIR = path.join(state,'data');
    process.env.TRILIUM_RESOURCE_DIR = '/usr/lib/triliumnext/app.asar/assets';
    process.env.TRILIUM_UNIT_TEST = '1';
    const asar = '/usr/lib/triliumnext/app.asar';
    const pkg = JSON.parse(fs.readFileSync(asar+'/package.json','utf8'));
    if (pkg.version !== '0.107.0') throw new Error('PINNED_PACKAGE_REQUIRED');
    for (const [file,hash] of Object.entries(PINNED)) {
        if (crypto.createHash('sha256').update(fs.readFileSync(asar+'/'+file)).digest('hex') !== hash) {
            throw new Error('PINNED_BUNDLE_REQUIRED');
        }
    }
    const packed = await import(asar+'/chunks/chunk-BGX44GYP.mjs');
    packed.lf(); // Pinned bundle's BNote initializer; native source remains unchanged.
    const core = await import(asar+'/chunks/chunk-JT7SVQEP.mjs');
    const Database = require(asar+'/node_modules/better-sqlite3');
    const reopen = process.argv[3] === '--reopen';
    const databasePath = path.join(state,'runtime.db');
    if (!reopen && fs.existsSync(databasePath)) throw new Error('TEST_DATABASE_ALREADY_EXISTS');
    const db = new Database(databasePath,reopen?{readonly:true,fileMustExist:true}:{});
    const schema = fs.readFileSync(asar+'/assets/schema.sql','utf8');
    if (!reopen) {db.pragma('journal_mode=WAL'); db.exec(schema);}
    const storage = new AsyncLocalStorage();
    const executionContext = {
        init: fn => storage.run(new Map(storage.getStore()||[]),fn),
        get: key => storage.getStore()?.get(key),
        set: (key,value) => {if (!storage.getStore()) throw new Error('CONTEXT_REQUIRED'); storage.getStore().set(key,value);},
        reset: () => storage.disable()
    };
    const nativeCrypto = {
        createHash: (algorithm,content) => crypto.createHash(algorithm).update(content).digest(),
        randomBytes: count => crypto.randomBytes(count),
        randomString: count => crypto.randomBytes(count).toString('hex').slice(0,count),
        constantTimeCompare: (a,b) => a.length === b.length && crypto.timingSafeEqual(Buffer.from(a),Buffer.from(b)),
        base64Encode: value => Buffer.from(value).toString('base64'),
        base64Decode: value => Buffer.from(value,'base64'),
        createCipheriv: (...args) => crypto.createCipheriv(...args),
        createDecipheriv: (...args) => crypto.createDecipheriv(...args),
        hmac: (secret,value) => crypto.createHmac('sha256',secret).update(value).digest('hex'),
        scrypt: (password,salt,count,options) => new Promise((resolve,reject) => crypto.scrypt(password,salt,count,options||{},(error,result)=>error?reject(error):resolve(result)))
    };
    const translators = await import(asar+'/chunks/i18n-2GGVUNBW.mjs');
    let contextModule,loader,entityChanges;
    await core.L({dbConfig:{provider:db,isReadOnly:reopen,
        onTransactionCommit(){contextModule?.getAndClearEntityChangeIds();},
        onTransactionRollback(){
            if (contextModule?.getAndClearEntityChangeIds().length) loader.load();
            entityChanges?.recalculateMaxEntityChangeId();
        }},
        executionContext,crypto:nativeCrypto,zip:{},zipExportProviderFactory(){throw new Error('UNUSED_ZIP');},
        translations:translators.initializeTranslations,schema,platform:{},backup:{scheduleBackups(){}},image:{},
        config:{General:{readOnly:reopen},Security:{backendScriptingEnabled:!reopen}}});
    const values = Object.entries(packed);
    const Note = values.find(([,value]) => typeof value === 'function' && value.name === 'KE')?.[1];
    const becca = values.find(([,value]) => value && typeof value==='object' && typeof value.getNote==='function')?.[1];
    contextModule = values.find(([,value]) => value && typeof value.getAndClearEntityChangeIds==='function')?.[1];
    entityChanges = values.find(([,value]) => value && typeof value.recalculateMaxEntityChangeId==='function')?.[1];
    const loaderModule = await import(asar+'/chunks/chunk-2W6K2PCK.mjs');
    loader = loaderModule.h;
    assert(Note && becca && contextModule && entityChanges && typeof loader?.load==='function');
    const sql = (await import(asar+'/chunks/chunk-JYG4E6QI.mjs')).b();
    const fixture = JSON.parse(fs.readFileSync(path.join(state,'fixture.json'),'utf8'));
    const {createConditionalNoteHandler} = await companionModule('conditional-note.mjs');
    if (reopen) {
        executionContext.init(()=>{
            loader.load();
            assert.equal(becca.getNote('fixtureNote').getContent(),fs.readFileSync(path.join(state,'final.html'),'utf8'));
            const attachments=becca.getNote('fixtureNote').getAttachments();
            assert.equal(attachments.length,1);
            assert.equal(String(attachments[0].getContent()),'Synthetic attachment');
            console.log(JSON.stringify({status:'passed',scope:'installed_core_reopen_readonly',
                restart_data_restored:true,attachment_preserved:true,online_accessed:false}));
        });
        db.close();
        return;
    }
    await executionContext.init(async () => {
        let note,attachment;
        sql.transactional(()=>{
            new Note({noteId:'root',title:'root',type:'text',mime:'text/html'}).save().setContent('');
            note = new Note({noteId:'fixtureNote',title:'Synthetic fixture',type:'text',mime:'text/html'}).save();
            attachment = note.saveAttachment({role:'file',mime:'text/plain',title:'Fixture.txt',content:'Synthetic attachment'});
        });
        const original = fixture.original.replaceAll('ATTACHMENT_ID',attachment.attachmentId);
        const desired = fixture.desired.replaceAll('ATTACHMENT_ID',attachment.attachmentId);
        sql.transactional(()=>note.setContent(original));
        assert.equal(note.getContent(),original);
        packed.Xe(); // Pinned native BackendScriptApi initializer.
        const api = new packed.We(note,{startNote:note,originEntity:note});
        // Synthetic credentials exist only in this disposable database. Resolve
        // them through the real BackendScriptApi and Becca cache, not a mock.
        const secret='synthetic-runtime-fixture-123456789';
        const tokenHash=crypto.createHash('sha256').update(secret).digest('base64');
        db.prepare('INSERT INTO etapi_tokens (etapiTokenId,name,tokenHash,utcDateCreated,utcDateModified) VALUES (?,?,?,?,?)')
            .run('fixtureToken','Synthetic fixture',tokenHash,new Date().toISOString(),new Date().toISOString());
        loader.load();
        const {createEtapiAuthorizer}=await companionModule('etapi-auth.mjs');
        const authorize=createEtapiAuthorizer({api,cryptoApi:crypto.webcrypto});
        const headers={authorization:'Bearer fixtureToken_'+secret};
        assert.equal(await authorize({headers}),true);
        assert.equal(await authorize({headers:{authorization:'Bearer '+secret}}),true);
        assert.equal(await authorize({headers:{authorization:'Bearer fixtureToken_wrong-synthetic-secret'}}),false);
        const token=api.getEtapiToken('fixtureToken');
        sql.transactional(()=>token.markAsDeletedSimple());
        assert.equal(await authorize({headers}),false);
        // Restore only the disposable fixture to exercise authenticated writes.
        db.prepare('UPDATE etapi_tokens SET isDeleted=0 WHERE etapiTokenId=?').run('fixtureToken');
        loader.load();
        assert.equal(await authorize({headers}),true);
        const make = (targetApi=api) => createConditionalNoteHandler({api:targetApi,
            authorize,allowedNoteIds:['fixtureNote'],runtimeVerified:true});
        const {buildScriptModule}=await companionModule('script-module.mjs');
        let scriptNote;
        sql.transactional(()=>{
            scriptNote=new Note({noteId:'fixtureScript',title:'Synthetic module',type:'code',
                mime:'application/javascript;env=backend'}).save();
        });
        scriptNote.setContent(await buildScriptModule({allowedNoteIds:['fixtureNote']}));
        const scriptRunner=Object.values(packed).find(value=>value&&typeof value==='object'
            &&typeof value.executeNote==='function'&&typeof value.executeScript==='function');
        assert(scriptRunner,'NATIVE_SCRIPT_RUNNER_REQUIRED');
        const gated=scriptRunner.executeNote(scriptNote,{startNote:scriptNote});
        assert.equal((await gated.handle({method:'POST',headers,body:{action:'capabilities'}})).body.write_enabled,false);
        scriptNote.setContent(await buildScriptModule({allowedNoteIds:['fixtureNote','syntheticOnly'],
            writableNoteIds:['syntheticOnly'],runtimeVerified:true}));
        const restricted=scriptRunner.executeNote(scriptNote,{startNote:scriptNote});
        const beforeScopeCheck=db.prepare('SELECT COUNT(*) AS n FROM entity_changes').get().n;
        assert.equal((await restricted.handle({method:'POST',headers,body:{action:'observe',note_id:'fixtureNote'}})).status,200);
        assert.equal((await restricted.handle({method:'POST',headers,body:{action:'compare_replace',note_id:'fixtureNote',
            expected_blob_id:note.blobId,expected_content:original,content:desired}})).status,403);
        assert.equal(note.getContent(),original);
        assert.equal(db.prepare('SELECT COUNT(*) AS n FROM entity_changes').get().n,beforeScopeCheck);
        scriptNote.setContent(await buildScriptModule({allowedNoteIds:['fixtureNote'],runtimeVerified:true}));
        const loaded=scriptRunner.executeNote(scriptNote,{startNote:scriptNote});
        assert.equal(typeof loaded?.handle,'function');
        assert.equal((await loaded.handle({method:'POST',headers,body:{action:'capabilities'}})).body.write_enabled,true);
        assert.equal((await loaded.handle({method:'POST',headers:{authorization:'Bearer invalid'},body:{action:'capabilities'}})).status,401);
        const request = {method:'POST',headers,body:{action:'compare_replace',note_id:'fixtureNote',
            expected_blob_id:note.blobId,expected_content:original,content:desired}};
        const disabled = createConditionalNoteHandler({api,authorize:async()=>true,allowedNoteIds:['fixtureNote']});
        assert.equal((await disabled(request)).status,503);
        assert.equal(becca.getNote('fixtureNote').getContent(),original);
        const handler = loaded.handle;
        const {createCompanionHttpHandler}=await companionModule('http-handler.mjs');
        const http=require('node:http');
        const transport=createCompanionHttpHandler({authorize,handle:handler});
        const server=http.createServer((req,res)=>executionContext.init(()=>transport(req,res)));
        server.requestTimeout=5000;
        server.headersTimeout=5000;
        await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
        const send=(body,credential=headers.authorization)=>new Promise((resolve,reject)=>{
            const text=JSON.stringify(body);
            const req=http.request({host:'127.0.0.1',port:server.address().port,method:'POST',
                headers:{authorization:credential,'content-type':'application/json',
                    'content-length':Buffer.byteLength(text)}},res=>{
                let payload='';res.on('data',chunk=>payload+=chunk);
                res.on('end',()=>{try{resolve({status:res.statusCode,body:JSON.parse(payload)});}catch{reject(new Error('HTTP_RESULT_INVALID'));}});
            });
            req.setTimeout(5000,()=>req.destroy(new Error('HTTP_TEST_TIMEOUT')));
            req.on('error',reject);req.end(text);
        });
        try{
            const beforeHttp=db.prepare('SELECT COUNT(*) AS n FROM entity_changes').get().n;
            assert.equal((await send(request.body,'Bearer invalid')).status,401);
            assert.equal(db.prepare('SELECT COUNT(*) AS n FROM entity_changes').get().n,beforeHttp);
            assert.equal((await send({action:'capabilities'})).body.write_enabled,true);
            assert.equal((await send(request.body)).body.state,'updated');
            const afterHttp=db.prepare('SELECT COUNT(*) AS n FROM entity_changes').get().n;
            assert.equal((await send(request.body)).body.state,'already_current');
            assert.equal(db.prepare('SELECT COUNT(*) AS n FROM entity_changes').get().n,afterHttp);
            sql.transactional(()=>api.getEtapiToken('fixtureToken').markAsDeletedSimple());
            assert.equal((await send({action:'capabilities'})).status,401);
        }finally{
            server.closeAllConnections();
            await new Promise(resolve=>server.close(resolve));
        }
        // Restore only this fixture for the remaining direct rollback checks.
        db.prepare('UPDATE etapi_tokens SET isDeleted=0 WHERE etapiTokenId=?').run('fixtureToken');
        loader.load();
        // Reproduce the installed server's actual text/json parser order.
        const express=(await import(asar+'/chunks/chunk-P3M4PK4N.mjs')).x();
        const app=express();
        app.disable('x-powered-by');
        app.use(express.text({limit:'500mb'}));
        app.use(express.json({limit:'500mb'}));
        const routeSource=await buildScriptModule({allowedNoteIds:['fixtureNote','unbound'],runtimeVerified:true,requestHandler:true});
        sql.transactional(()=>{
            scriptNote.setContent(routeSource);
            scriptNote.setLabel('customRequestHandler','^fixture$');
        });
        assert.equal(typeof core.G.handleCustomRequest,'function');
        let platformWriteCalls=0;
        app.all('/custom/*path',(req,res)=>executionContext.init(()=>{
            let payload;
            try{payload=JSON.parse(req.body);}catch{}
            if(payload?.action==='compare_replace'&&payload.note_id==='unbound'){
                platformWriteCalls++;
                // Native mutation runs before Express serializes its response.
                // Drop that first response to exercise durable recovery.
                if(platformWriteCalls===1)res.end=function(){res.destroy();return res;};
            }
            // The real Express 5 server passes the decoded wildcard segments
            // without a leading slash (apps/server/src/routes/custom.ts).
            assert.ok(Array.isArray(req.params.path));
            return core.G.handleCustomRequest(req.params.path.join('/'),req,res,()=>true);
        }));
        const parsedServer=http.createServer(app);
        await new Promise(resolve=>parsedServer.listen(0,'127.0.0.1',resolve));
        const parsedSend=(text,type='text/plain',credential=headers.authorization)=>new Promise((resolve,reject)=>{
            const req=http.request({host:'127.0.0.1',port:parsedServer.address().port,
                path:'/custom/fixture',method:'POST',headers:{authorization:credential,
                    'content-type':type,'content-length':Buffer.byteLength(text)}},res=>{
                let result='';res.on('data',chunk=>result+=chunk);
                res.on('end',()=>{try{resolve({status:res.statusCode,body:JSON.parse(result)});}catch{reject(new Error('PARSED_HTTP_RESULT_INVALID'));}});
            });
            req.setTimeout(5000,()=>req.destroy(new Error('HTTP_TEST_TIMEOUT')));
            req.on('error',reject);req.end(text);
        });
        try{
            const platformResult=await new Promise((resolve,reject)=>{
                const child=require('node:child_process').spawn('python3',[path.join(root,'tests/trilium_native_queue_fixture.py')],
                    {cwd:root,stdio:['pipe','pipe','pipe'],env:{...process.env,PYTHONPATH:testPythonPath(root,true)}});
                let buffer='',report;
                child.stderr.resume();
                const timeout=setTimeout(()=>{child.kill();reject(new Error('PLATFORM_QUEUE_TIMEOUT'));},20000);
                child.stdout.on('data',chunk=>{
                    buffer+=chunk;
                    let end;
                    while((end=buffer.indexOf('\n'))>=0){
                        const line=buffer.slice(0,end);buffer=buffer.slice(end+1);
                        try{
                            const message=JSON.parse(line);
                            if(message.phase==='seed'){
                                executionContext.init(()=>sql.transactional(()=>{
                                    assert.equal(typeof message.content,'string');
                                    assert(!becca.getNote('unbound'));
                                    new Note({noteId:'unbound',title:'Synthetic platform fixture',type:'text',mime:'text/html'})
                                        .save().setContent(message.content);
                                }));
                                child.stdin.write(JSON.stringify({seeded:true})+'\n');
                            }else if(message.phase==='edit'){
                                executionContext.init(()=>sql.transactional(()=>{
                                    const target=becca.getNote('unbound');
                                    assert.equal(target.blobId,message.expected_blob_id);
                                    assert.equal(target.getContent(),message.expected_content);
                                    target.setContent(message.content);
                                }));
                                child.stdin.write(JSON.stringify({edited:true})+'\n');
                            }else report=message;
                        }catch{child.kill();reject(new Error('PLATFORM_QUEUE_PROTOCOL_FAILED'));}
                    }
                });
                child.on('error',()=>{clearTimeout(timeout);reject(new Error('PLATFORM_QUEUE_FAILED'));});
                child.on('close',code=>{
                    clearTimeout(timeout);
                    if(code!==0||report?.phase!=='done')return reject(new Error('PLATFORM_QUEUE_FAILED'));
                    resolve(report);
                });
                child.stdin.write(JSON.stringify({endpoint:'http://127.0.0.1:'+parsedServer.address().port+'/custom/fixture',
                    token:'fixtureToken_'+secret})+'\n');
            });
            assert.equal(platformResult.state,'succeeded');
            assert.equal(platformResult.lost_reply_recovered,true);
            assert.equal(platformResult.restart_restored,true);
            assert.equal(platformResult.native_pull_verified,true);
            assert.equal(platformResult.reverse_rollback_verified,true);
            assert.equal(platformWriteCalls,1);
            assert.equal(platformResult.content_hash,crypto.createHash('sha256').update(becca.getNote('unbound').getContent()).digest('hex'));
            const pythonCode='import json,sys,os\nfrom pathlib import Path\n'
                +'site=os.environ.get("SERAPH_PLATFORM_TEST_SITE")\nif site: sys.path.insert(0,site)\n'
                +'import seraph_platform\nif site: assert Path(seraph_platform.__file__).resolve().is_relative_to(Path(site))\n'
                +'from seraph_platform.trilium_connector import TriliumConnector\n'
                +'config=json.load(sys.stdin)\nclient=TriliumConnector(config["endpoint"],"fixture","secret://fixture",lambda _:config["token"],allow_writes=True)\n'
                +'observation=client.observe("fixtureNote")\nassert observation.content==config["expected"]\n'
                +'probe=observation.content+"<p>Python CAS probe</p>"\n'
                +'written=client.compare_replace(note_id="fixtureNote",expected_blob_id=observation.blob_id,expected_content=observation.content,content=probe)\n'
                +'assert written["state"]=="updated"\n'
                +'assert client.observe("fixtureNote").content==probe\n'
                +'restored=client.compare_replace(note_id="fixtureNote",expected_blob_id=written["blob_id"],expected_content=probe,content=observation.content)\n'
                +'assert restored["state"]=="updated"\n'
                +'print(json.dumps({"status":"passed","hash":observation.content_hash}))\n';
            const pythonResult=await new Promise((resolve,reject)=>{
                const child=require('node:child_process').spawn('python3',['-c',pythonCode],
                    {cwd:root,stdio:['pipe','pipe','pipe'],env:{...process.env,PYTHONPATH:testPythonPath(root)}});
                let output='';child.stdout.on('data',chunk=>output+=chunk);
                child.stderr.resume();
                const timeout=setTimeout(()=>{child.kill();reject(new Error('CONNECTOR_TEST_TIMEOUT'));},10000);
                child.on('error',()=>{clearTimeout(timeout);reject(new Error('CONNECTOR_TEST_FAILED'));});
                child.on('close',code=>{clearTimeout(timeout);if(code!==0)return reject(new Error('CONNECTOR_TEST_FAILED'));
                    try{resolve(JSON.parse(output));}catch{reject(new Error('CONNECTOR_TEST_RESULT_INVALID'));}});
                child.stdin.end(JSON.stringify({endpoint:'http://127.0.0.1:'+parsedServer.address().port+'/custom/fixture',
                    token:'fixtureToken_'+secret,expected:desired}));
            });
            assert.equal(pythonResult.status,'passed');
            assert.equal(pythonResult.hash,crypto.createHash('sha256').update(desired).digest('hex'));
            const observation=await parsedSend('{"action":"observe","note_id":"fixtureNote"}');
            assert.equal(observation.status,200);
            assert.equal(observation.body.content,desired);
            assert.equal(observation.body.blob_id,becca.getNote('fixtureNote').blobId);
            // The Python probe intentionally changed and restored this fixture.
            const afterProbe=db.prepare('SELECT COUNT(*) AS n FROM entity_changes').get().n;
            const repeatedObservation=await parsedSend('{"action":"observe","note_id":"fixtureNote"}');
            assert.equal(repeatedObservation.body.content,desired);
            assert.equal(db.prepare('SELECT COUNT(*) AS n FROM entity_changes').get().n,afterProbe);
            assert.equal((await parsedSend(JSON.stringify(request.body))).body.state,'already_current');
            const routeContent=desired+'<p>Synthetic route update</p>';
            const routeRequest={...request.body,expected_blob_id:becca.getNote('fixtureNote').blobId,
                expected_content:desired,content:routeContent};
            assert.equal((await parsedSend(JSON.stringify(routeRequest))).body.state,'updated');
            assert.equal(becca.getNote('fixtureNote').getContent(),routeContent);
            assert.equal((await parsedSend(JSON.stringify({...routeRequest,content:'stale update'}))).status,409);
            assert.equal(becca.getNote('fixtureNote').getContent(),routeContent);
            assert.equal((await parsedSend(JSON.stringify({...routeRequest,
                expected_blob_id:becca.getNote('fixtureNote').blobId,expected_content:routeContent,content:desired}))).body.state,'updated');
            assert.equal((await parsedSend('{"action":"capabilities","action":"capabilities"}')).status,400);
            assert.equal((await parsedSend('{"action":"capabilities"}','application/json')).status,415);
            assert.equal((await parsedSend('{"action":"capabilities"}','text/plain','Bearer invalid')).status,401);
        }finally{
            parsedServer.closeAllConnections();await new Promise(resolve=>parsedServer.close(resolve));
        }
        const changes = db.prepare('SELECT COUNT(*) AS n FROM entity_changes').get().n;
        assert.equal((await handler(request)).body.state,'already_current');
        assert.equal(db.prepare('SELECT COUNT(*) AS n FROM entity_changes').get().n,changes);
        assert.equal(becca.getNote('fixtureNote').getContent(),desired);
        const human = desired+'<p>Concurrent human paragraph</p>';
        sql.transactional(()=>becca.getNote('fixtureNote').setContent(human));
        assert.equal((await handler(request)).body.error,'NOTE_CHANGED');
        assert.equal(becca.getNote('fixtureNote').getContent(),human);
        const beforeRollback = db.prepare('SELECT COUNT(*) AS n FROM entity_changes').get().n;
        const beforeBlob = becca.getNote('fixtureNote').blobId;
        const faulty = make({transactional:api.transactional,getAppInfo:api.getAppInfo,getNote:id=>{
            const current = becca.getNote(id);
            return new Proxy(current,{get(target,key){
                if (key==='setContent') return value=>{target.setContent(value);throw new Error('Synthetic post-write interruption');};
                const value=target[key];return typeof value==='function'?value.bind(target):value;
            }});
        }});
        const failed = await faulty({method:'POST',headers,body:{action:'compare_replace',note_id:'fixtureNote',
            expected_blob_id:beforeBlob,expected_content:human,content:human+'<p>Must roll back</p>'}});
        assert.equal(failed.status,500);
        assert.equal(becca.getNote('fixtureNote').getContent(),human);
        assert.equal(becca.getNote('fixtureNote').blobId,beforeBlob);
        assert.equal(db.prepare('SELECT COUNT(*) AS n FROM entity_changes').get().n,beforeRollback);
        const storedAttachment = becca.getAttachment(attachment.attachmentId);
        assert.equal(String(storedAttachment.getContent()),'Synthetic attachment');
        assert.equal(db.prepare('SELECT COUNT(*) AS n FROM attachments').get().n,1);
        assert(becca.getNote('fixtureNote').getContent().includes(attachment.attachmentId));
        assert.equal(becca.getNote('root').getContent(),'');
        fs.writeFileSync(path.join(state,'final.html'),human,{mode:0o600,flag:'wx'});
        console.log(JSON.stringify({status:'passed',scope:'installed_core_sqlite_only',version:pkg.version,
            build_revision:packed.Ae.buildRevision,native_sqlite:db.prepare('SELECT sqlite_version() AS v').get().v,
            conditional_update:true,replay_no_new_events:true,concurrent_edit_preserved:true,
            rollback_database_and_becca:true,attachment_preserved:true,root_untouched:true,
            native_script_api:true,native_etapi_auth:true,native_etapi_revocation:true,
            local_http_core_verified:true,
            native_script_module_verified:true,
            native_write_scope_verified:true,
            installed_express_parsers_verified:true,
            native_custom_route_verified:true,
            python_connector_verified:true,
            native_platform_queue_verified:true,
            native_platform_pull_verified:true,
            journal_mode:db.pragma('journal_mode',{simple:true}),
            final_content_hash:crypto.createHash('sha256').update(human).digest('hex'),
            default_gate_blocked:true,http_auth_verified:false,editor_verified:false,online_accessed:false}));
    });
    db.close();
}

main().then(()=>process.exit(0)).catch(error=>{
    const frames=String(error.stack).split('\n').slice(1,4).map(line=>line.replaceAll('/usr/lib/triliumnext/app.asar/','<installed>/'));
    console.log(JSON.stringify({error:error.name,code: /^[A-Z_]+$/.test(error.message)?error.message:'INSTALLED_RUNTIME_FAILED',frames}));
    process.exit(1);
});
