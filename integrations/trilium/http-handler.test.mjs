import test from 'node:test';
import assert from 'node:assert/strict';
import http from 'node:http';
import {createCompanionHttpHandler} from './http-handler.mjs';

test('real loopback HTTP authenticates before handling and bounds raw JSON',async()=>{
    let calls=0;
    const server=http.createServer(createCompanionHttpHandler({maxBytes:256,
        authorize:req=>req.headers.authorization==='Bearer synthetic-fixture',
        handle:async req=>{calls++;return {status:200,body:{action:req.body.action}};}}));
    await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
    const send=(body,headers={},method='POST')=>new Promise((resolve,reject)=>{
        const req=http.request({host:'127.0.0.1',port:server.address().port,method,
            headers:{authorization:'Bearer synthetic-fixture','content-type':'application/json','content-length':Buffer.byteLength(body),...headers}},res=>{
            let text='';res.on('data',chunk=>text+=chunk);res.on('end',()=>resolve({status:res.statusCode,
                body:JSON.parse(text),headers:res.headers}));});
        req.on('error',reject);req.end(body);
    });
    try{
        const valid=await send('{"action":"capabilities"}');
        assert.equal(valid.status,200);assert.equal(valid.headers['cache-control'],'no-store');
        assert.equal((await send(JSON.stringify({action:'capabilities',content:'<p>"embedded": value</p>'}))).status,200);
        assert.equal((await send('{}',{authorization:'invalid'})).status,401);
        assert.equal((await send('{}',{},'GET')).status,405);
        assert.equal((await send('{}',{origin:'https://example.invalid'})).status,403);
        assert.equal((await send('{}',{'content-type':'text/plain'})).status,415);
        assert.equal((await send('x'.repeat(257))).status,413);
        for(const body of ['[]','null','{','{"action":"a","action":"b"}',
            '{"action":"a","\\u0061ction":"b"}','{"action":{}}'])
            assert.equal((await send(body)).status,400);
        assert.equal(calls,2);
    }finally{server.closeAllConnections();await new Promise(resolve=>server.close(resolve));}
});
