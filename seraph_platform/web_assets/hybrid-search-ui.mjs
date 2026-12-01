/* Explicit query only. No automatic provider calls, persistence, writes or promotion. */
export function renderHybridSearch({body,call,element:e,button,active,scopeId,openKnowledge,defaultLayer='L3'}){
 const field=(label,value,type='text')=>{const l=e('label',label),n=e('input');n.type=type;n.value=value;n.setAttribute('aria-label',label);l.append(n);body.append(l);return n;};
 body.append(e('p','关键词读取默认不调用模型。勾选向量检索后，明确提交才会把本次查询发送到已配置的 Embedding 服务；不修改知识或置信度。'));
 const query=field('检索问题或关键词','');query.maxLength=500;
 const layer=e('select');layer.setAttribute('aria-label','检索记忆层');for(const [value,label] of [['L3','L3 已采信知识'],['L2','L2 候选知识（待查实）']]){const option=e('option',label);option.value=value;layer.append(option);}layer.value=defaultLayer;body.append(layer);
 const l=e('label','允许向量检索（发送本次查询）'),semantic=e('input');semantic.type='checkbox';semantic.checked=false;semantic.setAttribute('aria-label','允许向量检索（发送本次查询）');l.append(semantic);body.append(l);
 const limit=field('最多返回条数',20,'number'),candidates=field('每路混合候选上限',50,'number'),confidence=field('最低置信度（空白不过滤）','','number');limit.min=1;limit.max=100;candidates.min=1;candidates.max=100;candidates.disabled=true;confidence.min=0;confidence.max=1;confidence.step=.01;
 body.append(e('p','置信度阈值会排除未知或尚未核实的评估。相关度与排名不参与置信度过滤。候选上限不是数据库扫描上限。'));
 const status=e('p'),results=e('div');let serial=0,busy=false;
 const args=()=>({query:query.value.trim(),layer:layer.value,use_semantic:semantic.checked,limit:Number(limit.value),candidate_limit:Number(candidates.value),min_confidence:confidence.value===''?null:Number(confidence.value)});
 const fingerprint=()=>JSON.stringify(args());
 for(const n of [query,layer,semantic,limit,candidates,confidence])n.addEventListener('input',()=>{serial++;candidates.disabled=!semantic.checked;results.replaceChildren();status.textContent='条件已变化，请重新检索。';});
 const search=button('执行知识检索',async()=>{
  if(!active()||busy)return;const request=args(),captured=JSON.stringify(request),token=++serial;results.replaceChildren();
  if(!request.query||[...request.query].length>500||!['L2','L3'].includes(request.layer)||!integer(request.limit,1,100)||!integer(request.candidate_limit,1,100)||(request.use_semantic&&request.candidate_limit<request.limit)||(request.min_confidence!==null&&(!Number.isFinite(request.min_confidence)||request.min_confidence<0||request.min_confidence>1))){status.textContent='请检查查询、条数、候选上限和置信度范围。';return;}
  busy=true;search.disabled=true;status.textContent=request.use_semantic?'正在获取查询向量并读取当前有效知识。':'正在读取关键词匹配。';
  const live=()=>active()&&serial===token&&captured===fingerprint();
  try{const r=await call('memory_hybrid_search',request);if(!live())return;validate(r,request,scopeId);
   status.textContent=`本次返回 ${r.items.length} 条 · ${request.use_semantic?'关键词与向量排名融合':'仅关键词'} · ${request.layer==='L2'?'候选知识，仍需查实':'已采信版本'}。`;
   results.append(e('p','排序分数不是置信度。此结果是读取时快照，打开详情或复用前需要核对准确版本。'));
   if(request.use_semantic){results.append(e('p',`当前有效知识 ${r.eligible} 条 · 本代有索引 ${r.semantic_total} 条 · 未索引 ${r.unindexed} 条`),e('p',`词法匹配 ${r.lexical_total} 条 · 本次候选并集 ${r.total} 条；不是全库知识总量或完整语义召回。`));if(r.candidates_truncated||r.results_truncated)results.append(e('p','候选或结果已按上限截断；不提供混合下一页，新提交会再次发送查询。'));}
   else if(r.next_cursor)results.append(e('p','还有未展示的关键词结果，可调整查询或增加条数；此页没有自动翻页。'));
   if(!r.items.length)results.append(e('p','本次没有匹配结果，不代表没有相关知识。'));
   r.items.forEach((item,index)=>{const card=e('article',undefined,'card');card.append(e('h3',`${index+1} · ${request.layer==='L2'?'候选知识 · 待查实':'已采信知识版本'}`),e('pre',item.body.text),e('p',`知识第 ${item.revision} 版 · 置信度：${item.confidence===null?'未知':item.confidence}`));
    if(item.requires_conflict_review)card.append(e('p','存在结构冲突或检查范围不完整，仍需人工核对。'));
    const ranks=item.retrieval;
    card.append(e('p',request.use_semantic?`关键词排名：${ranks.lexical?.rank??'未进入本次候选'} · 向量排名：${ranks.semantic?.rank??'未进入本次候选'} · 融合分数：${item.score.toFixed(6)}`:`关键词排名：${index+1} · 匹配分数：${item.score}`));
    const details=e('details');details.append(e('summary','准确版本、来源与排序依据'),e('pre',JSON.stringify({assertion_id:item.assertion_id,revision:item.revision,current_revision:item.current_revision,acceptance_revision:item.acceptance_revision,evidence:item.evidence,retrieval:ranks??{lexical:{rank:index+1,score:item.score}}},null,2)));card.append(details,button('查看此知识版本',()=>{if(live())openKnowledge(item.assertion_id,item.revision);}));results.append(card);
   });
  }catch(error){if(!live())return;results.replaceChildren();const messages={MODEL_DISABLED:'宿主未启用模型网络，可取消向量选项后明确执行关键词检索。',MODEL_UNCONFIGURED:'当前空间未配置模型，可取消向量选项后检索。',CREDENTIAL_CONTENT:'查询含凭据样式，已阻止发送到模型。',REVISION_CONFLICT:'模型配置发生变化，请重新检索。',FORBIDDEN:'当前账号缺少检索权限。'};status.textContent=messages[error.message]||'检索失败或结果引用不匹配，未保留旧结果；没有自动重试或改用其他模式。';}
  finally{busy=false;if(active())search.disabled=false;}
 });body.append(search,status,results);
}
const integer=(v,min,max)=>Number.isSafeInteger(v)&&v>=min&&v<=max;
function validate(r,a,scope){
 if(r?.schema!=='seraph.hybrid-search/1'||r.scope_id!==scope||r.layer!==a.layer||r.read_only!==true||r.model_called!==a.use_semantic||r.score_is_confidence!==false||r.complete_recall!==false||r.requires_refresh_before_reuse!==true||!Array.isArray(r.items)||r.items.length>a.limit||!integer(r.total,0,Number.MAX_SAFE_INTEGER)||r.items.length!==Math.min(a.limit,r.total))throw Error('Invalid search');
 if(a.use_semantic){if(r.method!=='reciprocal_rank_fusion'||r.score_type!=='reciprocal_rank'||r.total_kind!=='ranked_candidate_union'||r.rrf_k!==60||!integer(r.model_revision,1,Number.MAX_SAFE_INTEGER)||!integer(r.embedding_generation,1,Number.MAX_SAFE_INTEGER)||r.candidate_limit_per_method!==a.candidate_limit||!integer(r.eligible,0,Number.MAX_SAFE_INTEGER)||!integer(r.semantic_total,0,r.eligible)||r.unindexed!==r.eligible-r.semantic_total||!integer(r.lexical_total,0,r.eligible)||r.total<Math.max(Math.min(r.lexical_total,a.candidate_limit),Math.min(r.semantic_total,a.candidate_limit))||r.total>Math.min(r.lexical_total,a.candidate_limit)+Math.min(r.semantic_total,a.candidate_limit)||r.candidates_truncated!==(r.lexical_total>a.candidate_limit||r.semantic_total>a.candidate_limit)||r.results_truncated!==(r.total>a.limit))throw Error('Invalid coverage');}
 else if(r.method!=='lexical'||r.score_type!=='lexical_occurrences'||r.total_kind!=='lexical_matches'||r.pagination_tool!=='memory_search'||(r.next_cursor!==null&&typeof r.next_cursor!=='string'))throw Error('Invalid lexical mode');
 const seen=new Set();for(const item of r.items){
  const key=JSON.stringify([item.assertion_id,item.revision]);if(typeof item.assertion_id!=='string'||!item.assertion_id||seen.has(key)||item.layer!==a.layer||!integer(item.revision,1,Number.MAX_SAFE_INTEGER)||!integer(item.current_revision,item.revision,Number.MAX_SAFE_INTEGER)||typeof item.body?.text!=='string'||!Array.isArray(item.evidence)||!item.evidence.length||item.evidence.some(v=>typeof v.source_id!=='string'||!integer(v.source_revision,1,Number.MAX_SAFE_INTEGER))||!['unassessed','verified'].includes(item.review_status)||(item.confidence!==null&&(!Number.isFinite(item.confidence)||item.confidence<0||item.confidence>1))||(a.min_confidence!==null&&(item.review_status!=='verified'||item.confidence===null||item.confidence<a.min_confidence))||(a.layer==='L3'&&!integer(item.acceptance_revision,1,Number.MAX_SAFE_INTEGER))||!Number.isFinite(item.score)||item.score<0)throw Error('Invalid knowledge');seen.add(key);
  if(a.use_semantic){const routes=item.retrieval;if(!routes||!Object.keys(routes).length||Object.keys(routes).some(k=>!['lexical','semantic'].includes(k)))throw Error('Invalid ranking');let score=0;
   for(const [name,v]of Object.entries(routes)){if(!integer(v.rank,1,Math.min(a.candidate_limit,name==='lexical'?r.lexical_total:r.semantic_total))||!Number.isFinite(v.score)||(name==='lexical'?v.score_type!=='lexical_occurrences'||v.score<0:v.score_type!=='cosine'||v.score< -1||v.score>1))throw Error('Invalid route');score+=1/(60+v.rank);}
   if(Math.abs(score-item.score)>1e-12)throw Error('Invalid fusion score');
  }else if(!Number.isSafeInteger(item.score))throw Error('Invalid lexical score');
 }
}
