import {useMemo,useState} from 'react';
import type {AnalysisReport,Deviation,FrameMetrics,MetricView,Pose,SegmentView} from './api';

// One colour per side, same across cycles; entry segments reuse the
// back/left colours with diagonal stripes so the entry is identifiable.
export const PHASE_COLORS:Record<string,string>={
  E_BACK:'#e07a5f',P_BACK:'#e07a5f',
  E_LEFT:'#b388eb',P_LEFT:'#b388eb',
  P_FRONT:'#c9f97d',
  P_RIGHT:'#ffb96b'};
export const PHASE_SIDE:Record<string,string>={
  E_BACK:'后',P_BACK:'后',E_LEFT:'左',P_LEFT:'左',P_FRONT:'前',P_RIGHT:'右'};

const fmt=(v:number|null,unit:string)=>v===null?'—':
  (unit==='deg'?v.toFixed(1)+'°':unit==='s'?v.toFixed(2)+' s':v.toFixed(2));

export const segTitle=(s:SegmentView)=>
  (s.cycle===1?'起步':'第 '+s.cycle+' 圈')+' · '+s.phaseLabel;

export const anchorBadge=(s:SegmentView)=>s.anchorCorrected?'人工修正':
  s.anchorSource==='automatic_validated'||s.anchorSource==='automatic'?
  '自动定位'+(s.anchorConfidence!==null?' · 置信度 '+Math.round(s.anchorConfidence*100)+'%':''):
  '人工辅助';

/** Metric -> landmark indices whose dot carries that metric's status.
 *  Stage-window deviation drives the colour (stable while scrubbing);
 *  any associated metric outside the band turns the joint red. */
export const METRIC_JOINTS:Record<string,number[]> = {
  left_knee_angle:[25], right_knee_angle:[26],
  left_hip_angle:[23], right_hip_angle:[24],
  left_elbow_angle:[13], right_elbow_angle:[14],
  leg_open_angle:[27,28],
  hip_height_shoulder:[23,24],
  ankle_height_difference:[27,28],
  left_ankle_height:[27], right_ankle_height:[28],
  trunk_tilt:[11,12,23,24],
  shoulder_hip_angle:[11,12,23,24],
};
export type JointStatus='ok'|'out'|'na';
export function jointStatuses(seg:SegmentView|undefined):Record<number,JointStatus>{
  const out:Record<number,JointStatus>={};
  if(!seg)return out;
  for(const m of seg.metrics){
    if(!m.core)continue;
    for(const j of METRIC_JOINTS[m.key]??[]){
      if(m.deviation==='below'||m.deviation==='above')out[j]='out';
      else if(m.deviation==='inside'&&out[j]!=='out')out[j]='ok';
      else if(!out[j])out[j]='na';
    }
  }
  return out;
}

/** Segment containing frame f; before first anchor -> first segment,
 *  in a gap / after the end -> nearest preceding segment. */
export function segAtFrame(segments:SegmentView[],f:number):number{
  let best=0;
  for(let i=0;i<segments.length;i++){
    if(f>=segments[i].anchorFrame)best=i;
    if(f>=segments[i].anchorFrame&&f<segments[i].endFrame)return i;
  }
  return best;
}

function Band({m}:{m:MetricView}){
  if(m.deviation==='unavailable'||!m.reference||m.value===null)
    return <div className="band unavailable"><span>证据不足 · 不判定</span></div>;
  const {lower,upper,target}=m.reference;
  const v=m.displayValue??m.value;
  const lo=Math.min(lower,v),hi=Math.max(upper,v);
  const pad=Math.max((hi-lo)*0.18,1e-6),d0=lo-pad,d1=hi+pad;
  const x=(n:number)=>((n-d0)/(d1-d0)*100)+'%';
  const out=m.deviation!=='inside';
  return <div className="band" role="img"
      aria-label={`${m.label} 实测 ${fmt(m.value,m.unit)}，参考区间 ${fmt(lower,m.unit)} 到 ${fmt(upper,m.unit)}`}>
    <div className="band-range" style={{left:x(lower),width:`calc(${x(upper)} - ${x(lower)})`}}/>
    <div className="band-target" style={{left:x(m.reference.circularOffsets?0:target)}}/>
    <div className={'band-dot'+(out?' out':'')} style={{left:x(v)}}/>
  </div>;
}

const DIR:Record<Deviation,string>={inside:'区间内',below:'偏低',above:'偏高',unavailable:'证据不足'};

function MetricRow({m,evidence,onSeek}:{m:MetricView;evidence?:boolean;onSeek?:(f:number)=>void}){
  const frame=m.evidenceFrames[0];
  return <div className={'metric'+(m.deviation==='unavailable'?' dim':'')}>
    <div className="metric-head">
      <span className="metric-label">{m.label}</span>
      <span className="metric-ref">{m.reference?
        `P10–P90 ${fmt(m.reference.lower,m.unit)} ~ ${fmt(m.reference.upper,m.unit)}`:'无参考带'}</span>
      <span className={'metric-val '+m.deviation}>{fmt(m.value,m.unit)} · {DIR[m.deviation]}</span>
    </div>
    <Band m={m}/>
    {evidence&&frame!==undefined&&onSeek&&
      <div className="metric-foot"><span/>
        <button className="link" onClick={()=>onSeek(frame)}>证据帧 {frame+1}</button></div>}
  </div>;
}

/** Phase segmentation strip, rendered directly under the progress bar
 *  in the same-width container. Widths are proportional to real frame
 *  timestamps so boundaries line up with the video timeline and the
 *  automatic segmentation can be checked against it frame by frame. */
export function PhaseStrip({segments,pose,curFrame,onSeek}:{
  segments:SegmentView[];pose:Pose;curFrame:number;onSeek:(f:number)=>void}){
  const total=pose.endTick||pose.frames[pose.frames.length-1][0];
  const tick=(f:number)=>pose.frames[Math.max(0,Math.min(pose.frames.length-1,f))][0];
  const cur=segAtFrame(segments,curFrame);
  const click=(e:React.MouseEvent<HTMLDivElement>)=>{
    const r=e.currentTarget.getBoundingClientRect();
    const ratio=Math.max(0,Math.min(1,(e.clientX-r.left)/r.width));
    onSeek(Math.round(ratio*(pose.frames.length-1)));
  };
  return <div className="phase-strip" onClick={click} role="slider"
      aria-label="阶段切分条，点击跳转到对应帧" aria-valuenow={curFrame+1}>
    {segments.map((s,i)=>{
      const left=tick(s.anchorFrame)/total*100;
      const width=Math.max((tick(s.endFrame)-tick(s.anchorFrame))/total*100,0.4);
      const judged=s.counts.inside+s.counts.below+s.counts.above;
      const entry=s.phase.startsWith('E_');
      return <div key={i}
        className={'phase-seg'+(i===cur?' cur':'')+(entry?' entry':'')}
        style={{left:left+'%',width:width+'%',backgroundColor:PHASE_COLORS[s.phase]??'#888',
          opacity:judged?1:0.35}}
        title={`${segTitle(s)} · 帧 ${s.anchorFrame+1}–${s.endFrame} · ${anchorBadge(s)}`}>
        <span>{entry&&s.phase==='E_BACK'?'起步·':''}{PHASE_SIDE[s.phase]}</span>
      </div>;})}
  </div>;
}

export function PhaseLegend(){
  return <div className="phase-legend">
    {[['后','#e07a5f'],['左','#b388eb'],['前','#c9f97d'],['右','#ffb96b']].map(([k,c])=>
      <span key={k}><i style={{background:c}}/>{k}侧</span>)}
    <span><i className="entry-swatch"/>起步段（斜纹）</span>
    <span className="phase-note">切分条与进度条同宽对齐，色块宽=阶段真实时长，边界刻度=锚点帧</span>
  </div>;
}

function frameMetricView(m:MetricView,value:number|null,hasPose:boolean):MetricView{
  if(!hasPose||value===null||!m.reference)
    return {...m,value:null,displayValue:null,deviation:'unavailable',evidenceFrames:[]};
  const ref=m.reference;
  const v=ref.circularOffsets?((value-ref.target+180)%360+360)%360-180:value;
  const deviation:Deviation=v<ref.lower?'below':v>ref.upper?'above':'inside';
  return {...m,value,displayValue:v,deviation,evidenceFrames:[]};
}

export function EvaluationPanel({report,frameMetrics,curFrame,onSeek,onCorrect}:{
  report:AnalysisReport|null;frameMetrics:FrameMetrics|null;curFrame:number;
  onSeek:(f:number)=>void;
  onCorrect:(seg:number,frame:number|null)=>void}){
  const [all,setAll]=useState(false);
  const ev=report?.evaluation;
  const segments=ev?.segments??[];
  const selected=segments.length?segAtFrame(segments,curFrame):0;
  const seg=segments[selected];
  const repeated=useMemo(()=>{
    if(!ev)return[];
    const tally=new Map<string,{label:string;dir:string;n:number}>();
    for(const s of ev.segments)for(const m of s.metrics){
      if(!m.core||(m.deviation!=='below'&&m.deviation!=='above'))continue;
      const k=m.key+m.deviation;
      const t=tally.get(k)??{label:m.label,dir:m.deviation==='below'?'低于':'高于',n:0};
      t.n++;tally.set(k,t);
    }
    return [...tally.values()].filter(t=>t.n>=2).sort((a,b)=>b.n-a.n).slice(0,4);
  },[ev]);
  if(!report)return <section className="box"><h2>动作评价</h2><p>读取中…</p></section>;
  if(!ev||!seg)return <section className="box"><h2>动作评价</h2>
    <p>评价引擎尚未接入这段视频。阶段切分与参数由纯骨骼算法产出后在此显示。</p>
    <p className="empty">不生成虚拟结果，不评分。</p></section>;
  const core=seg.metrics.filter(m=>m.core);
  const row=frameMetrics?.frames[curFrame];
  const beforeFirst=curFrame<segments[0].anchorFrame;
  return <section className="box eval" aria-label="动作评价">
    <div className="analysis-heading"><h2>动作评价</h2>
      <span className="analysis-state">参考 {ev.referenceVersion} · 描述性区间，非合格线</span></div>
    <p className="phase-hint">阶段切分与参数为纯骨骼算法口径；锚点当前{anchorBadge(seg)}。
      实测落在参考 P10–P90 外只表示与示范分布有偏差，不扣分、无总分。</p>
    {repeated.length>0&&<div className="deviation-summary"><b>重复偏差（结构化结论）</b>
      {repeated.map((t,i)=><p key={i}>{t.label}在 {t.n} 个阶段段{t.dir}参考区间</p>)}
    </div>}

    <div className="layer-head"><h3>阶段参数</h3>
      <span className="layer-sub">跟随播放头 · 窗口中位数</span></div>
    <div className="seg-title">
      <b><i className="seg-dot" style={{background:PHASE_COLORS[seg.phase]}}/>
        {segTitle(seg)}{beforeFirst?'（播放头在起步锚点之前）':''}</b>
      <button className="link" onClick={()=>onSeek(seg.anchorFrame)}>锚点帧 {seg.anchorFrame+1}</button>
    </div>
    <div className="anchor-row"><span className="anchor-badge">{anchorBadge(seg)}</span>
      <span>帧 {seg.anchorFrame+1}–{seg.endFrame} · 修正锚点</span>
      {[-5,-1,1,5].map(d=><button key={d} onClick={()=>onCorrect(selected,seg.anchorFrame+d)}>{d>0?'+':''}{d} 帧</button>)}
      {seg.anchorCorrected&&<button className="link" onClick={()=>onCorrect(selected,null)}>恢复算法/原始锚点</button>}
    </div>
    {(all?seg.metrics:core).map(m=>
      <MetricRow key={m.key} m={m} evidence onSeek={onSeek}/>)}
    <button className="link" onClick={()=>setAll(!all)}>
      {all?'只看核心指标':'展开全部指标（'+seg.metrics.length+'）'}</button>

    <div className="layer-head frame-layer"><h3>当前帧参数</h3>
      <span className="layer-sub">第 {curFrame+1} 帧 · 单帧实测</span></div>
    <p className="phase-hint">单帧仅供参考，以阶段汇总为准。阈值范围与阶段层同一参考带；
      区间内绿色、区间外红色。</p>
    {!row?<p className="empty">逐帧指标读取中…</p>:
     !row.hasPose?<p className="frame-missing">该帧无骨骼（未检出），不判定，不拿插值冒充实测。</p>:
     <>
       {row.coreVisible<row.coreTotal&&
         <p className="frame-missing">该帧核心点可见 {row.coreVisible}/{row.coreTotal}，
           低置信关节显示为证据不足。</p>}
       {core.map(m=><MetricRow key={m.key}
         m={frameMetricView(m,row.metrics[m.key]??null,row.hasPose)}/>)}
     </>}
    <p className="phase-hint">AI 教练建议在页面下方窗口生成，只解读上方结构化偏差，不编造数值。</p>
  </section>;
}
