"""Four-stage metric-wise keyframe window pilot; no calibrated scoring thresholds."""
from __future__ import annotations
from pathlib import Path
from collections import defaultdict
from statistics import median
import argparse,json,math
from .phase_dtw import CORE,SWAP,estimate_scale,NEXT,mid
from .pose_audit import point,joint,angle,vector

SETTINGS={"visibility":.5,"max_window_frames":5,"max_window_seconds":.10,
          "max_window_phase_fraction":.35,"max_gap_frames":2,"max_gap_seconds":.12,
          "metric_agreement_angle_deg":10.,"metric_agreement_body_scale":.10,
          "minimum_dancers_for_observed_range":2}
CIRCULAR={"trunk_tilt","shoulder_axis_angle","hip_axis_angle","shoulder_hip_angle"}
UNAVAILABLE={"left_ankle_near_floor","left_wrist_near_floor","right_ankle_near_floor",
             "right_wrist_near_floor","left_wrist_speed","right_wrist_speed"}
PHASES=("E_BACK","E_LEFT","P_FRONT","P_RIGHT","P_BACK","P_LEFT")

def wrap(a):return (a+180)%360-180
def delta(a,b,key):return abs(wrap(a-b)) if key in CIRCULAR else abs(a-b)
def central(values,key):
    if not values:return None
    if key not in CIRCULAR:return median(values)
    # Median in a local unwrapped neighborhood around a circular medoid.
    center=min(values,key=lambda a:sum(abs(wrap(v-a)) for v in values))
    deviations=[wrap(v-center) for v in values]
    return wrap(center+median(deviations))
def quantile(values,q):
    a=sorted(values);k=(len(a)-1)*q;i=int(k);f=k-i
    return a[i]*(1-f)+a[min(i+1,len(a)-1)]*f
def range_summary(by_dancer,key):
    # One dancer contributes one value regardless of their number of circles.
    values=[central(v,key) for v in by_dancer.values() if v]
    target=central(values,key);count=len(values)
    out={"target":target,"observed_lower":None,"observed_upper":None,"lower_offset":None,"upper_offset":None,
         "p10":None,"p90":None,"dancer_count":count,"window_count":sum(map(len,by_dancer.values())),
         "status":"insufficient_independent_samples"}
    if count>=SETTINGS["minimum_dancers_for_observed_range"]:
        if key in CIRCULAR:
            residuals=[wrap(x-target) for x in values]
            if max(residuals)-min(residuals)<180:
                out.update(lower_offset=min(residuals),upper_offset=max(residuals),p10=quantile(residuals,.1),p90=quantile(residuals,.9),status="pilot_circular_offsets_not_threshold")
            else:out["status"]="circular_distribution_ambiguous"
        else:
            out.update(observed_lower=min(values),observed_upper=max(values),p10=quantile(values,.1),p90=quantile(values,.9),status="pilot_observed_range_not_threshold")
    return out

def raw_features(data,i,mirror,scale,mask=()):
    p=data["frames"][i][1];w,h=data["width"],data["height"]
    def locate(k):
        raw=SWAP[k] if mirror else k
        z=point(p,raw,w,h,SETTINGS["visibility"]) if raw not in mask else None
        return ((w-z[0]) if mirror else z[0],-z[1]) if z else None
    P={k:locate(k) for k in CORE};H=mid(P[23],P[24]);C=mid(P[11],P[12])
    out={}
    def d(a,b,axis):return (a[axis]-b[axis])/scale if a and b and scale else None
    for side,s,e,wrist,hp,k,a in [("left",11,13,15,23,25,27),("right",12,14,16,24,26,28)]:
        out[side+"_knee_angle"]=joint(P[hp],P[k],P[a])
        out[side+"_hip_angle"]=joint(P[s],P[hp],P[k])
        out[side+"_elbow_angle"]=joint(P[s],P[e],P[wrist])
        out[side+"_ankle_height"]=d(P[a],H,1)
        out[side+"_wrist_x"]=d(P[wrist],H,0);out[side+"_wrist_y"]=d(P[wrist],H,1)
        out[side+"_shoulder_relative_wrist_height"]=d(P[s],P[wrist],1)
    out["leg_open_angle"]=angle(vector(P[23],P[27]),vector(P[24],P[28])) if all(P[k] for k in (23,27,24,28)) else None
    out["foot_span"]=abs(P[27][0]-P[28][0])/scale if scale and P[27] and P[28] else None
    out["hip_height_shoulder"]=d(H,C,1);out["hip_x_shoulder"]=d(H,C,0)
    out["ankle_height_difference"]=d(P[28],P[27],1)
    def axis(a,b):
        if not a or not b:return None
        dx,dy=vector(a,b)
        return wrap(math.degrees(math.atan2(dy,dx))) if math.hypot(dx,dy)>1e-6 else None
    tr=axis(H,C);out["trunk_tilt"]=wrap(tr-90) if tr is not None else None
    out["shoulder_axis_angle"]=axis(P[11],P[12]);out["hip_axis_angle"]=axis(P[23],P[24])
    a,b=out["shoulder_axis_angle"],out["hip_axis_angle"]
    out["shoulder_hip_angle"]=wrap(a-b) if a is not None and b is not None else None
    for k in CORE:
        out[f"landmark.{k}.x"]=d(P[k],H,0);out[f"landmark.{k}.y"]=d(P[k],H,1)
    return out

def key_window(ticks,start,end,clock,end_tick=None):
    """Anchor and subsequent few frames inside the phase; never average whole phase.

    ``end`` is exclusive and may equal len(ticks) for the final segment;
    its duration then comes from ``end_tick`` (the clip end tick), never
    truncated to the last frame's start.
    """
    if not 0<=start<end<=len(ticks):raise ValueError("Invalid phase segment")
    if end==len(ticks) and end_tick is None:
        end_tick=ticks[-1]+(ticks[-1]-ticks[-2] if len(ticks)>1 else clock//30)
    dur=((ticks[end] if end<len(ticks) else end_tick)-ticks[start])/clock
    span=min(SETTINGS["max_window_seconds"],dur*SETTINGS["max_window_phase_fraction"])
    return [i for i in range(start,min(end,start+SETTINGS["max_window_frames"])) if (ticks[i]-ticks[start])/clock<=span+1e-9]

def tolerance(key,profile):
    if key in profile["metric_catalog"] and profile["metric_catalog"][key]["unit"]=="deg":return SETTINGS["metric_agreement_angle_deg"]
    return SETTINGS["metric_agreement_body_scale"]

def interpolate_short_gaps(values,ticks,clock,key,tol):
    # Within a single keyed window; no boundary extrapolation, max two missing frames.
    result={}
    valid=sorted(i for i,v in values.items() if v is not None)
    for i,j in zip(valid,valid[1:]):
        if not 0<j-i-1<=SETTINGS["max_gap_frames"]:continue
        if any(k not in values for k in range(i+1,j)):continue
        if (ticks[j]-ticks[i])/clock>SETTINGS["max_gap_seconds"]:continue
        if delta(values[j],values[i],key)>tol:continue
        diff=wrap(values[j]-values[i]) if key in CIRCULAR else values[j]-values[i]
        for k in range(i+1,j):
            v=values[i]+diff*(ticks[k]-ticks[i])/(ticks[j]-ticks[i])
            result[k]=wrap(v) if key in CIRCULAR else v
    return result

def observe_window(primary,comparison,indices,ticks,clock,key,profile):
    a={i:primary[i].get(key) for i in indices};b={i:comparison[i].get(key) for i in indices}
    av={i:v for i,v in a.items() if v is not None}
    bv={i:v for i,v in b.items() if v is not None}
    tol=tolerance(key,profile)
    paired={i:av[i] for i in av.keys()&bv.keys() if delta(av[i],bv[i],key)<=tol}
    conflict=sorted(i for i in av.keys()&bv.keys() if i not in paired)
    # Genuine observed samples determine medians. Interpolated values only supplement
    # short trajectories, never count as independent evidence or create a score alone.
    interp=interpolate_short_gaps(a,ticks,clock,key,tol)
    return {"video_value":central(list(av.values()),key),"video_observed_frames":sorted(av),
            "image_value":central(list(bv.values()),key),"image_observed_frames":sorted(bv),
            "crosschecked_video_value":central(list(paired.values()),key),"crosschecked_frames":sorted(paired),
            "conflicting_frames":conflict,"interpolated_video_frames":interp,
            "evidence_status":"multiple_crosschecked_frames" if len(paired)>=2 else "single_crosschecked_frame" if paired else "candidate_only" if av or bv else "unavailable"}

def phase_keys(profile,phase):
    base=profile["phases"][phase]["metric_reference"]
    metrics=[k for k in base if profile["metric_catalog"][k]["statistic"]=="anchor"]
    metrics.extend(f"landmark.{j}.{axis}" for j in CORE for axis in ("x","y"))
    return metrics

def run(manifest,video_dir,image_dir,profile):
    result={p:{"windows":[],"metrics":{}} for p in PHASES}
    scales=[]
    for c in manifest["clips"]:
        if not c.get("include"):continue
        id=c["clip_id"];x=json.loads((video_dir/(id+".json")).read_text());y=json.loads((image_dir/(id+".json")).read_text())
        if any(d.get("pose_model",{}).get("sha256")!=profile["pose_model"]["weights_sha256"] for d in (x,y)):raise ValueError("Model mismatch")
        if x["pose_model"].get("running_mode")!="VIDEO" or y["pose_model"].get("running_mode")!="IMAGE":raise ValueError("Mode mismatch")
        if (x["width"],x["height"],x["timebase"])!=(y["width"],y["height"],y["timebase"]):raise ValueError("Geometry/timebase mismatch")
        ticks=[t for t,_ in x["frames"]];assert ticks==[t for t,_ in y["frames"]]
        S=estimate_scale(x,c.get("scale_frames",[]));scales.append({"clip":id,"fixed_scale_px":S})
        masks={int(i):tuple(v) for i,v in c.get("masked_points",{}).items()}
        anchors=c["anchors"]
        for a,b in zip(anchors,anchors[1:]):
            if NEXT[a["phase"]]!=b["phase"]:raise ValueError("Unexpected stage sequence")
            start,end=a["frame"],b["frame"];phase=a["phase"]
            idx=key_window(ticks,start,end,x["timebase"])
            px={i:raw_features(x,i,c["mirror"],S,masks.get(i,())) for i in idx}
            py={i:raw_features(y,i,c["mirror"],S) for i in idx}
            observations={k:observe_window(px,py,idx,ticks,x["timebase"],k,profile) for k in phase_keys(profile,phase)}
            for k in set(observations)&UNAVAILABLE:observations[k]["unavailable_reason"]="no_validated_floor_reference_or_source_speed"
            result[phase]["windows"].append({"clip":id,"dancer_id":c["dancer_id"],"anchor_frame":start,"next_anchor_frame":end,"frames":idx,
                                            "anchor_tick":ticks[start],"scale_px":S,"metrics":observations})
    for phase,r in result.items():
        for k in phase_keys(profile,phase):
            per={}
            for mode in ("video_value","image_value","crosschecked_video_value"):
                groups=defaultdict(list)
                for w in r["windows"]:
                    v=w["metrics"][k][mode]
                    if v is not None:groups[w["dancer_id"]].append(v)
                per[mode]=range_summary(groups,k)
            per["multi_frame_crosschecked_windows"]=sum(len(w["metrics"][k]["crosschecked_frames"])>=2 for w in r["windows"])
            per["single_frame_crosschecked_windows"]=sum(len(w["metrics"][k]["crosschecked_frames"])==1 for w in r["windows"])
            per["conflict_window_count"]=sum(bool(w["metrics"][k]["conflicting_frames"]) for w in r["windows"])
            if k in UNAVAILABLE:per["unavailable_reason"]="no_validated_floor_reference_or_source_speed"
            r["metrics"][k]=per
    return {"status":"pilot_not_scoring_thresholds","settings":SETTINGS,"fixed_scales":scales,
            "model_sha256":profile["pose_model"]["weights_sha256"],"modes":{"primary":"VIDEO","comparison":"IMAGE fixed ROI"},
            "phase_results":result,"note":"Observed ranges are empirical dancer-balanced summaries; crosscheck is not ground truth. Circular p10/p90 are offsets from target. Dynamic metrics not recalibrated."}

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("manifest",type=Path);p.add_argument("video_dir",type=Path);p.add_argument("image_dir",type=Path);p.add_argument("--profile",type=Path,default=Path("standards/flare/action-profile.json"));p.add_argument("--out",type=Path,required=True);args=p.parse_args()
    out=run(json.loads(args.manifest.read_text()),args.video_dir,args.image_dir,json.loads(args.profile.read_text()))
    args.out.write_text(json.dumps(out,ensure_ascii=False,indent=2,allow_nan=False))
    print(json.dumps({p:{"windows":len(r["windows"]),"metrics_with_crosschecked_range":sum(m["crosschecked_video_value"]["dancer_count"]>=2 for m in r["metrics"].values())}for p,r in out["phase_results"].items()},ensure_ascii=False))
if __name__=="__main__":main()
