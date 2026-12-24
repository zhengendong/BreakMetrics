import type {SegmentView} from './api';

/** Pure segment logic, unit-tested under node (tests/timeline.test.mjs).
 *  The backend remains the only computation source for cycles/metrics;
 *  this module only decides what the playhead is currently inside. */

export type SegRange={startFrame:number;endFrameExclusive:number};

/** Index of the segment containing frame f, or -1 when the playhead is
 *  before the first segment, in a gap, or at/after the end. Blank time
 *  must read as 未判定 -- never fall back to a neighbouring segment. */
export function segAtFrame(segments:SegRange[],f:number):number{
  for(let i=0;i<segments.length;i++){
    if(f>=segments[i].startFrame&&f<segments[i].endFrameExclusive)return i;
  }
  return -1;
}

const UNJUDGED_CYCLE=new Set(['uncertain','rejected','incomplete']);
const UNJUDGED_EVIDENCE=new Set(['unavailable','insufficient','low_confidence']);

/** Whether a segment's metrics may be shown as judged at the playhead.
 *  IDLE/UNKNOWN, unclosed or low-confidence segments are 未判定： their
 *  status/reasons are shown, but no metric rows or red/white joint dots
 *  are carried over from them. */
export function segmentJudged(seg:SegmentView|undefined):boolean{
  if(!seg)return false;
  if(seg.phase==='IDLE'||seg.phase==='UNKNOWN')return false;
  if(seg.cycleStatus&&UNJUDGED_CYCLE.has(seg.cycleStatus))return false;
  if(seg.evidenceStatus&&UNJUDGED_EVIDENCE.has(seg.evidenceStatus))return false;
  return true;
}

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
/** Left/right landmark swap used by mirror normalisation in
 *  research.keyframe_window.raw_features (SWAP in phase_dtw). */
export const MIRROR_SWAP:Record<number,number>={
  11:12,12:11,13:14,14:13,15:16,16:15,
  23:24,24:23,25:26,26:25,27:28,28:27,29:30,30:29,31:32,32:31};
export type JointStatus='ok'|'out'|'na';
export function jointStatuses(seg:SegmentView|undefined,mirror=false):Record<number,JointStatus>{
  const out:Record<number,JointStatus>={};
  if(!segmentJudged(seg))return out;
  for(const m of seg!.metrics){
    if(!m.core)continue;
    for(const raw of METRIC_JOINTS[m.key]??[]){
      // mirror=true: metrics were computed on swapped/flipped joints,
      // so colour the original left/right landmark they came from.
      const j=mirror?(MIRROR_SWAP[raw]??raw):raw;
      if(m.deviation==='below'||m.deviation==='above')out[j]='out';
      else if(m.deviation==='inside'&&out[j]!=='out')out[j]='ok';
      else if(!out[j])out[j]='na';
    }
  }
  return out;
}

/** Same phase + same core metric + same direction across distinct
 *  complete cycles. Mirrors backend.coach.repeated_deviations. */
export function repeatedDeviations(segments:SegmentView[]){
  const tally=new Map<string,{label:string;phaseLabel:string;dir:string;
    cycles:Set<string>}>();
  for(const s of segments){
    if(s.cycleStatus&&s.cycleStatus!=='supported')continue;
    if(s.cycle===null)continue;
    for(const m of s.metrics){
      if(!m.core||(m.deviation!=='below'&&m.deviation!=='above'))continue;
      const k=[s.phase,m.key,m.deviation].join('|');
      const t=tally.get(k)??{label:m.label,phaseLabel:s.phaseLabel,
        dir:m.deviation==='below'?'低于':'高于',cycles:new Set<string>()};
      t.cycles.add((s.attempt??1)+':'+s.cycle);
      tally.set(k,t);
    }
  }
  return [...tally.values()].filter(t=>t.cycles.size>=2)
    .map(t=>({label:t.label,phaseLabel:t.phaseLabel,dir:t.dir,n:t.cycles.size}))
    .sort((a,b)=>b.n-a.n).slice(0,4);
}
