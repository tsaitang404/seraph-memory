/* Private fixed-knowledge projections. Enqueue only; model work belongs to the same-principal worker. */
const integer=(v,min=0)=>Number.isSafeInteger(v)&&v>=min;
export async function renderResidentSummary({body,call,element:e,button,active,scopeId}){
 const controls=[],field=(label,value,type='text')=>{const l=e('label',label),n=e('input');n.type=type;n.value=value;n.setAttribute('aria-label',label);l.append(n);body.append(l);controls.push(n);return n;};
 body.append(e('p','将当前账号固定的已接受知识压缩为模型草稿。摘要不是新事实或独立证据，不修改知识、置信度或 Agent 文件。生成由同一账号的 worker 执行，需单独启用模型网络。'));
 const state=e('div'),status=e('p'),preview=e('div');
 const target=field('摘要目标字符数',2000,'number');target.min=64;target.max=100000;
 const mode=e('select');mode.setAttribute('aria-label','摘要方式');for(const [value,label] of [['abstractive','归纳转述'],['extractive','原文摘录']]){const option=e('option',label);option.value=value;mode.append(option);}mode.value='abstractive';controls.push(mode);body.append(mode);
 const skill=field('压缩 Skill 标识','memory.compress');body.append(e('p','使用该 Skill 当前已发布的准确版本；自定义提示词请到“处理 Skill”编辑并发布。'));
 let serial=0,reading=false,preparing=false,locked=false;
 const lock=v=>{locked=v;for(const n of controls)n.disabled=v;};
 const invalidate=()=>{serial++;preview.replaceChildren();};
 for(const n of [target,mode,skill])n.addEventListener('input',()=>{if(!locked)invalidate();});
 const refresh=button('刷新摘要状态',load);body.append(refresh,state);
 const prepare=button('预览生成请求',async()=>{
  if(!active()||locked||preparing)return;invalidate();const token=serial;
  const values={target_chars:Number(target.value),mode:mode.value,skill_id:skill.value.trim()};
  if(!integer(values.target_chars,64)||values.target_chars>100000||!['abstractive','extractive'].includes(values.mode)||!values.skill_id||values.skill_id.length>128){status.textContent='请填写 64–100000 字符的目标、摘要方式及 Skill 标识。';return;}
  preparing=true;prepare.disabled=true;
  try{
   const [pins,model,release]=await Promise.all([call('context_pins_inspect',{}),call('model_configuration_get',{}),call('skill_get',{skill_id:values.skill_id})]);
   if(!active()||token!==serial)return;
   if(pins?.schema!=='seraph.context-pins/1'||pins.scope_id!==scopeId||!integer(pins.revision,1)||pins.current_eligibility_checked!==true||!Array.isArray(pins.references)||!pins.references.length||pins.references.length>20||!Array.isArray(pins.items)||pins.items.length!==pins.references.length||!Array.isArray(pins.omitted)||pins.omitted.length)throw Error('RESIDENT_PIN_UNAVAILABLE');
   if(!integer(model?.revision,1)||!model.values)throw Error('MODEL_UNCONFIGURED');
   if(release?.skill_id!==values.skill_id||!integer(release.revision)||!['builtin','published'].includes(release.state)||release.manifest?.purpose!=='compress'||release.manifest.output_contract!=='seraph.compression/1'||typeof release.manifest.instructions!=='string')throw Error('SKILL_INTEGRITY');
   const args={...values,expected_pin_revision:pins.revision,expected_model_revision:model.revision,skill_revision:release.revision};
   preview.append(e('h3','待生成的常驻摘要'),e('p',`固定清单第 ${pins.revision} 版 · ${pins.references.length} 条知识 · 模型配置第 ${model.revision} 版 · ${values.target_chars} 字符`),e('p',`${release.skill_id} · ${release.release_version} · 修订 ${release.revision}`),e('h4','固定版本提示词'),e('pre',release.manifest.instructions),e('p','确认只创建生成任务，不代表任务已经运行或 Agent 已加载。摘要可能遗漏信息，引用不保证语义正确或完整。'));
   let frozen,busy=false,done=false;
   const confirm=button('确认加入摘要队列',async()=>{
    if(!active()||token!==serial||busy||done)return;
    if(!frozen){frozen={...args,operation_id:crypto.randomUUID()};lock(true);}
    busy=true;confirm.disabled=true;
    try{
     const receipt=await call('resident_summary_enqueue',structuredClone(frozen));if(!active()||token!==serial)return;
     if(typeof receipt?.job_id!=='string'||!receipt.job_id||!integer(receipt.generation,1)||!['queued','running','retry_wait','succeeded','failed','cancelled','superseded'].includes(receipt.state)||receipt.model_called!==false||receipt.host_files_changed!==false)throw Error('Unconfirmed receipt');
     done=true;lock(false);status.textContent=`原请求已记录：${receipt.job_id} · 生成序号 ${receipt.generation}。这是入队回执，请刷新查看当前状态；尚未证明摘要完成。`;refresh.disabled=false;
    }catch(error){if(!active()||token!==serial)return;
     if(['REVISION_CONFLICT','RESIDENT_NO_PINS','RESIDENT_PIN_UNAVAILABLE','RESIDENT_INPUT_LIMIT','MODEL_UNCONFIGURED','SKILL_INTEGRITY','NOT_FOUND','FORBIDDEN','INSUFFICIENT_SCOPE','SCOPE_FROZEN','SCOPE_RECOVERY_REQUIRED','INPUT_INVALID'].includes(error.message)){done=true;status.textContent='清单、模型或 Skill 已变化，或当前无法提交。请重新预览后再确认。';lock(false);}
     else{status.textContent='请求结果尚未确认。请原样重试，操作标识和全部版本保持不变。';confirm.textContent='重试原摘要请求';}
    }finally{busy=false;if(active())confirm.disabled=done;}
   });preview.append(confirm);status.textContent='已读取准确版本，确认后才创建任务。';
  }catch(error){if(active()&&token===serial)status.textContent=error.message==='RESIDENT_PIN_UNAVAILABLE'?'请先保存非空且全部有效的固定知识清单。':error.message==='MODEL_UNCONFIGURED'?'请先在设置中配置模型。':'生成预览读取失败或发布版本不匹配，请检查 Skill 后重新预览。';}
  finally{preparing=false;if(active()&&!locked)prepare.disabled=false;}
 });controls.push(prepare);body.append(prepare,status,preview);
 async function load(){if(!active()||reading)return;reading=true;refresh.disabled=true;state.replaceChildren();
  try{const r=await call('resident_summary_get',{});if(!active())return;validate(r);
   const labels={missing:'尚无摘要',pending:'等待执行',ready:'已有可用草稿',stale:'原依据已变化，旧正文已隐藏',failed:'生成失败',superseded:'请求已被替代',cancelled:'请求已取消'};
   state.append(e('h3',labels[r.state]));
   if(r.latest_request)state.append(e('p',`最新请求：${r.latest_request.job_id} · 生成序号 ${r.latest_request.generation} · ${r.latest_request.state}`));
   if(r.state==='ready'){state.append(e('p',`当前成功草稿：${r.job_id} · 生成序号 ${r.generation} · 固定清单第 ${r.pin_revision} 版 · 模型配置第 ${r.model_revision} 版`),e('pre',r.content),e('p','模型草稿；精确引用不证明语义正确或完整。复用前须重新读取。'));const details=e('details');details.append(e('summary','输入知识版本与引用报告'),e('pre',JSON.stringify({references:r.references,report:r.report,skill:r.skill},null,2)));state.append(details);}
  }catch{if(active())state.append(e('p','摘要状态读取失败，不能据此判断没有摘要。'));}
  finally{reading=false;if(active())refresh.disabled=false;}
 }
 await load();
}
function validate(r){
 if(r?.schema!=='seraph.resident-summary/1'||!['missing','pending','ready','stale','failed','superseded','cancelled'].includes(r.state)||r.origin!=='model_candidate'||r.independent_evidence!==false||r.read_only!==true||r.host_files_changed!==false||r.agent_load_confirmed!==false||(r.latest_request!==null&&(typeof r.latest_request?.job_id!=='string'||!integer(r.latest_request.generation,1)||!['queued','running','retry_wait','succeeded','failed','superseded','cancelled'].includes(r.latest_request.state))))throw Error('Invalid summary');
 if(r.state==='ready'){if(typeof r.content!=='string'||typeof r.job_id!=='string'||!integer(r.generation,1)||!integer(r.pin_revision,1)||!integer(r.model_revision,1)||!Array.isArray(r.references)||!r.references.length||!Array.isArray(r.report?.items)||!r.report.items.length||typeof r.skill?.skill_id!=='string'||!integer(r.skill.revision))throw Error('Invalid ready draft');}
 else if(r.content!==null)throw Error('Unexpected stale content');
}
