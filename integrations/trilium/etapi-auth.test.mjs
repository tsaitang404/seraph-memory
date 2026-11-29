import test from 'node:test';
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {createEtapiAuthorizer} from './etapi-auth.mjs';
import {createConditionalNoteHandler} from './conditional-note.mjs';

const secret='synthetic-fixture-secret-123456789';
function fixture(){
    const token={tokenHash:createHash('sha256').update(secret).digest('base64'),isDeleted:false};
    const api={getEtapiToken:id=>id==='fixtureId'?token:null,getEtapiTokens:()=>[null,token]};
    return {token,api,auth:createEtapiAuthorizer({api}),request:{headers:{authorization:'Bearer fixtureId_'+secret}}};
}
test('existing modern and legacy tokens authenticate; no token mutation',async()=>{
    const f=fixture(),before=JSON.stringify(f.token);
    assert.equal(await f.auth(f.request),true);
    assert.equal(await f.auth({headers:{authorization:'Bearer '+secret}}),true);
    assert.equal(JSON.stringify(f.token),before);
});
test('revocation and invalid credentials fail on the next request',async()=>{
    const f=fixture();
    assert.equal(await f.auth(f.request),true);
    f.token.isDeleted=true;
    assert.equal(await f.auth(f.request),false);
    assert.equal(await f.auth({headers:{authorization:'Bearer missing_'+secret}}),false);
    assert.equal(await f.auth({headers:{authorization:'Bearer fixtureId_wrong-synthetic-value'}}),false);
});
test('duplicate, malformed, missing and non-Bearer credentials refuse',async()=>{
    const f=fixture();
    for(const request of [{},{headers:{authorization:[f.request.headers.authorization]}},
        {headers:{authorization:'Basic invalid'}},
        {...f.request,rawHeaders:['Authorization','one','authorization','two']},
        {headers:{authorization:'Bearer fixtureId_'+secret+'\n'}}]) assert.equal(await f.auth(request),false);
});
test('failed authentication cannot read notes or disclose capabilities',async()=>{
    const f=fixture();let reads=0;
    const handler=createConditionalNoteHandler({api:{...f.api,getNote(){reads++;},transactional:fn=>fn(),
        getAppInfo(){throw new Error('Must not inspect');}},authorize:f.auth,allowedNoteIds:['fixtureNote']});
    const result=await handler({method:'POST',headers:{authorization:'Bearer invalid'},body:{action:'capabilities'}});
    assert.equal(result.status,401);assert.equal(reads,0);
});
