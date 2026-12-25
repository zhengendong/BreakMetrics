export type Marker={frame:number,label:'起步'|'接圈'};
export type Point=[number,number,number]|null;
export type Pose={timebase:number,width:number,height:number,endTick:number,frames:[number,Point[]|null][],detected:number,roi:number[]|null,clip_sha256?:string,pose_model?:{name:string,sha256:string,running_mode?:string,roi_mode?:string}};
export type AnalysisPhase='entry'|'connection';
export type Evidence={frame:number,label:string};
export type AnalysisStage={
  status:'unconfigured'|'insufficient_data'|'ready';
  score:{value:number,max:number}|null;
  suggestions:{id:string,title:string,body:string,evidence:Evidence[]}[];
};
export type PipelineStage='extracting'|'segmenting'|'evaluating'|'done'|'failed'|'not_configured';
export type Pipeline={
  stage:PipelineStage;
  // Runtime now vs this job's recorded history: a historical
  // not_configured with modelAvailable is staleNotConfigured (old job
  // awaiting reanalysis), not a missing model.
  modelAvailable?:boolean;modelMessage?:string|null;
  staleNotConfigured?:boolean;
  segmentation:{status:string;message:string|null;version?:string|null;
    templateVersion?:string|null;revision?:string;validated?:boolean};
  evaluation:{status:string;message:string|null;revision:string|null;
    referenceVersion:string|null};
};
export type CycleItem={attempt:number|null;cycle:number|null;startFrame:number;
  closureFrame:number|null;status:string;reasons:string[]};
export type SegmentationSegment={segmentId:string;attempt:number|null;
  cycle:number|null;phase:string;phaseLabel:string;startFrame:number;
  endFrameExclusive:number;anchorFrame:number|null;startTick:number;
  endTick:number;anchorSource:string|null;anchorConfidence:number|null;
  evidenceStatus:string|null;cycleStatus:string};
export type SegmentationView={schemaVersion:number;segmentationVersion:string;
  templateVersion:string;parameterVersion:string;revision:string|null;
  validated:boolean;mirror:boolean|null;segments:SegmentationSegment[];
  cycles:CycleItem[];episodes:{startFrame:number;endFrameExclusive:number;
  terminalState:string}[]};
export type AnalysisReport={
  schemaVersion:1;clipId:string;action:'flare';rubricVersion:string|null;
  score:null;
  stages:Record<AnalysisPhase,AnalysisStage>;
  pipeline:Pipeline|null;
  segmentation:SegmentationView|null;
  cycles:{candidateCycles:number;confirmedCycles:number;items:CycleItem[]};
  corrections:{revision:number;status:string;history:unknown[]};
  evaluation:EvaluationView|null;
};
export type Job={id:string;name:string;status:'queued'|'processing'|'ready'|'failed',roi?:number[]|null,processed?:number,total?:number,frames?:number,detected?:number,error?:string,pipeline?:Pipeline};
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
  frameMetrics:(id:string)=>request<FrameMetrics>(base(id)+'/frame-metrics'),
  markers:(id:string)=>request<Marker[]>(base(id)+'/markers'),
  save:(id:string,m:Marker[])=>request<Marker[]>(base(id)+'/markers',post(m)),
  saveAnchor:(id:string,segmentId:string,anchorFrame:number|null)=>
    request<{revision:number;status:string}>(base(id)+'/anchors',post({segmentId,anchorFrame})),
  reanalyze:(id:string,mode:'all'|'evaluation'='all')=>request<{id:string}>(base(id)+'/reanalyze',post({mode})),
  coachConfig:()=>request<CoachConfig>('/api/ai-coach/config'),
  saveCoachConfig:(c:CoachConfigInput)=>request<CoachConfig>('/api/ai-coach/config',post(c)),
  coachPrompt:(id:string)=>request<CoachPrompt>(base(id)+'/ai-coach/prompt'),
  coachGenerate:(id:string)=>request<{advice:string;model:string|null;evaluationRevision:string|null}>(base(id)+'/ai-coach/generate',post({})),
};
export type CoachConfig={configured:boolean;provider:string;baseUrl:string;model:string;
  keyMasked:string|null;source:string};
export type CoachConfigInput={provider:string;baseUrl:string;model:string;
  apiKey:string;clearKey?:boolean};
export type CoachPrompt={messages:{role:string;content:string}[];note:string;
  evaluationRevision:string|null};
export type Deviation='inside'|'below'|'above'|'unavailable';
export type MetricView={key:string;label:string;unit:string;core:boolean;value:number|null;displayValue:number|null;
  circular?:boolean;
  deviation:Deviation;outsideDistance:number|null;evidenceStatus:string|null;
  evidenceFrames:number[];reference:{target:number;lower:number;upper:number;
  circularOffsets:boolean;dancers:number|null;windows:number|null}|null};
export type SegmentView={segmentId:string;attempt:number|null;cycle:number|null;phase:string;phaseLabel:string;
  stage:AnalysisPhase;startFrame:number;anchorFrame:number;endFrame:number;endFrameExclusive:number;
  originalAnchorFrame:number|null;anchorSeconds:number|null;
  windowFrames:number[];counts:Record<Deviation,number>;metrics:MetricView[];
  anchorSource:string|null;anchorConfidence:number|null;anchorCorrected:boolean;
  cycleStatus:string|null;evidenceStatus:string|null};
export type EvaluationView={status:string|null;referenceVersion:string|null;engineVersion?:string|null;profileVersion?:string|null;windowVersion?:string|null;
  anchorSource:string|null;mirror:boolean|null;limitations:string[];segments:SegmentView[];
  segmentationRevision:string|null;evaluationRevision:string|null;score:null;
  stale:boolean;staleReason:string|null};
export type FrameMetricRow={frame:number;hasPose:boolean;coreVisible:number;coreTotal:number;
  metrics:Record<string,number|null>};
export type FrameMetrics={status:string;scalePx:number|null;mirror:boolean;
  mirrorKnown:boolean;visibilityGate:number;note:string;
  metricMeta:{key:string;label:string;unit:string;core:boolean}[];
  frames:FrameMetricRow[]};
