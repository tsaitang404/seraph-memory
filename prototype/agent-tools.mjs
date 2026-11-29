import { PlatformError } from './model.mjs';
const str={type:'string'},num={type:'integer'},obj={type:'object'};
const tool=(name,layer,description,properties={},required=Object.keys(properties))=>({name,layer,description,inputSchema:{type:'object',properties,required,additionalProperties:false}});
export const memoryTools=[
 tool('memory_l1_read','L1','读取当前身份可访问的完整缓存文件及版本。',{id:str}),
 tool('memory_l1_write','L1','版本化写入缓存；自动提取先于压缩，满容量先归档。',{id:str,text:str,capacity:num,automatic:{type:'boolean'},expectedRevision:num}),
 tool('memory_l1_compress','L1','先归档原文并写入 L2，成功后压缩；不会更改用户画像。',{id:str}),
 tool('memory_l1_extract','L1→L2','按固定 Skill 版本提取候选，验证来源及唯一性，复用已有知识。',{id:str}),
 tool('memory_l2_read','L2','读取知识、来源、版本及证据置信分；低分不等于已证实。',{id:str}),
 tool('memory_l2_feedback','L2','提交有用或错误反馈，错误会阻止召回并产生查实任务。',{id:str,kind:str,reason:str}),
 tool('memory_l2_assess','L2','重新计算证据策略分，按阈值查实或晋升；不接收模型自报概率。',{id:str}),
 tool('memory_verification_tasks','L2','领取本 Agent 可访问且版本仍有效的待查实任务。'),
 tool('memory_verification_report','L2','回报可追溯查实证据，校验任务身份与知识版本，自动重评。',{taskId:str,expectedRevision:num,evidence:str,verified:{type:'boolean'}}),
 tool('memory_adjust','L2/L3','提交明确既有 ID 的实体或关系调整提案；受阈值、作用域和版本约束。实体 data 含 name/type/reason/expectedRevision；关系含 text/target/predicate/reason。',{memoryId:str,expectedRevision:num,kind:str,entityId:str,operationId:str,data:obj},['memoryId','expectedRevision','kind','data']),
 tool('memory_l2_promote','L2→L3','按自动策略检查晋升；未达到置信阈值、证据或结构要求不会写 L3。',{id:str}),
 tool('memory_l3_read','L3','读取当前身份可见的长期知识及版本，保留来源和关系 ID。'),
 tool('memory_l3_edit','L3','对长期实体/关系提交版本化调整，沿用同一身份、证据门槛及历史。',{memoryId:str,expectedRevision:num,kind:str,entityId:str,operationId:str,data:obj},['memoryId','expectedRevision','kind','data']),
 tool('memory_automation_run','L1→L3','执行当前作用域的自动流程，返回结果和查实任务；原型仅本地算法。'),
];
export function callMemoryTool(platform,name,args,actor){
 platform.agent(actor);const definition=memoryTools.find(t=>t.name===name);
 if(!definition||!args||typeof args!=='object'||Array.isArray(args))throw new PlatformError('TOOL_INVALID','未知工具或输入格式错误。');
 const s=definition.inputSchema;
 if(s.required.some(k=>!Object.hasOwn(args,k))||Object.keys(args).some(k=>!s.properties[k])||Object.entries(args).some(([k,v])=>s.properties[k].type==='integer'?!Number.isInteger(v):s.properties[k].type==='object'?(!v||typeof v!=='object'||Array.isArray(v)):typeof v!==s.properties[k].type))throw new PlatformError('TOOL_INPUT','工具参数不符合输入契约。');
 const a=platform.automation;
 switch(name){
 case 'memory_l1_read':return structuredClone(platform.file(args.id,actor));
 case 'memory_l1_write':return platform.saveFile(args.id,args,actor);
 case 'memory_l1_compress':return platform.summarizeFile(args.id,{mode:'automatic'},actor);
 case 'memory_l1_extract':return a.extract(args.id,actor);
 case 'memory_l2_read':return {...platform.get(args.id,actor),assessment:a.score(platform.get(args.id,actor))};
 case 'memory_l2_feedback':platform.feedbackOn(args.id,args.kind,args.reason,actor);return a.evaluate(args.id,actor);
 case 'memory_l2_assess':case 'memory_l2_promote':return a.evaluate(args.id,actor);
 case 'memory_verification_tasks':return a.pending(actor);
 case 'memory_verification_report':return a.report(args.taskId,args,actor);
 case 'memory_adjust':case 'memory_l3_edit':if(name==='memory_l3_edit'&&!platform.get(args.memoryId,actor).core)throw new PlatformError('LAYER_INVALID','这条知识尚未进入 L3。');return a.adjust(args,actor);
 case 'memory_l3_read':return platform.graph(actor);
 case 'memory_automation_run':return a.run(actor);
 }
}
export function agentToolView({esc}){return `<section class="panel section-gap"><div class="panel-head"><h2>各层 Agent 工具接口</h2></div><div class="panel-body"><p class="muted">本地可调用接口契约；尚未发布 MCP 服务。身份由适配器传入，不允许工具参数指定其他 Agent。写入保留来源、版本与历史，重复导入复用身份。</p>${memoryTools.map(t=>`<details><summary>${esc(t.layer)} · ${esc(t.name)}</summary><p>${esc(t.description)}</p><pre>${esc(JSON.stringify(t.inputSchema,null,2))}</pre></details>`).join('')}</div></section>`;}
