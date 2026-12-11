/* Reviewed, packaged contributions are navigation, never executable manifests. */
export function createPluginManifestReader({call,active,publish}){
 let latest=0;
 const obsolete=()=>{const error=Error('插件列表已有新请求，请使用当前结果。');error.name='ScopeChangedError';return error;};
 return async(args={})=>{
  if(!active())throw obsolete();const ticket=++latest;
  try{const result=await call('plugin_list',args);if(!active()||ticket!==latest)throw obsolete();
   if(!Array.isArray(result?.items))throw Error('CLIENT_RESPONSE_INVALID');publish(result.items);return result;
  }catch(error){if(!active()||ticket!==latest)throw obsolete();if(error.name!=='ScopeChangedError')publish([]);throw error;}
 };
}

export function graphContributions(items){
 if(!Array.isArray(items))return [];
 const found=items.filter(item=>item?.manifest?.id==='trilium');
 if(found.length!==1)return [];
 const item=found[0],manifest=item.manifest;
 if(item.enabled!==true||item.compatible!==true||item.review_required!==false||!Number.isInteger(item.revision)||item.revision<1||manifest.api_version!==1||!Array.isArray(manifest.capabilities)||!manifest.capabilities.includes('graph.sync')||!Array.isArray(manifest.contributions)||!manifest.contributions.includes('graph.toolbar')||!Array.isArray(item.effective_grants)||!item.effective_grants.includes('graph.sync'))return [];
 return [{pluginId:'trilium',command:'trilium-sync',label:'知识同步'}];
}

export function createGraphContributions({button,navigate}){
 let actions=[],parent=null,current=()=>false,epoch=0,nodes=[];
 function detach(){epoch++;for(const node of nodes)node.remove();nodes=[];}
 function paint(){detach();if(!parent||!current())return;const ticket=epoch;
  for(const action of actions){const node=button(action.label,()=>{if(ticket!==epoch||!current())return;navigate(action.command);});node.setAttribute('data-plugin-command',action.command);parent.append(node);nodes.push(node);}
 }
 function unmount(){detach();parent=null;current=()=>false;}
 return {
  update(items){actions=graphContributions(items);paint();},
  mount(container,isCurrent){parent=container;current=isCurrent;paint();},
  unmount,
  clear(){actions=[];unmount();},
 };
}
