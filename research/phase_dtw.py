"""Experimental phase-constrained DTW; no score or official reference limits."""
from __future__ import annotations
from bisect import bisect_left
from collections import defaultdict
from statistics import median
from pathlib import Path
import argparse,json,math
from .pose_audit import joint,angle,vector,point

GRID=21
ALIGN=("left_knee_angle","right_knee_angle","left_hip_angle","right_hip_angle","leg_open_angle")
CORE=(11,12,13,14,15,16,23,24,25,26,27,28)
SWAP={i:i+1 if i%2 else i-1 for i in CORE}
ENTRY=("E_BACK","E_LEFT","P_FRONT","P_RIGHT","P_BACK")
CONT=("P_BACK","P_LEFT","P_FRONT","P_RIGHT","P_BACK")
NEXT={a:b for a,b in zip(ENTRY,ENTRY[1:])}|{a:b for a,b in zip(CONT,CONT[1:])}
# Research settings, not validated scoring thresholds.
SETTINGS={"grid_points":GRID,"visibility":.5,"band_grid_fraction":.2,"max_warp_run":2,
          "warp_step_penalty":.01,"missing_feature_penalty":.08,"no_overlap_cost":.5,
          "min_shared_alignment_features":3,"min_reliable_grid_fraction":.55,
          "min_reliable_path_fraction":.55,"max_interpolation_gap_frames":1,
          "min_dancers_for_observed_range":2}
def mid(a,b):return tuple((x+y)/2 for x,y in zip(a,b)) if a and b else None
def features(data,index,mirror,scale=None,bad=()):
    pts=data["frames"][index][1];w,h=data["width"],data["height"]
    def get(k):
        raw=SWAP[k] if mirror else k
        if raw in bad:return None
        v=point(pts,raw,w,h,SETTINGS["visibility"])
        return (w-v[0] if mirror else v[0],-v[1]) if v else None
    p={k:get(k) for k in CORE}; H=mid(p[23],p[24]);C=mid(p[11],p[12])
    out={}
    for side,a,b,c,d,e,f in (("left",11,13,15,23,25,27),("right",12,14,16,24,26,28)):
        out[side+"_knee_angle"]=joint(p[d],p[e],p[f])
        out[side+"_hip_angle"]=joint(p[a],p[d],p[e])
        out[side+"_elbow_angle"]=joint(p[a],p[b],p[c])
    out["leg_open_angle"]=angle(vector(p[23],p[27]),vector(p[24],p[28])) if all(p[k] for k in (23,24,27,28)) else None
    if H and C:out["trunk_tilt_abs_deg"]=angle((0,1),vector(H,C))
    else:out["trunk_tilt_abs_deg"]=None
    for k in CORE:
        for dim,axis in enumerate(("x","y")):
            out[f"landmark.{k}.{axis}"]=(p[k][dim]-H[dim])/scale if p[k] and H and scale else None
    out["hip_height_shoulder"]=(H[1]-C[1])/scale if H and C and scale else None
    out["foot_span"]=abs(p[27][0]-p[28][0])/scale if p[27] and p[28] and scale else None
    return out

def estimate_scale(data,indices):
    lens=[]
    for i in indices:
        pts=data["frames"][i][1];w,h=data["width"],data["height"]
        s=mid(point(pts,11,w,h,.5),point(pts,12,w,h,.5));q=mid(point(pts,23,w,h,.5),point(pts,24,w,h,.5))
        if s and q:lens.append(math.dist(s,q))
    if len(lens)<3:return None
    m=median(lens)
    return m if m>5 and (max(lens)-min(lens))/m<=.25 else None

def phase_grid(data,start,end,mirror,scale,masked,grid=GRID):
    """Interpolate only between adjacent valid original frames. End included for matching;
    next phase shares anchor, so do not sum endpoints for phase-duration statistics."""
    ticks=[x[0] for x in data["frames"]]
    assert 0<=start<end<len(ticks)
    rows=[features(data,i,mirror,scale,masked.get(i,())) for i in range(start,end+1)]
    ts=ticks[start:end+1]; keys=list(rows[0]);result=[]
    for g in range(grid):
        t=ts[0]+(ts[-1]-ts[0])*g/(grid-1);r=bisect_left(ts,t)
        if r<len(ts) and abs(ts[r]-t)<1e-7:
            vals=rows[r].copy(); frames=[start+r,start+r]
        elif r==0 or r>=len(ts):
            vals={k:None for k in keys};frames=None
        else:
            l=r-1; frac=(t-ts[l])/(ts[r]-ts[l])
            # Do not span missing poses or exceptional presentation gaps.
            ok= ts[r]-ts[l] <= 1.5*median([b-a for a,b in zip(ts,ts[1:])])
            vals={k:rows[l][k]*(1-frac)+rows[r][k]*frac if ok and rows[l][k] is not None and rows[r][k] is not None else None for k in keys}
            frames=[start+l,start+r]
        result.append({"tick":t,"source_frames":frames,"features":vals})
    return result

def common(a,b):
    return [k for k in ALIGN if a.get(k) is not None and b.get(k) is not None]
def cell_cost(a,b):
    ks=common(a,b)
    if not ks:return SETTINGS["no_overlap_cost"],0
    return sum(((a[k]-b[k])/180)**2 for k in ks)/len(ks)+SETTINGS["missing_feature_penalty"]*(1-len(ks)/len(ALIGN)),len(ks)
def dtw(a,b):
    """Monotonic, endpoint-locked, bounded path; missing data penalized, never filled."""
    n,m=len(a),len(b)
    if min(n,m)<2:return None
    # state=(i,j,step,run), step D,H,V; separate runs bound repeated replication
    costs={}; prev={};good={}
    for i in range(n):
        for j in range(m):
            if abs(i/(n-1)-j/(m-1))>SETTINGS["band_grid_fraction"]+1e-10:continue
            c,k=cell_cost(a[i]["features"],b[j]["features"])
            if i==j==0:costs[(0,0,"D",0)]=c;good[(0,0,"D",0)]=k;continue
            for di,dj,direction in ((1,1,"D"),(1,0,"V"),(0,1,"H")):
                if i<di or j<dj:continue
                for pd,pr in (("D",0),("H",1),("H",2),("V",1),("V",2)):
                    prior=(i-di,j-dj,pd,pr)
                    if prior not in costs:continue
                    run=0 if direction=="D" else pr+1 if pd==direction else 1
                    if run>SETTINGS["max_warp_run"]:continue
                    state=(i,j,direction,run);score=costs[prior]+c+(0 if direction=="D" else SETTINGS["warp_step_penalty"])
                    if score<costs.get(state,float("inf")):
                        costs[state]=score;prev[state]=prior;good[state]=k
    end=[s for s in costs if s[:2]==(n-1,m-1)]
    if not end:return None
    state=min(end,key=costs.get); total=costs[state];path=[];shares=[]
    while True:
        path.append(state[:2]);shares.append(good[state])
        if state not in prev:break
        state=prev[state]
    path.reverse();shares.reverse()
    reliable=sum(x>=SETTINGS["min_shared_alignment_features"] for x in shares)/len(shares)
    return {"path":path,"shared_feature_counts":shares,"cost":total/len(path),
            "reliable_fraction":reliable,"accepted":reliable>=SETTINGS["min_reliable_path_fraction"],
            "max_progress_shift":max(abs(i/(n-1)-j/(m-1)) for i,j in path),
            "diagonal_cost":sum(cell_cost(x["features"],y["features"])[0] for x,y in zip(a,b))/n if n==m else None}
def grid_coverage(g):
    return sum(sum(r["features"].get(k) is not None for k in ALIGN)>=SETTINGS["min_shared_alignment_features"] for r in g)/len(g)
def aggregate(aligned,ref_grid):
    # Each dancer contributes one median per point, not one vote for every circle or warped frame.
    rows=[]
    for i in range(len(ref_grid)):
        by_feature=defaultdict(lambda:defaultdict(list));seg_counts=defaultdict(int)
        for seg,match in aligned:
            js=[j for (ii,j),shared in zip(match["path"],match["shared_feature_counts"]) if ii==i and shared>=SETTINGS["min_shared_alignment_features"]]
            for k in ref_grid[i]["features"]:
                v=[seg["grid"][j]["features"].get(k) for j in js];v=[x for x in v if x is not None]
                if v:by_feature[k][seg["dancer_id"]].append(median(v));seg_counts[k]+=1
        out={}
        for k in ref_grid[i]["features"]:
            vals=[median(v) for v in by_feature[k].values()]
            out[k]={"target":round(median(vals),4) if vals else None,
                    "observed_lower":round(min(vals),4) if len(vals)>=SETTINGS["min_dancers_for_observed_range"] else None,
                    "observed_upper":round(max(vals),4) if len(vals)>=SETTINGS["min_dancers_for_observed_range"] else None,
                    "dancer_count":len(vals),"segment_count":seg_counts[k],
                    "status":"exploratory_range_not_threshold" if len(vals)>=SETTINGS["min_dancers_for_observed_range"] else "insufficient_independent_samples"}
        rows.append({"progress":i/(len(ref_grid)-1),"features":out})
    return rows

def exact_anchor(aligned):
    """The physical anchor is the original start frame, not DTW-warped time."""
    by_feature=defaultdict(lambda:defaultdict(list))
    for seg,_ in aligned:
        f=seg["grid"][0]["features"]
        for k,v in f.items():
            if v is not None:by_feature[k][seg["dancer_id"]].append(v)
    out={}
    if not aligned:return out
    for k in aligned[0][0]["grid"][0]["features"]:
        groups=by_feature[k];vals=[median(v) for v in groups.values()]
        out[k]={"target":round(median(vals),4) if vals else None,
                "observed_lower":round(min(vals),4) if len(vals)>=SETTINGS["min_dancers_for_observed_range"] else None,
                "observed_upper":round(max(vals),4) if len(vals)>=SETTINGS["min_dancers_for_observed_range"] else None,
                "dancer_count":len(vals),"segment_count":sum(map(len,groups.values())),
                "status":"exploratory_range_not_threshold" if len(vals)>=SETTINGS["min_dancers_for_observed_range"] else "insufficient_independent_samples"}
    return out

def run(manifest,pose_dir,profile):
    model=profile["pose_model"]; groups=defaultdict(list); skips=[]; intake=[]; modes=set()
    for clip in manifest["clips"]:
        if not clip.get("include"):
            intake.append({"clip":clip["clip_id"],"status":"held","reason":clip["reason"]});continue
        id=clip["clip_id"];data=json.loads((pose_dir/(id+".json")).read_text())
        if data.get("pose_model",{}).get("sha256")!=model["weights_sha256"]:raise ValueError("Only exact Heavy weights permitted: "+id)
        mode=data.get("pose_model",{}).get("running_mode","unrecorded")
        modes.add(mode)
        if manifest.get("expected_running_mode") and mode!=manifest["expected_running_mode"]:
            raise ValueError("Unexpected pose inference mode: "+id)
        if len(modes)>1:
            raise ValueError("Do not mix pose inference modes in calibration")
        indices=clip["anchors"]; scale=estimate_scale(data,clip.get("scale_frames",[]))
        masked={int(i):tuple(v) for i,v in clip.get("masked_points",{}).items()}
        if any(b["frame"]<=a["frame"] or NEXT.get(a["phase"])!=b["phase"] for a,b in zip(indices,indices[1:])):raise ValueError("Invalid phase sequence "+id)
        intake.append({"clip":id,"status":"pilot_candidate","scale_px":scale,"direction_mirror":clip["mirror"],"anchors":len(indices)})
        for a,b in zip(indices,indices[1:]):
            start,end=a["frame"],b["frame"]; phase=a["phase"]
            segid=f"{id}:{start}-{end}"
            if a.get("hold_segment"):
                skips.append({"id":segid,"phase":phase,"reason":a["hold_segment"]});continue
            g=phase_grid(data,start,end,clip["mirror"],scale,masked)
            cov=grid_coverage(g);dur=(data["frames"][end][0]-data["frames"][start][0])/data["timebase"]
            if cov<SETTINGS["min_reliable_grid_fraction"]:
                skips.append({"id":segid,"phase":phase,"reason":"insufficient_alignment_features","coverage":cov});continue
            groups[phase].append({"id":segid,"clip_id":id,"dancer_id":clip["dancer_id"],"start":start,"end":end,"duration_s":dur,"coverage":cov,"grid":g})
    results={}
    for phase in ("E_BACK","E_LEFT","P_FRONT","P_RIGHT","P_BACK","P_LEFT"):
        seq=groups.get(phase,[]); candidates=[]
        for ref in seq:
            aligned=[]; costs=defaultdict(list)
            for s in seq:
                m=dtw(ref["grid"],s["grid"])
                if m and m["accepted"]:
                    aligned.append((s,m));costs[s["dancer_id"]].append(m["cost"])
            # prioritize distinct dancers covered, then dancer-balanced cost.
            candidates.append((len(costs),len(aligned),-sum(median(v) for v in costs.values())/len(costs) if costs else -1,ref,aligned))
        if not candidates:
            results[phase]={"status":"insufficient_data","segments":0};continue
        _,_,_,ref,aligned=max(candidates,key=lambda x:x[:3])
        dancers={s["dancer_id"] for s,m in aligned}
        results[phase]={"status":"exploratory_not_scoring_reference" if len(dancers)>=2 else "insufficient_independent_samples",
                        "reference_segment":ref["id"],"candidate_segments":len(seq),"segments":len(aligned),"dancers":len(dancers),
                        "aligned":[{k:v for k,v in s.items() if k!="grid"}|{"alignment":m,"grid_ticks":[r["tick"] for r in s["grid"]],
                                    "grid_source_frames":[r["source_frames"] for r in s["grid"]]} for s,m in aligned],
                        "anchor_observed":exact_anchor(aligned),
                        "template":aggregate(aligned,ref["grid"]),
                        "unaligned":[s["id"] for s in seq if s["id"] not in {a["id"] for a,m in aligned}]}
    return {"status":"pilot_not_scoring_standard","settings":SETTINGS,"model":model["name"],"model_sha256":model["weights_sha256"],
            "input_inference_modes":sorted(modes),"intake":intake,"skips":skips,"phase_results":results}

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("manifest",type=Path);p.add_argument("pose_dir",type=Path);p.add_argument("--profile",type=Path,default=Path("standards/flare/action-profile.json"));p.add_argument("--out",type=Path,required=True);args=p.parse_args()
    res=run(json.loads(args.manifest.read_text()),args.pose_dir,json.loads(args.profile.read_text()))
    args.out.write_text(json.dumps(res,ensure_ascii=False,indent=2,allow_nan=False))
    print(json.dumps({k:{key:v.get(key) for key in ("status","candidate_segments","segments","dancers")} for k,v in res["phase_results"].items()},ensure_ascii=False))
if __name__=="__main__":main()
