"""Independent phase-window diagnostics; never modifies the reference or issues scores."""
from __future__ import annotations
from pathlib import Path
import argparse,json
from .keyframe_window import (PHASES,CIRCULAR,key_window,raw_features,phase_keys,
                              observe_window,estimate_scale,wrap)

def evaluate(primary,comparison,manifest,profile,reference):
    expected_model=profile["pose_model"]["weights_sha256"]
    for data,mode in ((primary,"VIDEO"),(comparison,"IMAGE")):
        m=data.get("pose_model",{})
        if m.get("sha256")!=expected_model or m.get("running_mode")!=mode:
            raise ValueError(f"Expected matching Heavy model in {mode} mode")
    if reference.get("model_sha256")!=expected_model:raise ValueError("Reference model mismatch")
    if (primary["width"],primary["height"],primary["timebase"])!=(comparison["width"],comparison["height"],comparison["timebase"]):raise ValueError("Pose geometry/timebase mismatch")
    if not primary.get("clip_sha256") or primary["clip_sha256"]!=comparison.get("clip_sha256"):raise ValueError("Different or unverified source videos")
    ticks=[t for t,_ in primary["frames"]]
    if ticks!=[t for t,_ in comparison["frames"]]:raise ValueError("Different source frame timeline")
    if type(manifest.get("mirror")) is not bool:raise ValueError("Explicit rotation mirror mapping is required")
    # experimental automatic is labelled as such; it is never upgraded to
    # automatic_validated before the frozen blind test passes.
    if manifest.get("anchor_source") not in ("manual_reviewed","automatic_validated","automatic_experimental"):
        raise ValueError("Stage anchor provenance is required")
    if not manifest.get("segments"):raise ValueError("At least one observed segment is required")
    # scale_px override: anchor-correction recompute reuses the original
    # fixed scale so only the corrected windows change.
    scale=manifest.get("scale_px") or estimate_scale(primary,manifest.get("scale_frames",[]))
    mask={int(i):tuple(v) for i,v in manifest.get("masked_points",{}).items()}
    results=[]
    for seg in manifest["segments"]:
        phase=seg["phase"];start=seg["start_frame"];end=seg["end_frame"]
        if phase not in PHASES:raise ValueError(f"Invalid phase: {phase}")
        idx=key_window(ticks,start,end,primary["timebase"],primary.get("endTick"))
        px={i:raw_features(primary,i,manifest["mirror"],scale,mask.get(i,()))for i in idx}
        py={i:raw_features(comparison,i,manifest["mirror"],scale,mask.get(i,()))for i in idx}
        values={}
        for key in phase_keys(profile,phase):
            o=observe_window(px,py,idx,ticks,primary["timebase"],key,profile)
            band=reference["phases"].get(phase,{}).get(key,{}).get("equal_dancer_window_band")
            x=o["crosschecked_video_value"]
            if band and x is not None:
                val=wrap(x-band["center"]) if band["circular_offsets"] else x
                low,high=band["p10"],band["p90"]
                o["reference"]={"target":band["center"],"lower":low,"upper":high,"circular_offsets":band["circular_offsets"],"dancers":band["dancers"],"windows":band["windows"],"status":"descriptive_not_pass_fail"}
                o["deviation"]="below" if val<low else "above" if val>high else "inside"
                o["outside_distance"]=max(low-val,val-high,0)
            else:o["deviation"]="unavailable"
            values[key]=o
        results.append({"attempt":seg.get("attempt"),"cycle":seg.get("cycle"),"phase":phase,
                        "segment_id":seg.get("segment_id"),
                        "phase_status":seg.get("phase_status","observed_candidate"),
                        "cycle_status":seg.get("cycle_status"),
                        "anchor_source":seg.get("anchor_source") or manifest["anchor_source"],
                        "anchor_confidence":seg.get("anchor_confidence"),
                        "anchor_corrected":bool(seg.get("anchor_corrected")),
                        "original_anchor_frame":seg.get("original_anchor_frame"),
                        "segment_start_frame":seg.get("segment_start_frame",start),
                        "anchor_frame":start,"end_frame":end,"anchor_s":ticks[start]/primary["timebase"],
                        "window_frames":idx,"metrics":values})
    limitations=["Phase boundaries supplied by an independent reviewer or a separately validated detector; no automatic count here.",
                 "Reference ranges are descriptive 2D projection observations, not pass/fail limits.",
                 "A mismatch or missing pose must not be equated with a dancer's error."]
    if manifest["anchor_source"]=="automatic_experimental":
        limitations.insert(0,"Anchors come from the experimental automatic segmenter, not yet validated on the frozen blind set.")
    return {"status":"independent_pilot_diagnostic_not_score","score":None,
            "reference_version":reference["reference_version"],"anchor_source":manifest["anchor_source"],
            "segmentation_revision":manifest.get("segmentation_revision"),
            "model_sha256":expected_model,"source_sha256":primary["clip_sha256"],"scale_px":scale,
            "primary_roi":primary.get("roi"),"comparison_roi":comparison.get("roi"),
            "mirror":manifest["mirror"],"results":results,
            "limitations":limitations}

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("video_pose",type=Path);p.add_argument("image_pose",type=Path);p.add_argument("segments",type=Path);p.add_argument("--profile",type=Path,default=Path("standards/flare/action-profile.json"));p.add_argument("--reference",type=Path,default=Path("standards/flare/reference/v0.1.0-pilot.json"));p.add_argument("--out",type=Path,required=True);a=p.parse_args()
    r=evaluate(*(json.loads(f.read_text())for f in (a.video_pose,a.image_pose,a.segments,a.profile,a.reference)))
    a.out.write_text(json.dumps(r,ensure_ascii=False,indent=2,allow_nan=False))
    print(json.dumps({"segments":len(r["results"]),"score":None,"reference_version":r["reference_version"]},ensure_ascii=False))
if __name__=="__main__":main()
