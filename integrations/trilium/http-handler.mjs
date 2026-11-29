// Unregistered Node HTTP handler. The host owns routing, TLS and activation.
// Mount before a JSON body parser: only the bounded raw stream is accepted.
export function createCompanionHttpHandler({authorize, handle, maxBytes=2097152}) {
    if(typeof authorize!=='function'||typeof handle!=='function'
        ||!Number.isSafeInteger(maxBytes)||maxBytes<1||maxBytes>2097152) throw new Error('HTTP_CONFIGURATION');
    return async (req,res)=>{
        const send=(status,body)=>{
            if(res.destroyed||res.writableEnded)return;
            res.writeHead(status,{'Content-Type':'application/json; charset=utf-8',
                'Cache-Control':'no-store','X-Content-Type-Options':'nosniff','Connection':'close'});
            res.end(JSON.stringify(body));
        };
        const fail=(status,error)=>send(status,{error});
        try {
            if(await authorize(req)!==true)return fail(401,'UNAUTHENTICATED');
            if(req.method!=='POST')return fail(405,'METHOD_NOT_ALLOWED');
            if(req.headers.origin!==undefined)return fail(403,'ORIGIN_FORBIDDEN');
            if(!/^application\/json(?:\s*;\s*charset=utf-8)?$/i.test(req.headers['content-type']||''))
                return fail(415,'CONTENT_TYPE_INVALID');
            if(req.headers['content-encoding']!==undefined||req.body!==undefined)
                return fail(400,'RAW_BODY_REQUIRED');
            const length=req.headers['content-length'];
            if(length!==undefined&&(!/^\d+$/.test(length)||Number(length)>maxBytes))return fail(413,'BODY_TOO_LARGE');
            const chunks=[];let size=0;
            for await(const chunk of req){
                size+=chunk.length;
                if(size>maxBytes)return fail(413,'BODY_TOO_LARGE');
                chunks.push(chunk);
            }
            let body;
            try {
                const text=new TextDecoder('utf-8',{fatal:true}).decode(Buffer.concat(chunks));
                body=JSON.parse(text);
                // The protocol has a flat object of string values. Requiring
                // the parsed key count to match lexical keys rejects duplicates,
                // including escaped spellings, without trusting parser last-wins.
                const strings=[...text.matchAll(/"(?:[^"\\]|\\.)*"/g)]
                    .filter(match=>/^\s*:/.test(text.slice(match.index+match[0].length)));
                if(!body||Array.isArray(body)||typeof body!=='object'
                    ||Object.values(body).some(value=>typeof value!=='string')
                    ||strings.length!==Object.keys(body).length)throw new Error();
            }catch{return fail(400,'JSON_INVALID');}
            const result=await handle({method:req.method,headers:req.headers,rawHeaders:req.rawHeaders,body});
            send(result.status,result.body);
        }catch{fail(500,'REQUEST_FAILED');}
    };
}
