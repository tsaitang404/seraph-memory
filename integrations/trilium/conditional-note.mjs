// Inactive companion kernel. No HTTP route, note or token is registered here.
const PINNED_BUILD = 'd83d7151f1c6d4292be88d8d34008f409b252f7f';
const response = (status, code) => ({status, body: {error: code}});
const thenable = value => value && typeof value.then === 'function';
const bytes = value => new TextEncoder().encode(value).length;

export function createConditionalNoteHandler({api, authorize, allowedNoteIds, writableNoteIds, runtimeVerified = false}) {
    if (!api || typeof api.transactional !== 'function' || typeof api.getNote !== 'function'
        || typeof authorize !== 'function' || !Array.isArray(allowedNoteIds)
        || allowedNoteIds.some(id => typeof id !== 'string' || !/^[A-Za-z0-9]{1,64}$/.test(id)
            || id === 'root') || typeof runtimeVerified !== 'boolean') {
        throw new Error('COMPANION_CONFIGURATION');
    }
    const allowed = new Set(allowedNoteIds);
    const writes = writableNoteIds === undefined ? allowedNoteIds : writableNoteIds;
    if (!Array.isArray(writes) || writes.some(id => !allowed.has(id))
        || new Set(writes).size !== writes.length) throw new Error('COMPANION_CONFIGURATION');
    const writable = new Set(writes);
    return async request => {
        // Authentication is host-owned and runs before any note lookup or capability disclosure.
        try {
            if (await authorize(request) !== true) return response(401, 'UNAUTHENTICATED');
        } catch {
            return response(401, 'UNAUTHENTICATED');
        }
        if (request?.method !== 'POST') return response(405, 'METHOD_NOT_ALLOWED');
        const info = api.getAppInfo?.();
        const runtimeSupported = info?.appVersion === '0.107.0'
            && info?.buildRevision === PINNED_BUILD
            && api.transactional.constructor?.name !== 'AsyncFunction';
        const writeEnabled = runtimeVerified && runtimeSupported && writable.size > 0;
        const input = request.body;
        if (!input || typeof input !== 'object' || Array.isArray(input)) return response(400, 'INPUT_INVALID');
        if (input.action === 'capabilities' && Object.keys(input).length === 1) {
            return {status: 200, body: {protocol: 'seraph.trilium-cas/1', write_enabled: writeEnabled,
                atomic_observe: runtimeSupported,
                concurrency: 'synchronous_transaction', replay: 'desired_state', operation_ledger: false}};
        }
        const keys = Object.keys(input).sort().join(',');
        const observe = input.action === 'observe' && keys === 'action,note_id' && allowed.has(input.note_id);
        if (!observe && (keys !== 'action,content,expected_blob_id,expected_content,note_id'
            || input.action !== 'compare_replace' || !allowed.has(input.note_id)
            || typeof input.expected_blob_id !== 'string' || !input.expected_blob_id
            || input.expected_blob_id.length > 200 || typeof input.expected_content !== 'string'
            || typeof input.content !== 'string' || bytes(input.content) + bytes(input.expected_content) > 1048576)) {
            return response(400, 'INPUT_INVALID');
        }
        // A readable note never becomes writable merely because another note is enabled.
        if (!observe && !writable.has(input.note_id)) return response(403, 'NOTE_READ_ONLY');
        // A version match in metadata is insufficient proof of real runtime behavior.
        if (observe ? !runtimeSupported : !writeEnabled) return response(503, 'RUNTIME_VALIDATION_REQUIRED');
        try {
            const result = api.transactional(() => {
                const note = api.getNote(input.note_id);
                if (!note || note.noteId !== input.note_id || note.type !== 'text' || note.mime !== 'text/html'
                    || note.isProtected !== false || note.isDeleted || note.isVirtual
                    || typeof note.getContent !== 'function' || typeof note.setContent !== 'function') {
                    return response(404, 'NOTE_UNAVAILABLE');
                }
                const before = note.getContent();
                if (typeof before !== 'string' || typeof note.blobId !== 'string' || !note.blobId) {
                    return response(409, 'NOTE_VERSION_UNAVAILABLE');
                }
                if (observe) {
                    if (bytes(before) > 1048576) return response(413, 'NOTE_TOO_LARGE');
                    return {status: 200, body: {protocol:'seraph.trilium-cas/1',
                        note_id:note.noteId, blob_id:note.blobId, content:before}};
                }
                if (before === input.content) {
                    // Successful postcondition, not proof a particular operation ran once.
                    return {status: 200, body: {note_id: note.noteId, blob_id: note.blobId, state: 'already_current'}};
                }
                if (note.blobId !== input.expected_blob_id || before !== input.expected_content) {
                    return response(409, 'NOTE_CHANGED');
                }
                if (note.setContent.constructor?.name === 'AsyncFunction') {
                    return response(503, 'RUNTIME_VALIDATION_REQUIRED');
                }
                // No await between comparison and write. Use Trilium's native mutation
                // so its Becca state, sync events and transaction rollback remain coherent.
                const saved = note.setContent(input.content);
                if (thenable(saved) || note.getContent() !== input.content) throw new Error('WRITE_NOT_SYNCHRONOUS');
                return {status: 200, body: {note_id: note.noteId, blob_id: note.blobId, state: 'updated'}};
            });
            if (thenable(result)) return response(503, 'RUNTIME_VALIDATION_REQUIRED');
            return result;
        } catch {
            return response(500, 'CONDITIONAL_WRITE_FAILED');
        }
    };
}
