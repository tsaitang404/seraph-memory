import { MemoryPlatform as BasePlatform, PlatformError, seed } from './model.mjs';

const normalize = text => text.normalize('NFKC').replace(/\s+/g, ' ').trim();
const digest = text => {
  let h=2166136261;for(const c of text)h=Math.imul(h^c.codePointAt(0),16777619)>>>0;
  return h.toString(16).padStart(8,'0');
};
const fail = (code, message) => { throw new PlatformError(code,message); };

// A real numerical index for testing the pipeline, explicitly NOT a semantic embedding.
export const lexicalEmbedding = {
  id:'local-character-bigrams/1', dimensions:96, semantic:false,
  embed(text) {
    const chars=[...normalize(text).toLowerCase()],vector=Array(96).fill(0);
    for(let i=0;i<chars.length;i++)vector[parseInt(digest(chars.slice(i,i+2).join('')),16)%96]+=1;
    const length=Math.hypot(...vector)||1;return vector.map(v=>v/length);
  },
};

export function extractiveSummary(text,budget) {
  const lines=[...new Set(text.split(/\n+/).map(s=>s.trim()).filter(Boolean))];
  const kept=[];let length=0;
  for(const line of lines)if(length+[...line].length+1<=budget){kept.push(line);length+=[...line].length+1;}
  return kept.join('\n');
}

export class WorkflowPlatform extends BasePlatform {
  constructor(initial=seed,{embedding=lexicalEmbedding}={}) {
    super(initial);this.embedding=embedding;this.vectors=new Map();this.feedback=[];
    this.files=[];this.fileArchive=[];this.knowledgeNotes=new Map();this.knowledgeOperations=new Map();
    this.workflowEvents=[];this.sequence=0;this.triliumEnabled=true;
    // Preserve imported graph identities as native L3 candidates; provenance is not approval.
    for(const m of this.state.memories) {
      m.relation=Boolean(m.subject&&m.predicate&&m.target);

      if(!m.core||!m.subject)continue;
      const e=this.state.entities.find(e=>e.id===m.subject);
      const noteId=e?.noteId||`prototype-note:${m.subject}`;
      const note=this.ensureNote(noteId,m.subject);
      note.blocks[m.id]={text:m.text,target:m.target,predicate:m.predicate,status:m.status,reason:'既有图谱快照',revision:m.revision};
      m.knowledgeNoteId=noteId;
    }
    const candidates=this.state.memories.filter(m=>!m.core&&(!m.imported||m.id.startsWith('fact:'))&&this.state.agents.every(a=>this.visible(m,a.id)));
    const scope=candidates.find(m=>m.scope.startsWith('project:'))?.scope||'shared';
    const source=candidates.filter(m=>m.scope===scope||m.scope==='shared').slice(0,3);
    const content=source.map(m=>m.text).join('\n\n');
    this.files.push({id:'working-memory',path:'memory/WORKING.md',revision:1,content,
      capacity:Math.max(800,[...content].length*2),automatic:true,scope,
      sourceRefs:source.map(m=>m.id),lastSummary:null});
  }
  event(kind,details) { this.workflowEvents.unshift({id:`workflow-${++this.sequence}`,kind,...details}); }
  ensureNote(id,entityId) {
    if(!this.knowledgeNotes.has(id)) {
      const original=this.state.memories.find(m=>m.noteId===id&&m.id.startsWith('note-content:'));
      this.knowledgeNotes.set(id,{id,entityId,revision:1,indexRevision:1,entityRevision:this.state.entities.find(e=>e.id===entityId)?.revision||1,blocks:{},manualText:original?.text||'',history:[],pending:false});
    }
    return this.knowledgeNotes.get(id);
  }
  file(id,actor) {
    const file=this.files.find(f=>f.id===id);
    if(!file||!this.visible(file,actor))fail('NOT_FOUND','当前范围内没有这个记忆文件。');
    return file;
  }
  fileList(actor) {return structuredClone(this.files.filter(f=>this.visible(f,actor)));}
  ingest(text,{scope,sourceId,sourceRevision,sourceRefs=[],actor}) {
    this.agent(actor);
    if(!this.visible({scope},actor))fail('SCOPE_MISMATCH','不能写入其他 Agent 的私有范围。');
    const chunks=[...new Set(text.split(/\n\s*\n|\n/).map(t=>normalize(t)).filter(Boolean))];
    // Prepare every vector before mutating L2. A provider failure leaves the file intact.
    const identifiers=new Map();
    const prepared=chunks.map(content=>{
      const same=this.state.memories.find(m=>(m.scope===scope||(m.scope==='shared'&&scope.startsWith('project:')))&&normalize(m.text)===content);
      const id=same?.id||`file-fact:${digest(scope+'\n'+content)}`;
      if(!same&&this.state.memories.some(m=>m.id===id))fail('IDENTITY_COLLISION','内容身份发生冲突，未归档或压缩。');
      if(identifiers.has(id)&&identifiers.get(id)!==content)fail('IDENTITY_COLLISION','批次内身份冲突，未归档或压缩。');
      identifiers.set(id,content);
      return {content,id,same,vector:this.embedding.embed(content)};
    });
    for(const p of prepared) {
      if(!p.same) {
        const memory={id:p.id,revision:1,text:p.content,status:'candidate',core:false,pinned:false,
          importance:'normal',scope,history:[],evidence:[{id:`${sourceId}:${sourceRevision}`,
            kind:'memory-file',text:`记忆文件 ${sourceId} · 第 ${sourceRevision} 版`,strong:false,
            sourceRefs:[...sourceRefs],lineage:`${sourceId}:${sourceRevision}`}],sourceFileId:sourceId};
        this.state.memories.push(memory);this.projections.set(p.id,{revision:1,summary:'',note:'',dirty:false});
      }
      this.vectors.set(p.id,{revision:p.same?.revision||1,provider:this.embedding.id,semantic:this.embedding.semantic,values:p.vector});
    }
    return prepared.map(p=>p.id);
  }
  saveFile(id,{text,capacity,automatic,expectedRevision},actor) {
    const f=this.file(id,actor);
    if(f.revision!==expectedRevision)fail('REVISION_CONFLICT','记忆文件已更新，请重新读取。');
    if(!Number.isInteger(capacity)||capacity<100||capacity>100000)fail('CAPACITY_INVALID','文件容量应在 100–100000 字符之间。');
    const next={...f,content:text,capacity,automatic,revision:f.revision+1};
    const full=[...text].length>=capacity;
    const auto=automatic&&[...text].length>=Math.floor(capacity*.8);
    if(full||auto)return this.summarizeFile(id,{mode:full?'capacity':'automatic',next},actor);
    Object.assign(f,next);this.event('file-save',{sourceId:id,revision:f.revision,actor});return structuredClone(f);
  }
  summarizeFile(id,{mode='manual',manualText,next}={},actor) {
    const current=this.file(id,actor),f=next||current;
    if(!['manual','automatic','capacity'].includes(mode))fail('MODE_INVALID','不支持这种总结方式。');
    const budget=Math.floor(f.capacity*.4);
    const summary=manualText===undefined?extractiveSummary(f.content,budget):manualText.trim();
    if([...summary].length>budget)fail('SUMMARY_TOO_LONG',`总结不能超过 ${budget} 字符。`);
    const revision=f.revision;
    const ids=this.ingest(f.content,{scope:f.scope,sourceId:f.id,sourceRevision:revision,sourceRefs:f.sourceRefs,actor});
    this.fileArchive.push({fileId:id,revision,content:f.content,memoryIds:ids,mode});
    const compact=summary||'原始内容已归档到记忆库，可按来源文件检索。';
    Object.assign(current,f,{content:compact,revision:revision+1,lastSummary:{mode,method:manualText===undefined?'extractive':'user-written',memoryIds:ids,sourceRevision:revision}});
    this.event('file-summary',{sourceId:id,revision:current.revision,mode,memoryIds:ids,actor});
    return structuredClone(current);
  }
  indexMemory(id,actor) {
    const m=this.get(id,actor);
    if(m.knowledgeStale)fail('INDEX_STALE','先回写 Trilium 最新版本，不能为旧索引建立向量。');
    const values=this.embedding.embed(m.text);
    this.vectors.set(id,{revision:m.revision,provider:this.embedding.id,semantic:this.embedding.semantic,values});
  }
  similar(query,actor) {
    const v=this.embedding.embed(query);
    return this.list(actor).filter(m=>!m.knowledgeStale&&this.vectors.get(m.id)?.revision===m.revision).map(m=>{
      const entry=this.vectors.get(m.id);return {...m,similarity:entry.values.reduce((s,x,i)=>s+x*v[i],0)};
    }).sort((a,b)=>b.similarity-a.similarity).slice(0,10);
  }
  search(actor,query,options) {return super.search(actor,query,options).filter(m=>!m.knowledgeStale);}
  graph(actor,options) {return super.graph(actor,options).filter(m=>!m.knowledgeStale);}
  summary(actor) {return super.summary(actor).map(m=>({...m,ready:m.ready&&!this.get(m.id,actor).knowledgeStale,text:this.get(m.id,actor).knowledgeStale?'':m.text}));}
  feedbackOn(id,kind,reason,actor) {
    const m=this.get(id,actor);
    if(!['helpful','wrong'].includes(kind)||!reason.trim())fail('FEEDBACK_REQUIRED','请选择反馈类型并填写原因。');
    this.feedback.push({memoryId:id,revision:m.revision,kind,reason,actor});
    if(kind==='wrong')super.apply({operationId:`feedback-${++this.sequence}`,kind:'dispute',memoryId:id,expectedRevision:m.revision,actor,data:{reason}});
    this.event('feedback',{memoryId:id,kind,actor});
  }
  deriveRelation(id,{subject,predicate,target,reason,confirmed},actor) {
    const source=this.get(id,actor);
    if(!this.state.entities.some(e=>e.id===subject)||!this.state.entities.some(e=>e.id===target)||!predicate.trim()||!reason.trim())fail('RELATION_INVALID','请选择既有实体，填写关系和来源依据。');
    const same=this.state.memories.find(m=>m.scope===source.scope&&m.subject===subject&&m.predicate===predicate&&m.target===target);
    if(same)return structuredClone(same);
    const key=`derived:${digest(JSON.stringify([source.scope,subject,predicate,target]))}`;
    if(this.state.memories.some(m=>m.id===key))fail('IDENTITY_COLLISION','关系身份冲突，未新增记录。');
    const a=this.state.entities.find(e=>e.id===subject),b=this.state.entities.find(e=>e.id===target);
    const m={id:key,revision:1,text:`${a.name} ${predicate} ${b.name}`,subject,predicate,target,relation:true,
      core:false,pinned:false,status:confirmed?'confirmed':'candidate',importance:'normal',scope:source.scope,history:[],
      evidence:[{id:`source:${id}:${source.revision}`,kind:'user-structured',text:reason,strong:Boolean(confirmed),sourceRefs:[id],lineage:id}]};
    this.state.memories.push(m);this.projections.set(key,{revision:1,note:'',summary:'',dirty:false});
    this.event('derive-relation',{memoryId:key,sourceId:id,actor});return structuredClone(m);
  }
  validateKnowledge(m,data) {
    if(!m.subject||!m.predicate||!m.target)fail('STRUCTURE_REQUIRED','请先明确主体、关系与目标。');
    const target=this.state.entities.find(e=>e.id===(data.target||m.target));
    if(!target||!data.text?.trim()||!data.text.includes(target.name)||!data.reason?.trim())fail('KNOWLEDGE_INVALID','请确认内容、既有目标实体和更正依据。');
  }
  knowledgeWrite(op,{promotion=false}={}) {
    if(!op.operationId)fail('OPERATION_ID_REQUIRED','操作需要唯一标识。');
    const fingerprint=JSON.stringify(op),done=this.knowledgeOperations.get(op.operationId);
    if(done){if(done.fingerprint!==fingerprint)fail('OPERATION_REUSED','操作标识不能复用为不同内容。');return structuredClone(done.result);}
    const m=this.get(op.memoryId,op.actor);
    if(m.revision!==op.expectedRevision)fail('REVISION_CONFLICT','记忆版本已变化，请重新读取。');
    if(promotion&&(m.status!=='confirmed'||!m.evidence.some(e=>e.strong)))fail('NOT_CONFIRMED','晋升需要已证实的来源。');
    const data=promotion?{text:m.text,target:m.target,reason:'已证实事实晋升'}:op.data;
    this.validateKnowledge(m,data);
    const e=this.state.entities.find(e=>e.id===m.subject);
    const id=m.knowledgeNoteId||e.noteId||e.prototypeNoteId||`prototype-note:${e.id}`;
    const existing=this.knowledgeNotes.get(id);
    if(existing&&(op.expectedNoteRevision??existing.revision)!==existing.revision)fail('NOTE_CONFLICT','Trilium 版本已变化，未覆盖笔记。');
    const note=this.ensureNote(id,e.id);
    note.history.push({revision:note.revision,blocks:structuredClone(note.blocks),manualText:note.manualText});
    note.blocks[m.id]={text:data.text.trim(),target:data.target||m.target,predicate:data.predicate||m.predicate,status:m.status,reason:data.reason,revision:existing?.blocks[m.id]?.revision??m.revision,changed:true};
    if(data.manualText!==undefined)note.manualText=data.manualText;
    note.revision+=1;note.pending=true;
    if(!e.noteId)e.prototypeNoteId=id;
    const live=this.state.memories.find(x=>x.id===m.id);
    live.knowledgeNoteId=id;
    // External changes stay isolated until the plugin imports them.
    this.event('trilium-write',{memoryId:m.id,noteId:id,noteRevision:note.revision,actor:op.actor,origin:op.data?.origin||'promotion'});
    const result={noteId:id,noteRevision:note.revision,pending:true};
    this.knowledgeOperations.set(op.operationId,{fingerprint,result});return result;
  }
  apply(op) {
    const replay=this.operations.has(op.operationId);
    const result=super.apply(op);
    if(!replay&&['correct','promote','dispute','confirm'].includes(op.kind)) {
      this.vectors.delete(op.memoryId);
      this.event('native-knowledge-change',{memoryId:op.memoryId,actor:op.actor});
      if(result.core){const entity=this.state.entities.find(e=>e.id===result.subject);const note=this.ensureNote(entity.noteId||`prototype-note:${entity.id}`,entity.id);this.state.memories.find(m=>m.id===result.id).knowledgeNoteId=note.id;}
    }
    return result;
  }
  noteEdit(op) {
    if(!this.triliumEnabled)fail('PLUGIN_DISABLED','Trilium 同步插件已停用。');
    return this.knowledgeWrite({...op,data:{...op.data,origin:'trilium'}});
  }
  pluginStatus(note,actor) {
    const blocks=Object.entries(note.blocks).filter(([id])=>this.visible(this.state.memories.find(m=>m.id===id),actor));
    const localChanged=(this.state.entities.find(e=>e.id===note.entityId)?.revision||1)!==(note.entityRevision||1)||blocks.some(([id,b])=>this.get(id,actor).revision!==b.revision)||this.list(actor).some(m=>m.core&&m.subject===note.entityId&&!note.blocks[m.id]);
    return {localChanged,remoteChanged:note.pending,conflict:localChanged&&note.pending};
  }
  pushKnowledge(id,actor) {
    if(!this.triliumEnabled)fail('PLUGIN_DISABLED','Trilium 同步插件已停用。');
    const note=this.knowledgeNotes.get(id);
    if(!note)fail('NOT_FOUND','没有找到映射笔记。');
    if(note.pending)fail('SYNC_CONFLICT','笔记有未导入修改，先核对，不能覆盖人工内容。');
    if(Object.keys(note.blocks).some(key=>!this.visible(this.state.memories.find(m=>m.id===key),actor)))fail('SCOPE_MISMATCH','不能跨范围同步实体笔记。');
    const memories=this.list(actor).filter(m=>m.core&&m.subject===note.entityId);
    if(!this.pluginStatus(note,actor).localChanged)return;
    note.history.push({revision:note.revision,blocks:structuredClone(note.blocks),manualText:note.manualText});
    for(const m of memories) {
      note.blocks[m.id]={text:m.text,target:m.target,predicate:m.predicate,status:m.status,reason:'原生图谱同步',revision:m.revision};
      this.state.memories.find(x=>x.id===m.id).knowledgeNoteId=id;
    }
    const entity=this.state.entities.find(e=>e.id===note.entityId);note.entityRevision=entity.revision||1;note.entitySnapshot={name:entity.name,type:entity.type,description:entity.description||''};
    note.revision++;note.indexRevision=note.revision;
    this.event('plugin-push',{noteId:id,actor});
  }
  pullKnowledge(id,actor) {
    if(!this.triliumEnabled)fail('PLUGIN_DISABLED','Trilium 同步插件已停用。');
    const note=this.knowledgeNotes.get(id);
    if(!note)fail('NOT_FOUND','没有找到映射笔记。');
    if(Object.keys(note.blocks).some(key=>!this.visible(this.state.memories.find(m=>m.id===key),actor)))fail('SCOPE_MISMATCH','不能跨范围同步实体笔记。');
    if(!note.pending)return;
    if(this.pluginStatus(note,actor).localChanged)fail('SYNC_CONFLICT','图谱与笔记均有修改，需人工合并；双方内容均已保留。');
    for(const [key,b] of Object.entries(note.blocks)) {
      const m=this.state.memories.find(m=>m.id===key);
      if(b.changed) {
        // Parsing a note is not an automatic trust upgrade.
        const result=super.apply({operationId:`plugin:${id}:${note.revision}:${key}`,kind:'correct',memoryId:key,expectedRevision:m.revision,actor,data:{text:b.text,target:b.target,reason:b.reason,origin:'trilium'}});
        const live=this.state.memories.find(x=>x.id===key);
        if(b.predicate){live.history.at(-1).predicate=live.predicate;live.predicate=b.predicate;}
        live.status=b.status;m.pendingKnowledge=false;
        b.revision=result.revision;b.changed=false;
        this.vectors.delete(key);
      }
    }
    note.indexRevision=note.revision;note.pending=false;
    this.event('plugin-pull',{noteId:id,actor});
  }
  sync(id,actor) {super.sync(id,actor);}
  syncAll(actor) {super.syncAll(actor);}
  template(id,actor) {
    const m=this.get(id,actor),e=this.state.entities.find(e=>e.id===m.subject);
    const note=this.knowledgeNotes.get(m.knowledgeNoteId||e?.noteId||e?.prototypeNoteId);
    const blocks=note?Object.entries(note.blocks):[[m.id,{text:m.text,target:m.target,status:m.status}]];
    return `# ${e?.name||'知识实体'}\n\n## 是什么\n${e?.type||'待明确'}\n\n## 用途与范围\n${m.scope}\n\n## 关系与事实\n${blocks.map(([key,b])=>`- [${key}] ${b.text}（${b.status}）`).join('\n')}\n\n## 来源与可信度\n${m.evidence.map(x=>`- ${x.id}：${x.text}`).join('\n')}\n\n## 时间\n最后核实：待明确；不以笔记创建时间替代事实有效期。\n\n## 同步标识\n实体：${e?.id||''}\n笔记：${note?.id||'晋升时复用既有笔记或分配原型标识'}\n笔记版本：${note?.revision||'未写入'}\n索引版本：${note?.indexRevision||'未写入'}\n\n## 人工补充与既有资料\n${note?.manualText||'（保留人工编辑区）'}\n`;
  }
}
