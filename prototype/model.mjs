// Local interaction model. No network, credentials, production database or disk writes.
export const seed = {
  agents: [
    { id: 'hermes', name: 'Hermes', projects: ['image-host'], capabilities: ['shell', 'notes.read', 'notes.write'] },
    { id: 'dsh', name: 'DSH', projects: ['image-host'], capabilities: ['shell', 'notes.read'] },
    { id: 'openclaw', name: 'OpenClaw · 小龙虾', projects: ['image-host'], capabilities: ['notes.read', 'notes.write'] },
  ],
  entities: [
    { id: 'service-twikoo', name: 'Twikoo', type: '服务', noteId: 'demo-note-service' },
    { id: 'worker-twikoo', name: 'twikoo-worker', type: 'Worker', noteId: 'demo-note-worker' },
    { id: 'bucket-assets', name: 'twikoo-assets', type: 'R2 存储桶', noteId: 'demo-note-assets' },
    { id: 'bucket-media', scope: 'project:image-host', name: 'twikoo-media', type: 'R2 存储桶', noteId: 'demo-note-media' },
  ],
  memories: [
    { id: 'MEM-001', revision: 1, text: 'Twikoo 使用 twikoo-assets 存储桶。', status: 'confirmed', core: true, pinned: true, importance: 'high', scope: 'project:image-host', subject: 'service-twikoo', predicate: '使用', target: 'bucket-assets', evidence: [{ id: 'SRC-001', kind: 'configuration', text: '演示配置中的存储绑定', strong: true }], history: [] },
    { id: 'MEM-002', revision: 1, text: 'Twikoo 运行在 twikoo-worker。', status: 'candidate', core: false, pinned: false, importance: 'normal', scope: 'project:image-host', subject: 'service-twikoo', predicate: '运行于', target: 'worker-twikoo', evidence: [{ id: 'SRC-002', kind: 'agent', text: 'Agent 的待核实观察', strong: false }], history: [] },
    { id: 'MEM-003', revision: 1, text: '调整资源时复用既有对象，保留 Hermes 的访问。', status: 'confirmed', core: false, pinned: true, importance: 'high', scope: 'shared', evidence: [{ id: 'SRC-003', kind: 'user', text: '演示用户明确要求', strong: true }], history: [] },
    { id: 'MEM-004', revision: 1, text: 'Hermes 私有的任务草稿，仅供本 Agent 使用。', status: 'candidate', core: false, pinned: false, importance: 'normal', scope: 'agent:hermes', evidence: [{ id: 'SRC-004', kind: 'agent', text: '演示私有草稿', strong: false }], history: [] },
  ],
  skills: [
    { id: 'resource-review', name: '资源依赖核查', description: '读取服务配置，核实主机、Worker 与存储之间的关系。', version: '1.0.0', requires: ['notes.read'], history: ['1.0.0'], deployments: { hermes: '1.0.0', dsh: '1.0.0', openclaw: '1.0.0' } },
    { id: 'host-inspect', name: '主机只读检查', description: '检查主机状态并保留证据；不修改系统配置。', version: '1.1.0', requires: ['shell'], history: ['1.0.0', '1.1.0'], deployments: { hermes: '1.0.0', dsh: '1.0.0' } },
  ],
};

export class PlatformError extends Error {
  constructor(code, message) { super(message); this.code = code; }
}

export class MemoryPlatform {
  constructor(initial = seed) {
    this.state = structuredClone(initial);
    this.state.events = [];
    this.operations = new Map();
    this.projections = new Map(this.state.memories.map(m => [m.id, {
      revision: m.revision, summary: m.pinned ? m.text : '', note: m.core ? m.text : '', dirty: false,
    }]));
  }
  agent(id) {
    const a = this.state.agents.find(a => a.id === id);
    if (!a) throw new PlatformError('UNKNOWN_AGENT', '请选择已知的演示 Agent。');
    return a;
  }
  visible(m, actor) {
    const a = this.agent(actor);
    return m.scope === 'shared' || m.scope === `agent:${actor}` ||
      (m.scope.startsWith('project:') && a.projects.includes(m.scope.slice(8)));
  }
  list(actor) { return structuredClone(this.state.memories.filter(m => this.visible(m, actor))); }
  get(id, actor) {
    const m = this.state.memories.find(m => m.id === id);
    if (!m || !this.visible(m, actor)) throw new PlatformError('NOT_FOUND', '当前范围内没有这条记忆。');
    return structuredClone(m);
  }
  graphEntities(actor) {
    this.agent(actor);
    const visibleRefs=new Set(this.state.memories.filter(m=>this.visible(m,actor)).flatMap(m=>[m.subject,m.target,m.entityId]).filter(Boolean));
    return structuredClone(this.state.entities.filter(e=>visibleRefs.has(e.id)||
      (typeof e.scope==='string'&&this.visible({scope:e.scope},actor))));
  }
  graph(actor, { includeUnreviewed = false } = {}) {
    return this.list(actor).filter(m => m.core && (m.status === 'confirmed' || (includeUnreviewed && m.imported && m.status === 'candidate')));
  }
  summary(actor) {
    return this.list(actor).filter(m => m.pinned && m.status === 'confirmed').map(m => {
      const p = this.projections.get(m.id);
      return { id: m.id, revision: m.revision, ready: !p.dirty && p.revision === m.revision,
        text: !p.dirty && p.revision === m.revision ? p.summary : '' };
    });
  }
  search(actor, query, { includeUnreviewed = false } = {}) {
    const terms = query.toLowerCase().trim().split(/\s+/).filter(Boolean);
    return this.list(actor).filter(m => m.status === 'confirmed' || (includeUnreviewed && m.imported && m.status === 'candidate')).map(m => ({ ...m,
      relevance: terms.filter(t => m.text.toLowerCase().includes(t)).length,
    })).filter(m => !terms.length || m.relevance > 0).sort((a, b) => b.relevance - a.relevance);
  }
  apply(op) {
    if (!op.operationId) throw new PlatformError('OPERATION_ID_REQUIRED', '操作需要唯一标识。');
    const fingerprint = JSON.stringify(op);
    const previous = this.operations.get(op.operationId);
    if (previous) {
      if (previous.fingerprint !== fingerprint) throw new PlatformError('OPERATION_REUSED', '同一操作标识不能提交不同内容。');
      return structuredClone(previous.result);
    }
    const before = this.get(op.memoryId, op.actor);
    if (before.revision !== op.expectedRevision) throw new PlatformError('REVISION_CONFLICT', '资料已被其他操作更新，请重新读取后再提交。');
    const next = structuredClone(before);
    const data = op.data ?? {};
    if (op.kind === 'confirm') {
      if (!data.evidence?.trim()) throw new PlatformError('EVIDENCE_REQUIRED', '请填写确认依据。');
      next.status = 'confirmed';
      next.evidence.push({ id: op.operationId, kind: 'user', strong: true, text: data.evidence.trim() });
    } else if (op.kind === 'promote') {
      if (next.status !== 'confirmed' || !next.evidence.some(e => e.strong))
        throw new PlatformError('NOT_CONFIRMED', '核心知识需要已证实的来源。');
      if (!next.subject || !next.predicate || !next.target)
        throw new PlatformError('STRUCTURE_REQUIRED', '这条记忆需要先整理实体和关系。');
      next.core = true;
    } else if (op.kind === 'pin') {
      if (next.status !== 'confirmed') throw new PlatformError('NOT_CONFIRMED', '常驻摘要只使用已证实的记忆。');
      next.pinned = !next.pinned;
    } else if (op.kind === 'dispute') {
      if (!data.reason?.trim()) throw new PlatformError('REASON_REQUIRED', '请填写争议原因。');
      next.status = 'disputed';
      next.pinned = false;
    } else if (op.kind === 'correct') {
      if (!data.text?.trim() || !data.reason?.trim()) throw new PlatformError('CORRECTION_REQUIRED', '请填写新内容和更正依据。');
      if (next.target && !this.state.entities.some(e => e.id === data.target))
        throw new PlatformError('ENTITY_REQUIRED', '请选择既有目标实体。');
      next.text = data.text.trim();
      if (next.target) {
        next.target = data.target;
        const target = this.state.entities.find(e => e.id === data.target);
        if (!next.text.includes(target.name)) throw new PlatformError('ASSERTION_MISMATCH', '正文需与所选关系目标一致。');
      }
      next.status = 'confirmed';
      next.evidence.push({ id: op.operationId, kind: data.origin === 'trilium' ? 'note-edit' : 'user-correction', strong: true, text: data.reason.trim() });
    } else throw new PlatformError('UNKNOWN_OPERATION', '不支持这项操作。');
    next.history.push({ revision: before.revision, text: before.text, status: before.status,
      target: before.target, reason: data.reason ?? data.evidence ?? op.kind });
    next.revision += 1;
    this.state.memories[this.state.memories.findIndex(m => m.id === next.id)] = next;
    this.projections.get(next.id).dirty = true;
    this.state.events.unshift({ id: op.operationId, actor: op.actor, memoryId: next.id,
      kind: op.kind, revision: next.revision, origin: data.origin ?? 'platform' });
    const result = structuredClone(next);
    this.operations.set(op.operationId, { fingerprint, result });
    return result;
  }
  sync(id, actor) {
    const m = this.get(id, actor);
    this.projections.set(id, { revision: m.revision, summary: m.pinned && m.status === 'confirmed' ? m.text : '',
      note: m.core ? m.text : '', dirty: false });
  }
  syncAll(actor) { this.list(actor).forEach(m => this.sync(m.id, actor)); }
  noteEdit(op) {
    const normalized = { ...op, kind: 'correct', data: { ...op.data, origin: 'trilium' } };
    if (this.operations.has(op.operationId)) return this.apply(normalized);
    const m = this.get(op.memoryId, op.actor);
    const p = this.projections.get(m.id);
    if (p.dirty || p.revision !== op.expectedRevision)
      throw new PlatformError('NOTE_STALE', '笔记尚未同步到最新版本，请先同步。');
    return this.apply(normalized);
  }
  publishSkill(id) {
    const s = this.state.skills.find(s => s.id === id);
    if (!s) throw new PlatformError('NOT_FOUND', '没有找到这个技能。');
    const [major, minor, patch] = s.version.split('.').map(Number);
    s.version = `${major}.${minor}.${patch + 1}`;
    s.history.push(s.version);
    return structuredClone(s);
  }
  distributeSkill(id, agentId) {
    const s = this.state.skills.find(s => s.id === id);
    if (!s) throw new PlatformError('NOT_FOUND', '没有找到这个技能。');
    const a = this.agent(agentId);
    if (!s.requires.every(r => a.capabilities.includes(r)))
      throw new PlatformError('CAPABILITY_MISSING', '目标 Agent 缺少技能所需能力。');
    s.deployments[agentId] = s.version;
  }
}
