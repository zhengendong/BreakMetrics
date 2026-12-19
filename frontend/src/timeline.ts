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
