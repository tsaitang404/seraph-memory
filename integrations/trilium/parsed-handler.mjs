// Trilium runs express.text() before custom-request scripts. Use text/plain
// to retain the exact JSON representation, including duplicate keys.
export function createParsedTextHandler({authorize,handle}) {
    if(typeof authorize!=='function'||typeof handle!=='function')throw new Error('HTTP_CONFIGURATION');
    return async (req,res)=>{
        const send=(status,body)=>{
            res.setHeader('Cache-Control','no-store');
            res.setHeader('X-Content-Type-Options','nosniff');
            return res.status(status).json(body);
        };
        const fail=(status,error)=>send(status,{error});
        try{
            if(await authorize(req)!==true)return fail(401,'UNAUTHENTICATED');
            if(req.method!=='POST')return fail(405,'METHOD_NOT_ALLOWED');
            if(req.headers.origin!==undefined)return fail(403,'ORIGIN_FORBIDDEN');
            if(!/^text\/plain(?:\s*;\s*charset=utf-8)?$/i.test(req.headers['content-type']||''))
                return fail(415,'CONTENT_TYPE_INVALID');
            if(req.headers['content-encoding']!==undefined||typeof req.body!=='string')return fail(400,'TEXT_BODY_REQUIRED');
            if(new TextEncoder().encode(req.body).length>2097152)return fail(413,'BODY_TOO_LARGE');
            let body;
            try{
                body=JSON.parse(req.body);
                const keys=[...req.body.matchAll(/"(?:[^"\\]|\\.)*"/g)]
                    .filter(match=>/^\s*:/.test(req.body.slice(match.index+match[0].length)));
                if(!body||Array.isArray(body)||typeof body!=='object'
                    ||Object.values(body).some(value=>typeof value!=='string')
                    ||keys.length!==Object.keys(body).length)throw new Error();
            }catch{return fail(400,'JSON_INVALID');}
            const result=await handle({method:req.method,headers:req.headers,rawHeaders:req.rawHeaders,body});
            return send(result.status,result.body);
        }catch{return fail(500,'REQUEST_FAILED');}
    };
}
