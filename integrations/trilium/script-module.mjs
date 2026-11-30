import {readFile} from 'node:fs/promises';

// Generates a backend code-note module without creating notes or routes.
// Activation and HTTP binding are deliberately host-owned.
export async function buildScriptModule({allowedNoteIds,writableNoteIds,runtimeVerified=false,requestHandler=false}) {
    if(!Array.isArray(allowedNoteIds)||allowedNoteIds.some(id=>typeof id!=='string'
        ||!/^[A-Za-z0-9]{1,64}$/.test(id)||id==='root')||typeof runtimeVerified!=='boolean'
        ||typeof requestHandler!=='boolean')
        throw new Error('SCRIPT_CONFIGURATION');
    if(writableNoteIds!==undefined && (!Array.isArray(writableNoteIds)
        ||writableNoteIds.some(id=>!allowedNoteIds.includes(id))
        ||new Set(writableNoteIds).size!==writableNoteIds.length))throw new Error('SCRIPT_CONFIGURATION');
    const sources=await Promise.all(['etapi-auth.mjs','conditional-note.mjs','parsed-handler.mjs'].map(async file=>{
        const source=await readFile(new URL(file,import.meta.url),'utf8');
        return source.replaceAll('export function ','function ');
    }));
    return sources.join('\n')+'\nconst authorize=createEtapiAuthorizer({api});\n'
        +'exports.handle=createConditionalNoteHandler({api,authorize,allowedNoteIds:'
        +JSON.stringify(allowedNoteIds)+',runtimeVerified:'+JSON.stringify(runtimeVerified)
        +(writableNoteIds===undefined?'':',writableNoteIds:'+JSON.stringify(writableNoteIds))+'});\n'
        +'exports.request=createParsedTextHandler({authorize,handle:exports.handle});\n'
        +(requestHandler?'return exports.request(api.req,api.res);\n':'');
}
