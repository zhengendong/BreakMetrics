export type Marker={frame:number,label:'起步'|'接圈'};
export type Point=[number,number,number]|null;
export type Pose={timebase:number,width:number,height:number,endTick:number,frames:[number,Point[]|null][],detected:number,roi:number[]|null,pose_model?:{name:string,sha256:string}};
export type AnalysisPhase='entry'|'connection';
export type Evidence={frame:number,label:string};
export type AnalysisStage={
  status:'unconfigured'|'insufficient_data'|'ready';
  score:{value:number,max:number}|null;
  suggestions:{id:string,title:string,body:string,evidence:Evidence[]}[];
};
export type AnalysisReport={
  schemaVersion:1;clipId:string;action:'flare';rubricVersion:string|null;
  stages:Record<AnalysisPhase,AnalysisStage>;
};
export type Job={id:string,name:string,status:'queued'|'processing'|'ready'|'failed',roi?:number[]|null,processed?:number,total?:number,frames?:number,detected?:number,error?:string};
async function request<T>(url:string,options?:RequestInit):Promise<T>{
  const r=await fetch(url,options);
  if(!r.ok){const body=await r.json().catch(()=>null);throw Error(body?.error??'请求失败');}
  return r.json();
}
const base=(id:string)=>'/api/clips/'+id;
const post=(body:unknown)=>({method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
export const api={
  list:()=>request<Job[]>('/api/clips'),
  start:(f:File)=>request<{id:string}>('/api/clips',{method:'POST',headers:{'Content-Type':'application/octet-stream','X-Filename':encodeURIComponent(f.name)},body:f}),
  job:(id:string)=>request<Job>(base(id)), pose:(id:string)=>request<Pose>(base(id)+'/pose'),
  video:(id:string)=>base(id)+'/video',
  crop:(id:string,roi:number[])=>request<{id:string}>(base(id)+'/crop',post(roi)),
  analysis:(id:string)=>request<AnalysisReport>(base(id)+'/analysis'),
  markers:(id:string)=>request<Marker[]>(base(id)+'/markers'),
  save:(id:string,m:Marker[])=>request<Marker[]>(base(id)+'/markers',post(m)),
};
