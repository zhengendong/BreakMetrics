import React,{useEffect,useRef,useState} from 'react';
import {createRoot} from 'react-dom/client';
import {api,type AnalysisReport,type FrameMetrics,type Job,type Marker,type Point,type Pose} from './api';
import {frameAt,frameAtRatio,seekTime,visible} from './timeline';
import './studio.css';
import {anchorBadge,CYCLE_STATUS_LABEL,EvaluationPanel,jointStatuses,PIPELINE_LABEL,PhaseLegend,PhaseStrip,segAtFrame,segTitle,type JointStatus,type StripSegment} from './EvaluationPanel';
import {CoachPanel} from './CoachPanel';

const edges=[[11,12],[11,13],[13,15],[12,14],[14,16],[11,23],[12,24],[23,24],[23,25],[24,26],[25,27],[26,28],[27,29],[28,30],[29,31],[30,32],[27,31],[28,32]];
const left=new Set([11,13,15,23,25,27,29,31]);
const right=new Set([12,14,16,24,26,28,30,32]);
function layer(canvas:HTMLCanvasElement,p:Point[]|null,show:boolean,status:Record<number,JointStatus>={}){
  const ctx=canvas.getContext('2d');if(!ctx)return;
  const w=canvas.width,h=canvas.height;ctx.clearRect(0,0,w,h);if(!show||!p)return;
  const good=(i:number)=>visible(p[i]);
  const xy=(i:number)=>[p[i]![0]*w,p[i]![1]*h] as const;
  ctx.lineWidth=Math.max(2,w/370);ctx.lineCap='round';
  for(const [a,b] of edges){if(!good(a)||!good(b))continue;
    ctx.strokeStyle=left.has(b)?'#81f5cd':right.has(b)?'#ffb96b':'#f0fc70';ctx.beginPath();ctx.moveTo(...xy(a));ctx.lineTo(...xy(b));ctx.stroke();
  }
  // Joint dot colour = stage-summary status: white inside the reference
  // band, red outside it, grey when unjudged / no usable metric (never
  // default white). Red dots drawn larger with a dark rim.
  for(let i=11;i<p.length;i++)if(good(i)){
    const st=status[i]??'na';
    ctx.fillStyle=st==='out'?'#ff3b30':st==='ok'?'#ffffff':'#9aa5a1';
    ctx.beginPath();ctx.arc(...xy(i),Math.max(st==='out'?4:2.5,w/(st==='out'?240:420)),0,Math.PI*2);ctx.fill();
    if(st==='out'){ctx.lineWidth=1.5;ctx.strokeStyle='#2b0d0b';ctx.stroke();}
  }
}
const time=(s:number)=>s.toFixed(3)+' s';
function Workbench({job,pose,onNew}:{job:Job;pose:Pose;onNew:(clip:string)=>void}){
  const v=useRef<HTMLVideoElement>(null),c=useRef<HTMLCanvasElement>(null),index=useRef<HTMLOutputElement>(null),slider=useRef<HTMLInputElement>(null),quality=useRef<HTMLSpanElement>(null);
  const fi=useRef(0),overlayRef=useRef(true),statusRef=useRef<Record<number,JointStatus>>({}),target=useRef<number|null>(null),frameAvailable=useRef(false),seekActive=useRef(false);
  const [report,setReport]=useState<AnalysisReport|null>(null),[frameMetrics,setFrameMetrics]=useState<FrameMetrics|null>(null),[curFrame,setCurFrame]=useState(0),[markers,setMarkers]=useState<Marker[]>([]),[overlay,setOverlay]=useState(true),[playing,setPlaying]=useState(false),[ed,setEd]=useState(false),[roi,setROI]=useState<number[]|null>(null),[err,setErr]=useState(''),[isSaving,saveBusy]=useState(false);
  const drag=useRef<[number,number]|null>(null), saving=useRef(false);
  const setMessage=(e:unknown)=>setErr(e instanceof Error?e.message:'操作失败');
  const refreshReport=()=>{api.analysis(job.id).then(setReport).catch(()=>{});api.frameMetrics(job.id).then(setFrameMetrics).catch(()=>{});};
  useEffect(()=>{refreshReport();api.markers(job.id).then(setMarkers).catch(setMessage);},[job.id]);
  // Later pipeline stages finish after the skeleton: refresh the report
  // whenever the stage moves so segmentation/evaluation appear in place.
  useEffect(()=>{if(job.pipeline)refreshReport();},[job.status,job.pipeline?.stage]);
  async function waitReady(){
    let lastStage:string|undefined;
    for(let i=0;i<240;i++){
      const j=await api.job(job.id);
      // Refresh on every stage move so segmenting/evaluating (and the
      // segmentation landing) show in place, not only at the end.
      if(j.pipeline?.stage!==lastStage){lastStage=j.pipeline?.stage;refreshReport();}
      if(j.status==='ready'||j.status==='failed'){refreshReport();return j;}
      await new Promise(r=>setTimeout(r,600));
    }
    refreshReport();return null;
  }
  function refresh(f:number){const row=pose.frames[f];setCurFrame(f);
    if(index.current)index.current.textContent=time(row[0]/pose.timebase)+' · 第 '+(f+1)+' / '+pose.frames.length+' 帧';
    if(slider.current)slider.current.value=String(f);
    if(c.current)layer(c.current,row[1],overlayRef.current,statusRef.current);
    if(quality.current)quality.current.textContent=row[1]?'低置信关键点隐藏':'本帧无可靠骨架';
  }
  useEffect(()=>{
    const video=v.current!;
    if(!video.requestVideoFrameCallback){setErr('这个浏览器不支持精确帧回调，请使用当前版 Edge 或 Chrome。');return;}
    let handle=0,active=true;
    const frame=(_:number,m:VideoFrameCallbackMetadata)=>{
      if(!active)return;
      const f=frameAt(pose,m.mediaTime);
      fi.current=f;frameAvailable.current=true;
      target.current=null;seekActive.current=false;
      refresh(f);
      handle=video.requestVideoFrameCallback(frame);
    };
    handle=video.requestVideoFrameCallback(frame);refresh(0);
    const qf=Number(new URLSearchParams(location.search).get('frame'));
    if(Number.isFinite(qf)&&qf>0){
      const go=()=>setTimeout(()=>seek(qf-1),150);
      if(video.readyState>=2)go();else video.addEventListener('loadeddata',go,{once:true});
    }
    return ()=>{active=false;video.cancelVideoFrameCallback(handle);};
  },[pose]);
  function seek(k:number){const video=v.current!;
    const f=Math.max(0,Math.min(pose.frames.length-1,k));
    video.pause();
    if(!video.requestVideoFrameCallback)return;
    if(frameAvailable.current&&!video.seeking&&f===fi.current){target.current=null;refresh(f);return;}
    target.current=f;seekActive.current=true;frameAvailable.current=false;
    if(c.current)layer(c.current,null,false);
    video.currentTime=Math.min(seekTime(pose,f),Number.isFinite(video.duration)?video.duration-.00001:Infinity);
  }
  async function writeMarkers(next:Marker[]){if(saving.current)return;saving.current=true;saveBusy(true);try{setMarkers(await api.save(job.id,next));}catch(e){setMessage(e);}finally{saving.current=false;saveBusy(false);}}
  function add(label:Marker['label']){
    v.current?.pause();
    if(seekActive.current||!frameAvailable.current){setErr('请等目标帧显示后再标记。');return;}
    setErr('');const n={frame:fi.current,label};
    if(!markers.some(m=>m.label===n.label&&m.frame===n.frame))void writeMarkers([...markers,n]);
  }
  function coords(e:React.PointerEvent<HTMLDivElement>):[number,number]{
    const r=e.currentTarget.getBoundingClientRect(),clamp=(n:number)=>Math.max(0,Math.min(1,n));
    return [clamp((e.clientX-r.left)/r.width),clamp((e.clientY-r.top)/r.height)];
  }
  function dragTo(e:React.PointerEvent<HTMLDivElement>){if(!ed||!drag.current)return;const [x,y]=coords(e),[a,b]=drag.current;setROI([Math.min(x,a),Math.min(y,b),Math.max(x,a),Math.max(y,b)]);}
  useEffect(()=>{
    const segs=report?.evaluation?.segments;
    const idx=segs?.length?segAtFrame(segs,curFrame):-1;
    statusRef.current=idx>=0&&!report?.evaluation?.stale?jointStatuses(segs![idx],!!report?.evaluation?.mirror):{};
    if(frameAvailable.current)refresh(fi.current);
  },[report,curFrame]);
  const jump=(d:number)=>seek((target.current??fi.current)+d);
  // Strip prefers the full segmentation (IDLE/UNKNOWN/candidate segments
  // included, grey); evaluation segments are the fallback for legacy clips.
  const stripSegments:StripSegment[]=report?.segmentation?.segments.length
    ?report.segmentation.segments.map(s=>({phase:s.phase,
      phaseLabel:s.phaseLabel,startFrame:s.startFrame,
      endFrameExclusive:s.endFrameExclusive,anchorFrame:s.anchorFrame,
      cycle:s.cycle,cycleStatus:s.cycleStatus,evidenceStatus:s.evidenceStatus,
      title:`${s.phaseLabel} · 帧 ${s.startFrame+1}–${s.endFrameExclusive} · `+
        (CYCLE_STATUS_LABEL[s.cycleStatus]??s.cycleStatus)}))
    :(report?.evaluation?.segments??[]).map(s=>({phase:s.phase,phaseLabel:s.phaseLabel,
      startFrame:s.startFrame,endFrameExclusive:s.endFrameExclusive,
      anchorFrame:s.anchorFrame,cycle:s.cycle,cycleStatus:s.cycleStatus,
      evidenceStatus:s.evidenceStatus,
      title:`${segTitle(s)} · 帧 ${s.startFrame+1}–${s.endFrameExclusive} · ${anchorBadge(s)}`+
        (s.cycleStatus?' · '+(CYCLE_STATUS_LABEL[s.cycleStatus]??s.cycleStatus):'')}));
  async function apply(){if(!roi)return;try{const {id}=await api.crop(job.id,roi);onNew(id)}catch(e){setMessage(e)}}
  return <><div className="workspace">
    <section className="screen">
      <div className="panelhead"><strong>{job.name}</strong><span>{pose.pose_model?.name??"历史骨架 · 模型未记录"} · 2D</span></div>
      <div className={'stage'+(ed?' selecting':'')} style={{aspectRatio:pose.width+'/'+pose.height}} onPointerDown={e=>{if(!ed)return;drag.current=coords(e);e.currentTarget.setPointerCapture(e.pointerId);setROI(null)}} onPointerMove={dragTo} onPointerUp={e=>{dragTo(e);drag.current=null}} onPointerCancel={()=>{drag.current=null}}>
        <video ref={v} src={api.video(job.id)} preload="auto" playsInline muted onPlay={()=>setPlaying(true)} onPause={()=>setPlaying(false)} onEnded={()=>setPlaying(false)} onError={()=>setErr('无法解码播放副本，请尝试 Edge 或 Chrome。')}/>
        <canvas ref={c} width={pose.width} height={pose.height} aria-label="与原片实时对齐的 2D 骨架"/>
        {ed&&roi&&<div className="selection" style={{left:roi[0]*100+'%',top:roi[1]*100+'%',width:(roi[2]-roi[0])*100+'%',height:(roi[3]-roi[1])*100+'%'}}/>}
      </div>
      <div className="controls">
        <button className="primary" onClick={()=>{const x=v.current!;if(x.paused)void x.play().catch(setMessage);else x.pause()}}>{playing?'暂停':'播放'}</button>
        <button onClick={()=>jump(-1)}>上一帧</button><button onClick={()=>jump(1)}>下一帧</button>
        <select aria-label="播放速度" defaultValue="1" onChange={e=>{v.current!.playbackRate=Number(e.currentTarget.value)}}><option value=".25">0.25×</option><option value=".5">0.5×</option><option value="1">1×</option></select>
        <label><input type="checkbox" checked={overlay} onChange={e=>{overlayRef.current=e.target.checked;setOverlay(e.target.checked);if(frameAvailable.current)refresh(fi.current)}}/> 2D 骨架</label>
        <output ref={index} aria-label="当前帧"/>
      </div>
      <div className="timeline">
        <div className="timeline-stack">
          <div className="progress-bar" role="slider" aria-label="视频进度条，点击跳转"
            aria-valuenow={curFrame+1} aria-valuemax={pose.frames.length}
            onPointerDown={e=>{const r=e.currentTarget.getBoundingClientRect();
              seek(frameAtRatio(pose,(e.clientX-r.left)/r.width));}}>
            <div className="progress-fill" style={{width:(pose.frames[curFrame][0]/pose.endTick*100)+'%'}}/>
            {markers.map(m=><span key={m.label+m.frame} className="marker-tick"
              style={{left:(pose.frames[m.frame][0]/pose.endTick*100)+'%'}} title={m.label+' 帧 '+(m.frame+1)}/>)}
          </div>
          {stripSegments.length
            ?<PhaseStrip segments={stripSegments} pose={pose} curFrame={curFrame} onSeek={seek}/>
            :<div className="phase-strip empty-strip">{report?.pipeline?.segmentation.message??'阶段切分待算法产出'}</div>}
          <div className="playhead" style={{left:(pose.frames[curFrame][0]/pose.endTick*100)+'%'}}/>
        </div>
        <input ref={slider} className="frame-slider" type="range" min="0" max={pose.frames.length-1} defaultValue="0" aria-label="逐帧时间轴" onInput={e=>seek(+e.currentTarget.value)}/>
        <div className="times"><span>0.000 s</span><span>{time(pose.endTick/pose.timebase)}</span></div>
        {stripSegments.length>0&&<PhaseLegend/>}
      </div>
      <div className="panelhead small"><span ref={quality}/>
        <span className="joint-legend"><i className="dot ok"/>白点=该关节参数在参考分布内
        <i className="dot out"/>红点=偏出参考分布，不等同动作错误
        <i className="dot na"/>灰点=未判定/证据不足</span></div>
    </section>
    <aside>
      <section className="box"><h2>动作标记</h2><p>在原片上找到关键帧，标记后可一键回看。</p>
        <div className="row"><button disabled={isSaving} onClick={()=>add('起步')}>标记起步</button><button disabled={isSaving} onClick={()=>add('接圈')}>标记接圈</button></div>
        {markers.length===0&&<p className="empty">尚无标记</p>}
        {markers.map((m,i)=><div className="marker" key={m.label+m.frame}><button onClick={()=>seek(m.frame)}><b>{m.label}</b><span>{time(pose.frames[m.frame][0]/pose.timebase)} · 帧 {m.frame+1}</span></button><button disabled={isSaving} aria-label={'删除标记 '+(i+1)} onClick={()=>void writeMarkers(markers.filter((_,j)=>i!==j))}>删除</button></div>)}
      </section>
      <section className="box"><h2>分析对象</h2><p>{job.roi?'已在选区内推理。':'默认识别单人。如果有人经过，可框选舞者活动范围后重新分析。'}</p>
        <div className="row"><button onClick={()=>{v.current?.pause();setEd(!ed);setROI(null)}}>{ed?'取消框选':'框选分析区域'}</button>{ed&&<button className="primary" disabled={!roi} onClick={()=>void apply()}>重新分析</button>}</div>
      </section>
      <EvaluationPanel report={report} frameMetrics={frameMetrics} curFrame={curFrame} onSeek={seek}
        onReanalyze={(mode)=>{setErr('');api.reanalyze(job.id,mode).then(()=>{refreshReport();return waitReady();}).catch(setMessage);}}
        onCorrect={(segmentId,frame)=>{
          setErr('');
          api.saveAnchor(job.id,segmentId,
            frame===null?null:Math.max(0,Math.min(pose.frames.length-1,frame)))
            .then(()=>waitReady())
            .then(()=>api.analysis(job.id))
            .then(r=>{setReport(r);
              const f=r.evaluation?.segments.find(s=>s.segmentId===segmentId)?.anchorFrame;
              if(f!==undefined)seek(f);})
            .catch(setMessage);
        }}/>
      {err&&<p role="alert" className="warning">{err}</p>}
    </aside>
  </div>
  <CoachPanel clipId={job.id}
    hasEvaluation={!!report?.evaluation?.segments.length}
    evaluationRevision={report?.evaluation?.evaluationRevision??null}
    blockedReason={job.status==='processing'?'评价仍在处理中，完成后才能生成建议'
      :report?.evaluation?.stale?(report.evaluation.staleReason??'待重新分析')
      :null}/></>;
}
function App(){
  const [jobs,setJobs]=useState<Job[]>([]),[selected,pick]=useState<string|null>(null),[job,setJob]=useState<Job|null>(null),[pose,setPose]=useState<Pose|null>(null),[importing,imp]=useState(false),[error,err]=useState('');
  const file=useRef<HTMLInputElement>(null);
  async function list(){const j=await api.list();setJobs(j);return j;}
  useEffect(()=>{let active=true;list().then(j=>{if(active&&j.length)pick(j[0].id)}).catch(e=>err(e.message));return()=>{active=false}},[]);
  useEffect(()=>{if(!selected)return;let active=true,timer:number|undefined,poseLoaded=false;
    setJob(null);setPose(null);err('');
    // Skeleton previews as soon as pose.json exists; polling continues
    // through segmentation/evaluation so later stages land in place and
    // a later failure never hides the skeleton.
    const poll=async()=>{try{const j=await api.job(selected);if(!active)return;setJob(j);
      if(!poseLoaded){try{const p=await api.pose(selected);if(active){setPose(p);poseLoaded=true;}}catch{/* not extracted yet */}}
      if(j.status==='ready'||j.status==='failed'){void list().catch(()=>{});}
      else timer=window.setTimeout(poll,650);
    }catch(e){if(active)err(e instanceof Error?e.message:'读取失败');}};
    void poll();return()=>{active=false;window.clearTimeout(timer)};
  },[selected]);
  async function upload(f?:File){if(!f)return;if(f.size>150*1024*1024){err('文件不能超过 150 MB');return;}imp(true);err('');try{const {id}=await api.start(f);pick(id);void list().catch(()=>{});}catch(e){err(e instanceof Error?e.message:'导入失败')}finally{imp(false);if(file.current)file.current.value='';}}
  return <>
    <header><strong><i>BM</i> BreakMetrics <span>霹雳量化</span></strong><span className="local">本地工作台 · 0.1</span></header>
    <main><div className="hero"><div><div className="eyebrow">BREAKING · MOTION WORKBENCH</div><h1>托马斯动作复盘</h1><p>导入真实练习视频，从原片上逐帧检查起步和接圈。</p>
      <div className="move-bar" role="group" aria-label="选择动作">
        <button className="move sel" aria-pressed="true">托马斯<small>Thomas Flare</small></button>
        <button className="move" disabled>风车<small>Windmill · 即将开放</small></button>
        <button className="move" disabled>大回环<small>Swipe · 即将开放</small></button>
      </div>
      <p className="capture-spec">拍摄规范：正面中低机位 · 全身入镜留余量 · 连续 2 圈以上 · 背景干净、衣服与背景拉开对比</p></div>
      <div className="row"><input ref={file} type="file" accept="video/*,.mp4,.mov,.webm,.mkv" hidden onChange={e=>void upload(e.currentTarget.files?.[0])}/><button className="primary" onClick={()=>file.current?.click()} disabled={importing}>{importing?'正在导入…':'导入视频'}</button>{jobs.length>0&&<select aria-label="最近片段" value={selected??''} onChange={e=>pick(e.currentTarget.value)}>{jobs.map(j=><option key={j.id} value={j.id}>{j.name}</option>)}</select>}</div>
    </div>
    {error&&<p role="alert" className="warning">{error}</p>}
    {job?.status==='failed'&&<div className="placeholder" role="alert"><h2>处理失败</h2><p>{job.error}</p></div>}
    {selected&&!pose&&job?.status!=='failed'&&<div className="placeholder" role="status"><h2>{job?.pipeline?'流水线：'+(PIPELINE_LABEL[job.pipeline.stage]??job.pipeline.stage):'正在准备片段'}</h2><p>{job?.processed?'已处理 '+job.processed+' 帧'+(job.total?' / '+job.total:''):'首版在 CPU 上运行，处理时请保持页面开启。骨架生成后即可预览，后续切分/评价在后台继续。'}</p></div>}
    {!selected&&<div className="placeholder"><h2>导入一段练习视频</h2><p>建议固定正面机位、全身入镜。视频、骨架和标记仅保存在运行工作台的电脑。</p></div>}
    {pose&&job&&job.status!=='failed'&&<Workbench key={job.id} pose={pose} job={job} onNew={pick}/>}
    <footer>2D 投影不等于真实三维角度。视频不离开本机；仅当你配置 AI 接口并点击生成时，结构化参数才会发送给你选择的服务商。</footer>
    </main>
  </>;
}
createRoot(document.getElementById('root')!).render(<App/>);
