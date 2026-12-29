import React,{useEffect,useRef,useState} from 'react';
import {api,type CoachConfig,type CoachPrompt} from './api';
import {adviceModelNote,promptMatches} from './coachState';

// AI coach window: the model only interprets measured structured
// parameters packed by the backend; it never measures or scores.
// The API key is stored on this machine only and shown masked.
const PRESETS=[
  {id:'openai',label:'OpenAI',baseUrl:'https://api.openai.com/v1',model:'gpt-4o-mini'},
  {id:'deepseek',label:'DeepSeek',baseUrl:'https://api.deepseek.com/v1',model:'deepseek-chat'},
  {id:'custom',label:'自定义（OpenAI 兼容）',baseUrl:'',model:''},
];

function Advice({text}:{text:string}){
  // Minimal safe rendering: lines, **bold**, # headings. No raw HTML.
  const inline=(s:string)=>s.split(/(\*\*[^*]+\*\*)/g).map((part,i)=>
    part.startsWith('**')&&part.endsWith('**')
      ?<b key={i}>{part.slice(2,-2)}</b>:<React.Fragment key={i}>{part}</React.Fragment>);
  return <div className="coach-advice">{text.split('\n').map((line,i)=>{
    const t=line.trim();
    if(!t)return null;
    if(t.startsWith('#'))return <h4 key={i}>{inline(t.replace(/^#+\s*/,''))}</h4>;
    return <p key={i}>{inline(t)}</p>;
  })}</div>;
}

export function CoachPanel({clipId,hasEvaluation,evaluationRevision,blockedReason}:{clipId:string;hasEvaluation:boolean;evaluationRevision:string|null;blockedReason:string|null}){
  const [cfg,setCfg]=useState<CoachConfig|null>(null);
  const [provider,setProvider]=useState('deepseek');
  const [baseUrl,setBaseUrl]=useState(PRESETS[1].baseUrl);
  const [model,setModel]=useState(PRESETS[1].model);
  const [apiKey,setApiKey]=useState('');
  const [showConfig,setShowConfig]=useState(false);
  const [prompt,setPrompt]=useState<{clipId:string;data:CoachPrompt}|null>(null);
  const [advice,setAdvice]=useState('');
  const [adviceRevision,setAdviceRevision]=useState<string|null>(null);
  const [adviceModel,setAdviceModel]=useState<string|null>(null);
  // Latest gate for async callbacks: a prompt response that arrives
  // after the evaluation changed must be dropped, not displayed.
  const gateRef=useRef({clipId,hasEvaluation,blockedReason,evaluationRevision});
  gateRef.current={clipId,hasEvaluation,blockedReason,evaluationRevision};
  const visiblePrompt=prompt&&prompt.clipId===clipId
    &&promptMatches(prompt.data,{hasEvaluation,blockedReason,evaluationRevision})
    ?prompt.data:null;
  const [busy,setBusy]=useState<ReadonlySet<string>>(new Set());
  const mark=(k:string,on:boolean)=>setBusy(prev=>{const n=new Set(prev);on?n.add(k):n.delete(k);return n;});
  const [err,setErr]=useState('');
  useEffect(()=>{let live=true;
    api.coachConfig().then(c=>{if(!live)return;setCfg(c);
      if(c.baseUrl)setBaseUrl(c.baseUrl);
      if(c.model)setModel(c.model);
      if(c.baseUrl&&c.provider)setProvider(c.provider);
      setShowConfig(!c.configured);
    }).catch(()=>{});
    if(new URLSearchParams(location.search).get('coach')==='prompt')
      api.coachPrompt(clipId).then(p=>{
        if(live&&gateRef.current.clipId===clipId&&promptMatches(p,gateRef.current))
          setPrompt({clipId,data:p});
      }).catch(()=>{});
    return()=>{live=false};
  },[clipId]);
  // Prompt/advice belong to one clip; never carry them across clips.
  useEffect(()=>{setPrompt(null);setAdvice('');setAdviceRevision(null);setAdviceModel(null);},[clipId]);
  const adviceStale=!!advice&&adviceRevision!==evaluationRevision;
  useEffect(()=>{setPrompt(null);},[evaluationRevision]);
  const fail=(e:unknown)=>setErr(e instanceof Error?e.message:'操作失败');
  function pickPreset(id:string){
    setProvider(id);
    const p=PRESETS.find(x=>x.id===id);
    if(p&&id!=='custom'){setBaseUrl(p.baseUrl);setModel(p.model);}
  }
  async function save(clearKey=false){
    mark('save',true);setErr('');
    try{
      const c=await api.saveCoachConfig({provider,baseUrl,model,apiKey,clearKey});
      setCfg(c);setApiKey('');setShowConfig(!c.configured);
      if(!c.configured&&!clearKey)
        setErr('API 地址已更换，旧服务商的 Key 不会复用，请填入新地址对应的 Key 后保存。');
    }catch(e){fail(e);}finally{mark('save',false);}
  }
  async function togglePrompt(){
    if(visiblePrompt){setPrompt(null);return;}
    mark('prompt',true);setErr('');
    try{
      const p=await api.coachPrompt(clipId);
      // Drop late responses for a superseded evaluation/clip (P2-A).
      if(gateRef.current.clipId===clipId&&promptMatches(p,gateRef.current))
        setPrompt({clipId,data:p});
    }catch(e){fail(e);}finally{mark('prompt',false);}
  }
  async function generate(){
    if(!cfg?.configured){setShowConfig(true);
      setErr('尚未配置 AI 接口：先填写 API 地址、模型名和你自己的 API Key 并保存。');return;}
    mark('generate',true);setErr('');
    try{const r=await api.coachGenerate(clipId);setAdvice(r.advice);
      setAdviceRevision(r.evaluationRevision);setAdviceModel(r.model);}
    catch(e){fail(e);}finally{mark('generate',false);}
  }
  return <section className="box coach">
    <div className="coach-head"><h2>AI 教练建议</h2>
      <span className="analysis-state">{cfg?.configured
        ?'已配置 · '+cfg.model+' · Key '+cfg.keyMasked
        :'未配置'}</span></div>
    <p className="phase-hint">AI 只解读上方已测参数（阶段偏差与参考区间），不参与测量与判定，
      不给总分。发送内容只有结构化参数，不含视频；API Key 只保存在本机。</p>
    {!hasEvaluation&&<p className="empty">当前片段尚无阶段评价参数，评价完成后这里可生成建议。</p>}
    {hasEvaluation&&blockedReason&&<p className="frame-missing" role="status">{blockedReason}，暂不生成建议。</p>}
    <div className="row">
      <button className="primary" disabled={!hasEvaluation||!!blockedReason||busy.has('generate')}
        onClick={()=>void generate()}>
        {busy.has('generate')?'生成中…':advice?'重新生成建议':'生成建议'}</button>
      <button disabled={!hasEvaluation||!!blockedReason||busy.has('prompt')} onClick={()=>void togglePrompt()}>
        {visiblePrompt?'收起提示词':'查看将发送的提示词'}</button>
      <button onClick={()=>setShowConfig(!showConfig)}>
        {showConfig?'收起配置':'接口配置'}</button>
    </div>
    {busy.has('generate')&&<p className="phase-hint" role="status">正在等待 AI 响应，思考模型可能需要一两分钟；期间可查看提示词或改配置，重复点击生成已禁用。</p>}
    {showConfig&&<div className="coach-config">
      <label>服务商
        <select value={provider} onChange={e=>pickPreset(e.target.value)}>
          {PRESETS.map(p=><option key={p.id} value={p.id}>{p.label}</option>)}
        </select></label>
      <label>API 地址（OpenAI 兼容）
        <input value={baseUrl} placeholder="https://api.deepseek.com/v1"
          onChange={e=>setBaseUrl(e.target.value)}/></label>
      <label>模型名
        <input value={model} placeholder="deepseek-chat"
          onChange={e=>setModel(e.target.value)}/></label>
      <label>API Key（你自己的，只存本机）
        <input type="password" value={apiKey} autoComplete="off"
          placeholder={cfg?.keyMasked?'已保存 '+cfg.keyMasked+'，留空不修改':'sk-…'}
          onChange={e=>setApiKey(e.target.value)}/></label>
      <div className="row">
        <button className="primary" disabled={busy.has('save')}
          onClick={()=>void save()}>{busy.has('save')?'保存中…':'保存配置'}</button>
        {cfg?.keyMasked&&<button disabled={busy.has('save')}
          onClick={()=>void save(true)}>清除已保存的 Key</button>}
      </div>
      {cfg?.source==='env'&&<p className="phase-hint">当前配置来自环境变量，界面保存的配置会被环境变量覆盖。</p>}
    </div>}
    {err&&<p role="alert" className="warning">{err}</p>}
    {advice&&<div className={adviceStale?'advice-stale':''}>
      {adviceStale&&<p className="frame-missing" role="status">以下建议基于上一版评价数据，
        锚点修正/重新分析后已过期，请重新生成。</p>}
      <p className="phase-hint">{adviceModelNote(adviceModel,cfg?.configured?cfg.model:null)}</p>
      <Advice text={advice}/></div>}
    {visiblePrompt&&<div className="coach-prompt">
      <p className="phase-hint">{visiblePrompt.note}</p>
      {visiblePrompt.messages.map((m,i)=><div key={i}>
        <b>{m.role==='system'?'系统提示':'参数打包'}</b><pre>{m.content}</pre></div>)}
    </div>}
  </section>;
}
