"""Dancer-grouped validation of keyframe-window observations; no scoring accuracy claim."""
from __future__ import annotations
from collections import defaultdict
from pathlib import Path
import json,argparse,statistics
from .keyframe_window import range_summary,central,CIRCULAR,wrap
CORE_ANGLES=("left_knee_angle","right_knee_angle","left_hip_angle","right_hip_angle","leg_open_angle")

def weighted_quantile(groups,q):
    """Empirical quantile; each independent demonstrator contributes equal weight."""
    groups={k:vs for k,vs in groups.items() if vs}
    points=[(v,1/(len(groups)*len(vs))) for vs in groups.values() for v in vs]
    if not points:return None
    points.sort();s=0.
    for val,w in points:
        s+=w
        if s+1e-12>=q:return val
    return points[-1][0]

def training_summary(groups,key):
    groups={k:v for k,v in groups.items() if v}
    by_dancer=range_summary(groups,key)
    ans={"dancer_balanced_median_summary":by_dancer,"equal_dancer_window_band":None}
    if len(groups)<2:return ans
    if key in CIRCULAR:
        center=by_dancer["target"];g={d:[wrap(v-center)for v in vs]for d,vs in groups.items()}
        z=[v for vs in g.values() for v in vs]
        if max(z)-min(z)>=180:return ans
        ans["equal_dancer_window_band"]={"center":center,"circular_offsets":True,"p10":weighted_quantile(g,.1),"p50":weighted_quantile(g,.5),"p90":weighted_quantile(g,.9),"min":min(z),"max":max(z),"dancers":len(g),"windows":len(z)}
    else:
        z=[v for vs in groups.values() for v in vs]
        ans["equal_dancer_window_band"]={"center":weighted_quantile(groups,.5),"circular_offsets":False,"p10":weighted_quantile(groups,.1),"p50":weighted_quantile(groups,.5),"p90":weighted_quantile(groups,.9),"min":min(z),"max":max(z),"dancers":len(groups),"windows":len(z)}
    return ans

def by_dancer(windows,key):
    groups=defaultdict(list)
    for w in windows:
        v=w["metrics"].get(key,{}).get("crosschecked_video_value")
        if v is not None:groups[w["dancer_id"]].append(v)
    return groups

def compare(phase,key,train,test,split):
    summaries=training_summary(by_dancer(train,key),key);b=summaries["equal_dancer_window_band"];a=summaries["dancer_balanced_median_summary"]
    if not b:return []
    rows=[]
    for w in test:
        m=w["metrics"].get(key,{});x=m.get("crosschecked_video_value")
        if x is None:continue
        y=wrap(x-b["center"]) if b["circular_offsets"] else x
        r_low=a["lower_offset"] if key in CIRCULAR else a["observed_lower"];r_high=a["upper_offset"] if key in CIRCULAR else a["observed_upper"]
        old_y=wrap(x-a["target"]) if key in CIRCULAR else x
        rows.append({"split":split,"phase":phase,"metric":key,"clip":w["clip"],"dancer_id":w["dancer_id"],"frame":w["anchor_frame"],"actual":x,
                     "valid_frame_count":len(m.get("crosschecked_frames",[])),"training_dancers":b["dancers"],
                     "in_dancer_median_range":None if r_low is None else r_low<=old_y<=r_high,
                     "in_weighted_p10_p90":b["p10"]<=y<=b["p90"],"in_window_minmax":b["min"]<=y<=b["max"],
                     "deviation_from_center":abs(wrap(x-b["center"])) if key in CIRCULAR else abs(x-b["center"])})
    return rows

def aggregate(rows):
    n=len(rows);out={"comparisons":n,"dancers":len({r["dancer_id"]for r in rows})}
    for key in ("in_dancer_median_range","in_weighted_p10_p90","in_window_minmax"):
        g=defaultdict(list)
        for r in rows:
            if r[key] is not None:g[r["dancer_id"]].append(r[key])
        v=[sum(xs)/len(xs)for xs in g.values()]
        out[key+"_macro"]=statistics.mean(v) if v else None
        out[key+"_n"]=sum(sum(vs)for vs in g.values())
        out[key+"_denom"]=sum(len(vs)for vs in g.values())
    return out

def run(pilot,manifest):
    groups={c["clip_id"]:c["group"] for c in manifest["clips"] if c.get("include")}
    rows=[];reference={};counts=defaultdict(lambda:{"windows":0,"usable_windows":0,"dancers":set()})
    for phase,ph in pilot["phase_results"].items():
        win=ph["windows"]
        base=[w for w in win if groups[w["clip"]]=="initial_reference"]
        new=[w for w in win if groups[w["clip"]]=="new_reference"]
        challenge=[w for w in win if groups[w["clip"]]=="challenge"]
        train=base+new; reference[phase]={}
        for w in win:
            a=counts[groups[w["clip"]]];a["windows"]+=1;a["usable_windows"]+=any(m["crosschecked_frames"]for m in w["metrics"].values());a["dancers"].add(w["dancer_id"])
        for key in ph["metrics"]:
            ref=training_summary(by_dancer(train,key),key);reference[phase][key]=ref
            # Fixed four-dancer training vs two never-before-used reference candidates.
            rows.extend(compare(phase,key,base,new,"initial4_to_new2"))
            # Challenges never included in any reference fit.
            rows.extend(compare(phase,key,train,challenge,"expanded6_to_challenge3"))
            for d in {w["dancer_id"]for w in train}:
                rows.extend(compare(phase,key,[w for w in train if w["dancer_id"]!=d],[w for w in train if w["dancer_id"]==d],"leave_one_of6"))
    for g,a in counts.items():a["dancers"]=len(a["dancers"])
    result={}
    for split in ("initial4_to_new2","expanded6_to_challenge3","leave_one_of6"):
        rr=[r for r in rows if r["split"]==split];core=[r for r in rr if r["metric"]in CORE_ANGLES]
        result[split]={"all":aggregate(rr),"core_angles":aggregate(core),"by_phase":{p:aggregate([r for r in core if r["phase"]==p])for p in pilot["phase_results"]},
                       "by_metric":{k:aggregate([r for r in core if r["metric"]==k])for k in CORE_ANGLES}}
    return {"status":"candidate_reference_and_validation_not_scoring_accuracy","group_counts":counts,"summaries":result,"reference":reference,"rows":rows}

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("pilot",type=Path);p.add_argument("manifest",type=Path);p.add_argument("--out",type=Path,required=True);a=p.parse_args()
    r=run(json.loads(a.pilot.read_text()),json.loads(a.manifest.read_text()));a.out.write_text(json.dumps(r,ensure_ascii=False,indent=2,allow_nan=False))
    print(json.dumps({"group_counts":r["group_counts"],"core_angles":{k:v["core_angles"]for k,v in r["summaries"].items()}},ensure_ascii=False))
if __name__=="__main__":main()
