// Reuses Trilium's existing ETAPI token hashes; never creates or rotates a token.
function equalHash(left, right) {
    if (typeof left !== 'string' || typeof right !== 'string') return false;
    let difference = left.length ^ right.length;
    for (let i=0;i<44;i++) difference |= (left.charCodeAt(i)||0) ^ (right.charCodeAt(i)||0);
    return difference === 0 && left.length === 44;
}

export function createEtapiAuthorizer({api, cryptoApi=globalThis.crypto}) {
    if (typeof api?.getEtapiToken !== 'function' || typeof api?.getEtapiTokens !== 'function'
        || typeof cryptoApi?.subtle?.digest !== 'function') throw new Error('AUTH_CONFIGURATION');
    return async request => {
        try {
            const header = request?.headers?.authorization;
            if (typeof header !== 'string' || !header.startsWith('Bearer ') || header.length > 2048) return false;
            if (request.rawHeaders !== undefined) {
                if (!Array.isArray(request.rawHeaders) || request.rawHeaders.length % 2) return false;
                let count=0;
                for(let i=0;i<request.rawHeaders.length;i+=2) {
                    if (typeof request.rawHeaders[i] !== 'string') return false;
                    if(request.rawHeaders[i].toLowerCase()==='authorization') count++;
                }
                if(count!==1) return false;
            }
            const parts = header.slice(7).split('_');
            if (parts.length!==1 && parts.length!==2) return false;
            const secret = parts.at(-1);
            if (!/^[A-Za-z0-9+/=-]{16,1024}$/.test(secret)) return false;
            if (parts.length===2 && !/^[A-Za-z0-9]{1,64}$/.test(parts[0])) return false;
            const bytes = new Uint8Array(await cryptoApi.subtle.digest('SHA-256',new TextEncoder().encode(secret)));
            const hash = btoa(String.fromCharCode(...bytes));
            // Resolve after the asynchronous hash: revocation must be rechecked on
            // each request, never cached across requests or credential-file changes.
            const tokens = parts.length===2 ? [api.getEtapiToken(parts[0])] : api.getEtapiTokens();
            if (!Array.isArray(tokens)) return false;
            let valid=0;
            for (const token of tokens) {
                const matched=equalHash(token?.tokenHash,hash);
                valid |= Number(Boolean(token && !token.isDeleted && matched));
            }
            return valid===1;
        } catch {
            return false;
        }
    };
}
