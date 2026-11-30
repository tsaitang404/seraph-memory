export * from '../seraph_platform/web_assets/tag-regions.mjs';
import { seed } from './model.mjs';
export function tagRegionDemo(){
  const demo=structuredClone(seed);
  demo.dataset={kind:'tag-region-demo'};
  const nodes=[['host-a','主机 A',['主机','生产']],['host-b','主机 B',['主机','生产']],['host-c','主机 C',['主机']],['host-d','主机 D',['主机']],['service-a','服务 A',['生产']],['service-b','服务 B',['生产']]];
  demo.entities=nodes.map(([id,name,tags])=>({id:`tag-demo:${id}`,name,tags,type:id.startsWith('host')?'主机':'服务',description:'仅用于标签分组布局演示'}));
  demo.memories=nodes.slice(0,4).map(([id,name],i)=>({id:`tag-demo:relation-${i}`,revision:1,text:`${name} 连接 ${i%2?'服务 B':'服务 A'}`,subject:`tag-demo:${id}`,predicate:'连接',target:`tag-demo:service-${i%2?'b':'a'}`,scope:'project:image-host',core:true,relation:true,pinned:false,status:'confirmed',history:[],evidence:[{id:'tag-demo',kind:'demo',text:'合成布局演示数据，不代表真实资产',strong:true}]}));
  return demo;
}
