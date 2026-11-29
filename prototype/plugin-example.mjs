// Development fixture only: not automatically registered or executed by the app.
export const examplePlugin={
  manifest:{apiVersion:1,id:'knowledge-export',name:'知识导出示例',version:'0.1.0',capabilities:['knowledge.export'],contributions:[{slot:'graph.toolbar',id:'export',label:'导出预览',command:'knowledge-export.preview'}]},
  activate(context){
    context.registerCommand('knowledge-export.preview','knowledge.export',()=>({message:'这是插件命令示例；未读取或导出数据。'}));
    context.onDispose(()=>{/* Release timers, listeners and other resources here. */});
  },
};
