// Provenance gates for the AI coach panel (Dot P2-A/P2-B, 2026-12-29).
// A prompt package is only shown when it belongs to the evaluation
// currently on screen: evaluation present, not blocked, and the
// revision returned by the backend equals the current revision.
// A late response for a superseded evaluation must never render.
export type PromptGate={
  hasEvaluation:boolean;
  blockedReason:string|null;
  evaluationRevision:string|null;
};

export function promptMatches(
  prompt:{evaluationRevision:string|null}|null|undefined,
  gate:PromptGate,
):boolean{
  return !!prompt&&gate.hasEvaluation&&!gate.blockedReason
    &&prompt.evaluationRevision===gate.evaluationRevision;
}

// The model that actually produced the advice, kept separate from the
// currently configured model (config may change while generating).
export function adviceModelNote(
  model:string|null|undefined,
  currentModel:string|null|undefined,
):string{
  const base='本条建议由模型 '+(model||'未记录')+' 生成';
  return currentModel&&model&&currentModel!==model
    ?base+'（当前配置为 '+currentModel+'）':base;
}
