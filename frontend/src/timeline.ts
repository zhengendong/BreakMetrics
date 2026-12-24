import type {Pose} from './api';
export function frameAt(p:Pose,seconds:number):number{
  const tick=Math.round(seconds*p.timebase);let lo=0,hi=p.frames.length;
  while(lo<hi){const mid=(lo+hi)>>>1;if(p.frames[mid][0]<=tick)lo=mid+1;else hi=mid;}
  return Math.max(0,lo-1);
}
export function seekTime(p:Pose,i:number):number{
  const start=p.frames[i][0],end=p.frames[i+1]?.[0]??p.endTick;
  return (start+(end-start)/2)/p.timebase;
}
export function visible(p:import('./api').Point){
  return p!==null&&p[2]>=.5&&p[0]>=0&&p[0]<=1&&p[1]>=0&&p[1]<=1;
}
/** PTS tick for a frame index; end-exclusive indices at/past the last
 *  frame map to endTick so the final segment keeps its full duration. */
export function tickAtFrame(p:Pose,frame:number):number{
  if(frame>=p.frames.length)return p.endTick;
  return p.frames[Math.max(0,frame)][0];
}
/** Click position (0..1 across the bar) -> frame, by real PTS.
 *  The bar width is proportional to ticks, so picking must invert the
 *  same mapping via frameAt -- uniform frame indexing mis-seeks on VFR. */
export function frameAtRatio(p:Pose,ratio:number):number{
  const clamped=Math.max(0,Math.min(1,ratio));
  return frameAt(p,clamped*p.endTick/p.timebase);
}
export function ratioAtFrame(p:Pose,frame:number):number{
  return p.endTick?tickAtFrame(p,frame)/p.endTick:0;
}
