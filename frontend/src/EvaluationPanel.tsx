import {useMemo,useState} from 'react';
import type {AnalysisReport,Deviation,FrameMetrics,MetricView,Pose,SegmentView} from './api';
import {frameAtRatio,tickAtFrame} from './timeline';
import {repeatedDeviations,segAtFrame,segmentJudged} from './segments';

export {jointStatuses,segAtFrame} from './segments';
export type {JointStatus} from './segments';

// One colour per side, same across cycles; entry segments reuse the
// back/left colours with diagonal stripes so the entry is identifiable.
// IDLE/UNKNOWN stay grey: blank time is 未判定， never a phase colour.
export const PHASE_COLORS:Record<string,string>={
  E_BACK:'#e07a5f',P_BACK:'#e07a5f',
  E_LEFT:'#b388eb',P_LEFT:'#b388eb',
  P_FRONT:'#c9f97d',
  P_RIGHT:'#ffb96b',
  IDLE:'#4a5552',UNKNOWN:'#39413f'};
export const PHASE_SIDE:Record<string,string>={
  E_BACK:'后',P_BACK:'后',E_LEFT:'左',P_LEFT:'左',P_FRONT:'前',P_RIGHT:'右',
  IDLE:'未判定',UNKNOWN:'未判定'};

const fmt=(v:number|null,unit:string)=>v===null?'—':
  (unit==='deg'?v.toFixed(1)+'°':unit==='s'?v.toFixed(2)+' s':v.toFixed(2));
const signed=(v:number)=> (v>0?'+':'')+v.toFixed(1)+'°';

export const segTitle=(s:SegmentView)=>
  (s.cycle===null?'':s.cycle===1?'起步':'第 '+s.cycle+' 圈')+
  (s.cycle===null?'':' · ')+s.phaseLabel;

export const anchorBadge=(s:SegmentView)=>s.anchorCorrected?'人工修正':
  s.anchorSource==='automatic_validated'?'自动定位（已验证）':
  s.anchorSource==='automatic_experimental'||s.anchorSource==='automatic'?
  '自动定位（实验版，未验证）'+
    (s.anchorConfidence!==null?' · 置信度 '+Math.round(s.anchorConfidence*100)+'%':''):
  '人工辅助';

export const CYCLE_STATUS_LABEL:Record<string,string>={
  supported:'已确认完整圈',uncertain:'候选圈·证据不足',
  rejected:'候选圈·已拒绝',incomplete:'未闭合',not_applicable:'不适用'};

export const PIPELINE_LABEL:Record<string,string>={
  extracting:'提取骨架',segmenting:'自动切分',evaluating:'阶段评价',
  done:'完成',failed:'失败',not_configured:'未配置'};

function Band({m}:{m:MetricView}) {
  if(!m.reference&&m.value!==null)
    return <div className="band unavailable"><span>无参考带 · 仅实测，不判定</span></div>;
  if(m.deviation==='unavailable'||!m.reference||m.value===null)
    return <div className="band unavailable"><span>证据不足 · 不判定</span></div>;
  const {lower,upper,target}=m.reference;
  const v=m.displayValue??m.value;
  const lo=Math.min(lower,v),hi=Math.max(upper,v);
  const pad=Math.max((hi-lo)*0.18,1e-6),d0=lo-pad,d1=hi+pad;
  const x=(n:number)=>((n-d0)/(d1-d0)*100)+'%';
  const out=m.deviation!=='inside';
  const label=m.reference.circularOffsets
    ?`${m.label} 相对中位偏移 ${signed(v)}，参考偏移区间 ${fmt(lower,m.unit)} 到 ${fmt(upper,m.unit)}（中位 ${fmt(target,m.unit)}）`
    :`${m.label} 实测 ${fmt(m.value,m.unit)}，参考区间 ${fmt(lower,m.unit)} 到 ${fmt(upper,m.unit)}`;
  return <div className="band" role="img" aria-label={label}>
    <div className="band-range" style={{left:x(lower),width:`calc(${x(upper)} - ${x(lower)})`}}/>
    <div className="band-target" style={{left:x(m.reference.circularOffsets?0:target)}}/>
    <div className={'band-dot'+(out?' out':'')} style={{left:x(v)}}/>
  </div>;
}

const DIR:Record<Deviation,string>={inside:'区间内',below:'偏低',above:'偏高',unavailable:'证据不足'};
const DIR_FRAME:Record<Deviation,string>={inside:'区间内',below:'低于参考分布（单帧）',above:'高于参考分布（单帧）',unavailable:'证据不足'};

function MetricRow({m,evidence,onSeek,singleFrame}:{m:MetricView;evidence?:boolean;onSeek?:(f:number)=>void;singleFrame?:boolean}){
  const frame=m.evidenceFrames[0];
  const circular=!!m.reference?.circularOffsets;
  const refText=!m.reference?'无参考带':circular
    ?`偏移 P10–P90 ${fmt(m.reference.lower,m.unit)} ~ ${fmt(m.reference.upper,m.unit)}（相对中位 ${fmt(m.reference.target,m.unit)}）`
    :`P10–P90 ${fmt(m.reference.lower,m.unit)} ~ ${fmt(m.reference.upper,m.unit)}`;
  const valueText=m.value===null?'—':circular&&m.displayValue!==null
    ?'相对中位 '+signed(m.displayValue):fmt(m.value,m.unit);
  return <div className={'metric'+(m.deviation==='unavailable'?' dim':'')}>
    <div className="metric-head">
      <span className="metric-label">{m.label}</span>
      <span className="metric-ref">{refText}</span>
      <span className={'metric-val '+m.deviation}>{valueText} · {!m.reference&&m.value!==null?'无参考带':(singleFrame?DIR_FRAME:DIR)[m.deviation]}</span>
    </div>
    <Band m={m}/>
    {evidence&&frame!==undefined&&onSeek&&
      <div className="metric-foot"><span/>
        <button className="link" onClick={()=>onSeek(frame)}>证据帧 {frame+1}</button></div>}
  </div>;
}

export type StripSegment={phase:string;phaseLabel:string;startFrame:number;
  endFrameExclusive:number;anchorFrame:number|null;cycle:number|null;
  cycleStatus:string|null;evidenceStatus:string|null;
  title:string};

/** Phase segmentation strip, rendered directly under the progress bar
 *  in the same-width container. Widths and click picking both use real
 *  PTS ticks (frameAtRatio), so VFR boundaries line up and seek right;
 *  the final segment extends to endTick, not the last frame's start. */
export function PhaseStrip({segments,pose,curFrame,onSeek}:{
  segments:StripSegment[];pose:Pose;curFrame:number;onSeek:(f:number)=>void}){
  const total=pose.endTick||pose.frames[pose.frames.length-1][0];
  const cur=segAtFrame(segments,curFrame);
  const click=(e:React.MouseEvent<HTMLDivElement>)=>{
    const r=e.currentTarget.getBoundingClientRect();
    onSeek(frameAtRatio(pose,(e.clientX-r.left)/r.width));
  };
  return <div className="phase-strip" onClick={click} role="slider"
      aria-label="阶段切分条，点击跳转到对应帧" aria-valuenow={curFrame+1}>
    {segments.map((s,i)=>{
      const left=tickAtFrame(pose,s.startFrame)/total*100;
      const width=Math.max((tickAtFrame(pose,s.endFrameExclusive)
        -tickAtFrame(pose,s.startFrame))/total*100,0.4);
      const entry=s.phase.startsWith('E_');
      const unjudged=s.phase==='IDLE'||s.phase==='UNKNOWN'
        ||(s.cycleStatus!==null&&s.cycleStatus!=='supported'
           &&s.cycleStatus!=='not_applicable');
      return <div key={i}
        className={'phase-seg'+(i===cur?' cur':'')+(entry?' entry':'')
          +(unjudged?' unjudged':'')}
        style={{left:left+'%',width:width+'%',
          backgroundColor:PHASE_COLORS[s.phase]??'#888'}}
        title={s.title}>
        <span>{entry&&s.phase==='E_BACK'?'起步·':''}{PHASE_SIDE[s.phase]}</span>
      </div>;})}
  </div>;
}

export function PhaseLegend(){
  return <div className="phase-legend">
    {[['后','#e07a5f'],['左','#b388eb'],['前','#c9f97d'],['右','#ffb96b']].map(([k,c])=>
      <span key={k}><i style={{background:c}}/>{k}侧</span>)}
    <span><i className="entry-swatch"/>起步段（斜纹）</span>
    <span><i style={{background:'#4a5552'}}/>未判定/候选（灰）</span>
    <span className="phase-note">切分条与进度条同宽对齐，色块宽=阶段真实时长（PTS），点击按 PTS 跳转</span>
  </div>;
}

function frameMetricView(m:MetricView,value:number|null,hasPose:boolean):MetricView{
  if(!hasPose||value===null||!m.reference)
    return {...m,value,displayValue:null,
      deviation:value===null||!hasPose?'unavailable':'unavailable',
      evidenceFrames:[]};
  const ref=m.reference;
  const v=ref.circularOffsets?((value-ref.target+180)%360+360)%360-180:value;
  const deviation:Deviation=v<ref.lower?'below':v>ref.upper?'above':'inside';
  return {...m,value,displayValue:v,deviation,evidenceFrames:[]};
}

export function EvaluationPanel({report,frameMetrics,curFrame,onSeek,onCorrect,onReanalyze}:{
  report:AnalysisReport|null;frameMetrics:FrameMetrics|null;curFrame:number;
  onSeek:(f:number)=>void;
  onCorrect:(segmentId:string,frame:number|null)=>void;
  onReanalyze:(mode:'all'|'evaluation')=>void}){
  const [all,setAll]=useState(false);
  const ev=report?.evaluation;
  const segments=ev?.segments??[];
  const selected=segments.length?segAtFrame(segments,curFrame):-1;
  const seg=selected>=0?segments[selected]:undefined;
  const judged=!ev?.stale&&segmentJudged(seg);
  const repeated=useMemo(()=>ev?repeatedDeviations(ev.segments):[],[ev]);
  if(!report)return <section className="box"><h2>动作评价</h2><p>读取中…</p></section>;
  const pipe=report.pipeline;
  const row=frameMetrics?.frames[curFrame];
  // Frame layer is independent of stage judgement: measurements exist
  // for every imported clip; reference bands only with an evaluation.
  const frameRows:MetricView[]=(frameMetrics?.metricMeta??[])
    .filter(meta=>meta.core)
    .map(meta=>{
      const base=ev?.stale?undefined:seg?.metrics.find(m=>m.key===meta.key);
      const view:MetricView=base??{key:meta.key,label:meta.label,
        unit:meta.unit,core:meta.core,value:null,displayValue:null,
        deviation:'unavailable',outsideDistance:null,evidenceStatus:null,
        evidenceFrames:[],reference:null};
      return frameMetricView(view,row?.metrics[meta.key]??null,!!row?.hasPose);
    });
  const frameLayer=<>
    <div className="layer-head frame-layer"><h3>当前帧参数</h3>
      <span className="layer-sub">第 {curFrame+1} 帧 · 单帧实测</span></div>
    <p className="phase-hint">单帧仅供参考，以阶段汇总为准；单帧偏出参考分布
      不等同动作错误。{frameMetrics&&!frameMetrics.mirrorKnown
        ?'尚无阶段评价，左右方向未归一，无参考带。':''}</p>
    {!row?<p className="empty">逐帧指标读取中…</p>:
     !row.hasPose?<p className="frame-missing">该帧无骨骼（未检出），不判定，不拿插值冒充实测。</p>:
     <>
       {row.coreVisible<row.coreTotal&&
         <p className="frame-missing">该帧核心点可见 {row.coreVisible}/{row.coreTotal}，
           低置信关节显示为证据不足。</p>}
       {frameRows.map(m=><MetricRow key={m.key} m={m} singleFrame/>)}
     </>}
  </>;
  const staleOldJob=!!pipe?.staleNotConfigured;
  const pipelineBanner=pipe&&<div className="pipeline-banner" role="status">
    <b>流水线：{staleOldJob?'旧任务待重新分析'
      :(PIPELINE_LABEL[pipe.stage]??pipe.stage)}</b>
    {pipe.segmentation.message&&<span>{pipe.segmentation.message}</span>}
    {pipe.stage==='evaluating'&&pipe.segmentation.status==='ready'
      &&<span>切分已就绪，评价处理中</span>}
    {pipe.evaluation.message&&pipe.stage!=='not_configured'
      &&pipe.stage!=='evaluating'
      &&<span>{pipe.evaluation.message}</span>}
    {(pipe.stage==='not_configured'||pipe.stage==='failed'||pipe.stage==='done')&&
      (staleOldJob
        ?<button className="primary" onClick={()=>onReanalyze('all')}>
          重新分析（模型已就绪）</button>
        :<button className="link" onClick={()=>onReanalyze('all')}>重跑切分和评价</button>)}
    {report.segmentation&&pipe.segmentation.status==='ready'&&(pipe.stage==='done'||pipe.stage==='failed')&&
      <button className="link" disabled={report.corrections?.status==='pending_reanalysis'}
        title={report.corrections?.status==='pending_reanalysis'?'锚点修正待重新分析，先完成修正重算或恢复原始锚点':undefined}
        onClick={()=>onReanalyze('evaluation')}>仅更新评价</button>}
  </div>;
  const cyclesBlock=report.cycles.candidateCycles>0&&<div className="cycles-block">
    <p>候选圈 {report.cycles.candidateCycles} · 已确认完整圈 {report.cycles.confirmedCycles}
      <span className="layer-sub">（置信度是证据强度，不是得分）</span></p>
    {report.cycles.items.filter(c=>c.status!=='supported').map((c,i)=>
      <p key={i} className="cycle-reason">第{c.cycle}圈 {CYCLE_STATUS_LABEL[c.status]??c.status}
        {c.reasons.length?'：'+c.reasons.join('；'):''}</p>)}
  </div>;
  if(!ev)return <section className="box eval" aria-label="动作评价">
    <div className="analysis-heading"><h2>动作评价</h2>
      <span className="analysis-state">无阶段评价 · 不评分</span></div>
    {pipelineBanner}
    <p>骨架已可逐帧预览。{staleOldJob
      ?'这是模型就绪前导入的旧任务，尚未切分；点上方“重新分析”即可生成阶段与参数。'
      :pipe?.stage==='not_configured'
      ?'自动切分模型未安装/未配置，阶段与参数不会伪造生成；模型接入后点“重新分析”即可。'
      :'阶段切分与参数产出后在此显示。'}</p>
    {cyclesBlock}
    {frameLayer}
  </section>;
  const core=seg?.metrics.filter(m=>m.core)??[];
  return <section className="box eval" aria-label="动作评价">
    <div className="analysis-heading"><h2>动作评价</h2>
      <span className="analysis-state">参考 {ev.referenceVersion} · 描述性区间，非合格线</span></div>
    {pipelineBanner}
    <p className="phase-hint">切分版本：{report.segmentation?.segmentationVersion??'历史人工切分'}；
      评价引擎：{ev.engineVersion??'历史版本'}；动作档案：{ev.profileVersion??'历史版本'}。</p>
    {ev.stale&&<p className="frame-missing" role="alert">{ev.staleReason}</p>}
    <p className="phase-hint">实测落在参考 P10–P90 外只表示偏出示范分布，
      不等同动作错误，不扣分、无总分。锚点来源：{ev.anchorSource==='automatic_experimental'
        ?'自动切分（实验版，未验证）':ev.anchorSource==='automatic_validated'
        ?'自动切分（已验证）':'人工辅助'}。</p>
    {cyclesBlock}
    {!ev.stale&&repeated.length>0&&<div className="deviation-summary"><b>跨圈重复偏差（结构化结论）</b>
      {repeated.map((t,i)=><p key={i}>{t.phaseLabel}的{t.label}在 {t.n} 个完整圈{t.dir}参考区间</p>)}
    </div>}

    <div className="layer-head"><h3>阶段参数</h3>
      <span className="layer-sub">跟随播放头 · 窗口中位数</span></div>
    {!seg?<div className="unjudged-box" role="status">
      <b>未判定</b>
      <p>播放头不在任何已切分阶段内（起步前、段间间隙或结束后），
        不沿用相邻阶段的指标与关节点状态。</p>
    </div>:!judged?<div className="unjudged-box" role="status">
      <b>未判定 · {segTitle(seg)}</b>
      <p>{seg.cycleStatus?CYCLE_STATUS_LABEL[seg.cycleStatus]??seg.cycleStatus:'证据不足'}
        ，该段不作阶段判定，指标与关节点状态不沿用上一段。</p>
      <button className="link" onClick={()=>onSeek(seg.anchorFrame)}>
        锚点帧 {seg.anchorFrame+1}</button>
    </div>:<>
      <div className="seg-title">
        <b><i className="seg-dot" style={{background:PHASE_COLORS[seg.phase]}}/>
          {segTitle(seg)}</b>
        <button className="link" onClick={()=>onSeek(seg.anchorFrame)}>锚点帧 {seg.anchorFrame+1}</button>
      </div>
      <div className="anchor-row"><span className="anchor-badge">{anchorBadge(seg)}</span>
        <span>帧 {seg.startFrame+1}–{seg.endFrameExclusive} · 修正锚点</span>
        {[-5,-1,1,5].map(d=><button key={d}
          onClick={()=>onCorrect(seg.segmentId,seg.anchorFrame+d)}>{d>0?'+':''}{d} 帧</button>)}
        {seg.anchorCorrected&&<button className="link"
          onClick={()=>onCorrect(seg.segmentId,null)}>恢复原始锚点</button>}
      </div>
      {seg.anchorCorrected&&seg.originalAnchorFrame!==null&&
        <p className="phase-hint">原始锚点帧 {seg.originalAnchorFrame+1}，修正后窗口已重算
          （修订 #{report.corrections.revision}）。</p>}
      {(all?seg.metrics:core).map(m=>
        <MetricRow key={m.key} m={m} evidence onSeek={onSeek}/>)}
      <button className="link" onClick={()=>setAll(!all)}>
        {all?'只看核心指标':'展开全部指标（'+seg.metrics.length+'）'}</button>
    </>}
    {frameLayer}
    <p className="phase-hint">AI 教练建议在页面下方窗口生成，只解读上方结构化偏差，不编造数值。</p>
  </section>;
}
