import {useEffect,useState} from 'react';
import {api,type AnalysisPhase,type AnalysisReport,type Marker,type Pose} from './api';

const tabs=[
  {id:'entry',label:'起步',hint:'重点回看扫脚与初始支撑。'},
  {id:'connection',label:'接圈',hint:'重点回看支撑转换及连续衔接，不以圈数评分。'},
] as const;

export function AnalysisPanel({clipId,pose,markers,onSeek}:{clipId:string;pose:Pose;markers:Marker[];onSeek:(frame:number)=>void}){
  const [phase,select]=useState<AnalysisPhase>('entry');
  const [report,setReport]=useState<AnalysisReport|null>(null);
  const [error,setError]=useState(false);
  useEffect(()=>{
    let active=true;
    api.analysis(clipId).then(data=>{
      if(!active)return;
      if(data.schemaVersion!==1||data.clipId!==clipId)throw Error('分析版本不匹配');
      setReport(data);
    }).catch(()=>{if(active)setError(true)});
    return()=>{active=false};
  },[clipId]);
  const tab=tabs.find(p=>p.id===phase)!;
  const stage=report?.stages[phase];
  const anchors=markers.filter(m=>m.label===tab.label);
  const ready=stage?.status==='ready';
  const score=ready?stage.score:null;
  function locate(f:number){return Number.isInteger(f)&&f>=0&&f<pose.frames.length;}
  function position(f:number){return (pose.frames[f][0]/pose.timebase).toFixed(3)+' s · 第 '+(f+1)+' 帧';}
  return <section className="box analysis" aria-label="AI 建议与评分">
    <div className="analysis-heading"><h2>AI 建议与评分</h2>
      <span className="analysis-state">{error?'读取失败':!stage?'读取中':ready?'已生成':stage.status==='insufficient_data'?'证据不足':'规则未接入'}</span>
    </div>
    <div className="analysis-toggle" role="group" aria-label="动作阶段">
      {tabs.map(t=><button key={t.id} aria-pressed={t.id===phase} onClick={()=>select(t.id)}>{t.label}</button>)}
    </div>
    <p className="phase-hint">{tab.hint}</p>
    <div className="score-row"><b>阶段评分</b><span>{score?score.value+' / '+score.max:'未评分'}</span></div>
    {ready&&report?.rubricVersion&&<small className="rubric">评价规则版本 {report.rubricVersion}</small>}
    <div className="suggestion">
      <b>AI 建议</b>
      {!stage&&<p>{error?'无法读取分析接口。':'正在读取分析状态。'}</p>}
      {stage?.status==='unconfigured'&&<p>评价规则尚未接入，暂不生成建议。</p>}
      {stage?.status==='insufficient_data'&&<p>当前片段没有足够可靠的观测，不生成建议。</p>}
      {ready&&stage.suggestions.length===0&&<p>当前阶段没有建议。</p>}
      {ready&&stage.suggestions.map(item=><article key={item.id}>
        <strong>{item.title}</strong><p>{item.body}</p>
        {item.evidence.filter(e=>locate(e.frame)).map((e,i)=><button key={i} onClick={()=>onSeek(e.frame)}>{e.label} · {position(e.frame)}</button>)}
      </article>)}
    </div>
    <div className="analysis-anchors"><b>人工标记</b>
      {anchors.length===0&&<p>还没有{tab.label}标记。</p>}
      {anchors.filter(m=>locate(m.frame)).map(m=><button key={m.frame} onClick={()=>onSeek(m.frame)}>{position(m.frame)}</button>)}
    </div>
  </section>;
}
