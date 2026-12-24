"""v0.2.1: preserve v0.1 phase-path inference, add evidence-based episode/cycle state.
No quality-score or biomechanics ground-truth inference. Pose time is original PTS.
"""
from __future__ import annotations
import hashlib,json,math,sys,warnings
from pathlib import Path
import numpy as np
from . import v01_rebuilt as v01
warnings.filterwarnings('ignore',category=RuntimeWarning)
LABELS=v01.labels

def digest(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def read(p):return json.loads(Path(p).read_text())
def times(data):return np.array([i[0] for i in data['frames']],float)/90000
def frame_delta(t):return float(np.median(np.diff(t))) if len(t)>1 else 1/30

def fast_decode(cost,t):
    """Vectorized implementation of v0.1 recurrence (same costs, transitions, tie order)."""
    n=len(cost);dt=frame_delta(t);fps=1/max(dt,1e-3)
    cumulative=np.vstack([np.zeros(7), np.cumsum(cost*4,axis=0)])
    dp=np.full((n+1,7),np.inf);back={}
    preds={0:[1,2,3,4,5,6],1:[0],2:[1],3:[2,6],4:[3],5:[4],6:[5]}
    for r in range(1,n+1):
        for s in range(7):
            earliest=0 if s==0 else max(0,r-int(2.2*fps)-1)
            l=np.arange(earliest,r);dur=t[r-1]-t[l]+dt
            if s==0:
                penalty=np.where((dur>=.18)|(l==0)|(r==n),0,np.inf)
            else:
                penalty=np.where((dur>=.055)&(dur<=2.2),.10*np.log(np.maximum(dur,.055)/.25)**2,np.inf)
            ps=np.array(preds[s]);pv=dp[l[:,None],ps[None,:]]
            k=np.argmin(pv,axis=1);pr=ps[k];val=pv[np.arange(len(l)),k]
            init=l==0
            if np.any(init):
                val[init]=0 if s in [0,1] else np.inf
                pr[init]=-1
            val=val+cumulative[r,s]-cumulative[l,s]+penalty+np.where((s==0)&(l>0),.18,0.)
            ix=int(np.argmin(val))
            if np.isfinite(val[ix]):dp[r,s]=val[ix];back[r,s]=(int(l[ix]),int(pr[ix]))
    s=int(np.argmin(dp[n]));total=float(dp[n,s]);r=n;y=np.zeros(n,int)
    while r:
        l,pr=back[r,s];y[l:r]=s;r=l;s=pr
    return total,y

def phase_path(data,donors,centers=()):
    t=times(data);cand=[]
    for m in (False,True):
        e=v01.emissions(v01.features(data,m),donors)
        cost,y=fast_decode(e,t);cand.append((cost,y,m))
    cost,y,mirror=min(cand,key=lambda x:x[0])
    segments=[(i,LABELS[y[i]]) for i in range(len(y)) if i==0 or y[i]!=y[i-1]]
    return {'frames':len(y),'detected':sum(ps is not None for _,ps in data['frames']),
            'mirror':mirror,'segments':segments,'closures':[i for i,s in segments if s=='P_BACK'],
            'centers_hit':int(sum(y[t]==s for t,s in zip(centers,v01.states(len(centers))))),'centers_total':len(centers)}

def pose_evidence(data,vis=.35):
    w,h=data['width'],data['height'];p=np.full((len(data['frames']),33,2),np.nan)
    for i,(_,ps) in enumerate(data['frames']):
        if not ps:continue
        for j,q in enumerate(ps):
            if q and q[2]>=vis and all(map(math.isfinite,q)):p[i,j]=[q[0]*w,q[1]*h]
    good=np.isfinite(p).all(2)
    sh=np.nanmean(p[:,11:13],axis=1);hip=np.nanmean(p[:,23:25],axis=1)
    scale=np.nanpercentile(np.linalg.norm(sh-hip,axis=1),75)
    if not np.isfinite(scale) or scale<=0:scale=np.nan
    wr=np.nanmax(p[:,15:17,1],axis=1)
    both=(wr-np.max(p[:,27:29,1],axis=1))/scale
    hips=(wr-hip[:,1])/scale
    # critical torso, at least one wrist and at least one ankle for phase evidence.
    visible=(good[:,11:13].any(1)&good[:,23:25].any(1)&good[:,15:17].any(1)&good[:,27:29].any(1))
    # No physical contact inferred from a 2D proxy.
    return visible,both,hips

def peak(x):
    return float(np.nanmax(x)) if np.isfinite(x).any() else None

def close_cycles(data,path,cfg):
    t=times(data);dt=frame_delta(t);n=len(t);segments=path['segments'];vis,both,hip=pose_evidence(data,cfg['visibility'])
    extended=[(int(a),s) for a,s in segments]+[(n,'END')]
    cycles=[];episodes=[];episode=None;cycle_start=None;phase_spans=[];accepted_periods=[]
    for k,(a,s) in enumerate(extended[:-1]):
        b=extended[k+1][0]
        if s=='IDLE':
            if episode is not None:
                episode['end_frame']=a
                episode['terminal_state']='STOP' if episode['supported_cycles'] else ('REJECTED_RESTART' if episode['rejected_cycles'] and not episode['uncertain_cycles'] else 'INCOMPLETE_OR_UNCERTAIN')
                episodes.append(episode);episode=None
            cycle_start=None;phase_spans=[];accepted_periods=[]
            continue
        if s=='E_BACK':
            if episode is None:
                episode={'start_frame':a,'end_frame':None,'supported_cycles':0,'rejected_cycles':0,'uncertain_cycles':0,'terminal_state':None}
            cycle_start=a;phase_spans=[];accepted_periods=[]
        if s=='P_BACK':
            if episode is not None and cycle_start is not None:
                length=float(t[a]-t[cycle_start])
                expected=['E_BACK','E_LEFT','P_FRONT','P_RIGHT'] if phase_spans and phase_spans[0][0]=='E_BACK' else ['P_BACK','P_LEFT','P_FRONT','P_RIGHT']
                actual=[x[0] for x in phase_spans]
                durations=[float((t[min(hi,n-1)] if hi<n else t[-1]+dt)-t[lo]) for _,lo,hi in phase_spans]
                shares=[x/max(length,1e-9) for x in durations]
                reasons=[];uncertain=[]
                if actual!=expected:reasons.append('non_contiguous_phase_order')
                adaptive=max(cfg['minimum_cycle_seconds'],cfg['relative_period_floor']*float(np.median(accepted_periods[-3:])) if accepted_periods else 0.)
                if length<adaptive:reasons.append('cycle_too_short')
                if shares and max(shares)>cfg['maximum_phase_share']:reasons.append('phase_duration_imbalance')
                if shares and min(shares)<cfg['minimum_phase_share']:reasons.append('phase_duration_too_short')
                # Inspect actual un-interpolated pose evidence, not just a Viterbi label.
                bounds=[(lo,hi)for ss,lo,hi in phase_spans if ss=='P_FRONT']
                vfront=0;ankle_peak=None;hip_peak=None
                if bounds:
                    lo,hi=bounds[0];vfront=int(vis[lo:hi].sum());ankle_peak=peak(both[lo:hi]);hip_peak=peak(hip[lo:hi])
                    if vfront<cfg['minimum_phase_observations']:uncertain.append('front_pose_insufficient')
                    if ankle_peak is not None and hip_peak is not None and ankle_peak<cfg['front_low_ankle_proxy'] and hip_peak<cfg['front_low_hip_proxy']:uncertain.append('front_support_proxy_low')
                else:uncertain.append('front_missing')
                ret_end=min(b,int(np.searchsorted(t,t[a]+cfg['return_window_seconds'],side='right')))
                ret=int(vis[a:ret_end].sum())
                if ret<cfg['minimum_return_observations']:uncertain.append('rear_return_unobservable')
                status='rejected' if reasons else ('uncertain' if uncertain else 'supported')
                cycles.append({'start_frame':cycle_start,'closure_frame':a,'duration_s':round(length,4),'phase_share':[round(x,3) for x in shares],'adaptive_min_s':round(adaptive,4),'front_observations':vfront,'return_observations':ret,'front_ankle_proxy':ankle_peak,'front_hip_proxy':hip_peak,'status':status,'reasons':reasons+uncertain})
                episode[status+'_cycles']+=1
                if status=='supported' and actual[0]=='P_BACK':accepted_periods.append(length)
            cycle_start=a;phase_spans=[]
        if cycle_start is not None:phase_spans.append((s,a,b))
    if episode is not None:
        episode['end_frame']=n;episode['terminal_state']='CLIPPED_OR_UNOBSERVABLE';episodes.append(episode)
    # Unsupported episode is not counted as a new recognized entry; retain evidence for review.
    return {'supported_closures':[x['closure_frame'] for x in cycles if x['status']=='supported'],
            'uncertain_closures':[x['closure_frame'] for x in cycles if x['status']=='uncertain'],
            'rejected_closures':[x['closure_frame'] for x in cycles if x['status']=='rejected'],
            'cycles':cycles,'episodes':episodes}
