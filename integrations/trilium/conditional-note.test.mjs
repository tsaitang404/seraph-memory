import test from 'node:test';
import assert from 'node:assert/strict';
import {createConditionalNoteHandler} from './conditional-note.mjs';

const BUILD = 'd83d7151f1c6d4292be88d8d34008f409b252f7f';
function fixture(options = {}) {
    let content = '<p>Original <a href="#root/attachment">附件</a></p>';
    let writes = 0, lookups = 0;
    const note = {noteId: 'fixture', type: 'text', mime: 'text/html', isProtected: false, blobId: 'v1',
        getContent: () => content,
        setContent: value => {content = value; note.blobId = `v${++writes + 1}`;}};
    const api = {
        getAppInfo: () => ({appVersion: '0.107.0', buildRevision: BUILD}),
        getNote: () => {lookups++; return note;},
        transactional: action => {
            const old = [content, note.blobId, writes];
            try {return action();} catch (error) {[content, note.blobId, writes] = old; throw error;}
        }
    };
    const handler = createConditionalNoteHandler({api, authorize: async () => true,
        allowedNoteIds: ['fixture'], runtimeVerified: true, ...options});
    const request = {method: 'POST', body: {action: 'compare_replace', note_id: 'fixture',
        expected_blob_id: 'v1', expected_content: content, content: '<p>Updated</p>'}};
    return {note, api, handler, request, content: () => content, writes: () => writes, lookups: () => lookups};
}

test('default verification gate blocks writes even on the pinned version', async () => {
    const f = fixture({runtimeVerified: false});
    assert.equal((await f.handler(f.request)).status, 503);
    assert.equal(f.writes(), 0);
});
test('atomic observation returns content and version without writes under the default gate',async()=>{
    const f=fixture({runtimeVerified:false});
    const observation=await f.handler({method:'POST',body:{action:'observe',note_id:'fixture'}});
    assert.equal(observation.status,200);
    assert.equal(observation.body.content,f.content());assert.equal(observation.body.blob_id,'v1');
    assert.equal(f.writes(),0);
    assert.equal((await f.handler({method:'POST',body:{action:'observe',note_id:'other'}})).status,400);
    f.note.isProtected=true;
    assert.equal((await f.handler({method:'POST',body:{action:'observe',note_id:'fixture'}})).status,404);
});
test('observation refuses oversized content and unknown runtime without leaking notes',async()=>{
    const f=fixture();
    f.note.getContent=()=> 'x'.repeat(1048577);
    assert.equal((await f.handler({method:'POST',body:{action:'observe',note_id:'fixture'}})).status,413);
    f.api.getAppInfo=()=>({appVersion:'unknown'});
    const before=f.lookups();
    assert.equal((await f.handler({method:'POST',body:{action:'observe',note_id:'fixture'}})).status,503);
    assert.equal(f.lookups(),before);assert.equal(f.writes(),0);
});
test('exact content and version write once; lost reply retry observes desired state', async () => {
    const f = fixture();
    assert.equal((await f.handler(f.request)).body.state, 'updated');
    assert.equal((await f.handler(f.request)).body.state, 'already_current');
    assert.equal(f.writes(), 1);
});
test('manual edit after observation is preserved', async () => {
    const f = fixture();
    f.note.setContent('<p>Human latest <img src="api/attachments/fixture/image" /></p>');
    assert.equal((await f.handler(f.request)).body.error, 'NOTE_CHANGED');
    assert.match(f.content(), /Human latest/);
    assert.equal(f.writes(), 1);
});
test('full original content check rejects reused or stale blob metadata', async () => {
    const f = fixture();
    f.request.body.expected_content = '<p>Wrong original</p>';
    assert.equal((await f.handler(f.request)).status, 409);
    assert.equal(f.writes(), 0);
});
test('unauthenticated requests never inspect notes', async () => {
    const f = fixture({authorize: async () => false});
    assert.equal((await f.handler(f.request)).status, 401);
    assert.equal(f.lookups(), 0);
});
test('allowlist, protected notes, extra fields and changed build refuse writes', async () => {
    const f = fixture();
    assert.equal((await f.handler({...f.request, body: {...f.request.body, note_id: 'other'}})).status, 400);
    assert.equal((await f.handler({...f.request, body: {...f.request.body, title: 'Unexpected'}})).status, 400);
    f.note.isProtected = true;
    assert.equal((await f.handler(f.request)).status, 404);
    f.api.getAppInfo = () => ({appVersion: '0.107.1', buildRevision: BUILD});
    assert.equal((await f.handler(f.request)).status, 503);
    assert.equal(f.writes(), 0);
});
test('post-write validation failure rolls back in the host transaction', async () => {
    const f = fixture();
    const save = f.note.setContent;
    f.note.setContent = value => {save(value); throw new Error('Synthetic failure');};
    assert.equal((await f.handler(f.request)).status, 500);
    assert.equal(f.writes(), 0);
    assert.match(f.content(), /Original/);
});
test('declared asynchronous writer cannot execute under a synchronous contract', async () => {
    const f = fixture();
    let attempted = false;
    f.note.setContent = async () => {attempted = true;};
    assert.equal((await f.handler(f.request)).status, 503);
    assert.equal(attempted, false);
});

test('explicit write subset preserves observation but blocks business writes before lookup',async()=>{
    const f=fixture({allowedNoteIds:['fixture','synthetic'],writableNoteIds:['synthetic']});
    assert.equal((await f.handler({method:'POST',body:{action:'capabilities'}})).body.write_enabled,true);
    assert.equal((await f.handler({method:'POST',body:{action:'observe',note_id:'fixture'}})).status,200);
    const before=f.lookups();
    assert.equal((await f.handler(f.request)).body.error,'NOTE_READ_ONLY');
    assert.equal(f.lookups(),before);assert.equal(f.writes(),0);
    const writable=fixture({writableNoteIds:['fixture']});
    assert.equal((await writable.handler(writable.request)).body.state,'updated');
});
test('empty write subset is read-only and explicit subset cannot bypass runtime verification',async()=>{
    const f=fixture({writableNoteIds:[]});
    assert.equal((await f.handler({method:'POST',body:{action:'capabilities'}})).body.write_enabled,false);
    assert.equal((await f.handler(f.request)).status,403);assert.equal(f.lookups(),0);
    const gated=fixture({writableNoteIds:['fixture'],runtimeVerified:false});
    assert.equal((await gated.handler(gated.request)).status,503);assert.equal(gated.lookups(),0);
});
test('write subset rejects unknown IDs, duplicates and malformed configuration',()=>{
    for(const ids of [['other'],['fixture','fixture'],null,'fixture'])
        assert.throws(()=>fixture({writableNoteIds:ids}),/COMPANION_CONFIGURATION/);
});
