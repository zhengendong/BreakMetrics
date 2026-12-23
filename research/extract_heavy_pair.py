"""Extract a timeline-matched Heavy VIDEO and IMAGE comparison pair locally."""
from __future__ import annotations
import argparse,hashlib,json,math
from pathlib import Path
from fractions import Fraction
from backend.pose import process,model_provenance,crop_box,CLOCK

def extract_pair(src,out,model,video_roi=None,image_roi=None):
    import av
    import mediapipe as mp
    if model_provenance(model)["name"]!="MediaPipe Pose Landmarker Heavy":
        raise ValueError("Use the exact supported Heavy weight file")
    out.mkdir(parents=True,exist_ok=True)
    video_path=out/"video_pose.json";image_path=out/"image_pose.json";proxy=out/"video_proxy.mp4"
    if any(p.exists() for p in (video_path,image_path,proxy)):raise ValueError("Output exists. Choose a new directory.")
    source_hash=hashlib.sha256(src.read_bytes()).hexdigest()
    video=process(src,proxy,model,video_roi,lambda i,n:None)
    video["pose_model"].update(running_mode="VIDEO",roi_mode="fixed_clip" if video_roi else "full_frame");video["clip_sha256"]=source_hash
    w,h=video["width"],video["height"];l,t,r,b=crop_box(w,h,image_roi)
    options=mp.tasks.vision.PoseLandmarkerOptions(base_options=mp.tasks.BaseOptions(model_asset_path=str(model),delegate=mp.tasks.BaseOptions.Delegate.CPU),running_mode=mp.tasks.vision.RunningMode.IMAGE,num_poses=1)
    frames=[];first=None
    with av.open(str(src)) as c,mp.tasks.vision.PoseLandmarker.create_from_options(options) as tracker:
        for i,f in enumerate(c.decode(video=0)):
            if f.pts is None or not f.time_base:raise ValueError("No presentation timestamp")
            absolute=Fraction(f.pts)*f.time_base
            if first is None:first=absolute
            tick=round((absolute-first)*CLOCK)
            if i>=len(video["frames"]) or tick!=video["frames"][i][0]:raise ValueError("Timeline mismatch")
            rgb=f.reformat(width=w,height=h,format="rgb24").to_ndarray()
            result=tracker.detect(mp.Image(image_format=mp.ImageFormat.SRGB,data=rgb[t:b,l:r].copy()))
            points=None
            if result.pose_landmarks:
                def pt(p):
                    q=((p.x*(r-l)+l)/w,(p.y*(b-t)+t)/h,p.visibility or 0)
                    return [round(x,5) for x in q] if all(map(math.isfinite,q)) else None
                points=[pt(p) for p in result.pose_landmarks[0]]
            frames.append([tick,points])
    if len(frames)!=len(video["frames"]):raise ValueError("Frame count mismatch")
    image={k:v for k,v in video.items() if k not in ("frames","detected","roi","pose_model")}
    image.update(frames=frames,detected=sum(p is not None for _,p in frames),roi=list(image_roi) if image_roi else None,
                 pose_model={**model_provenance(model),"running_mode":"IMAGE","roi_mode":"fixed_clip" if image_roi else "full_frame"})
    for path,data in ((video_path,video),(image_path,image)):
        path.write_text(json.dumps(data,separators=(",",":"),allow_nan=False))
    return video,image

def parse_roi(s):
    if s is None:return None
    a=[float(x)for x in s.split(",")]
    if len(a)!=4 or not all(math.isfinite(x) and 0<=x<=1 for x in a) or a[0]>=a[2] or a[1]>=a[3]:raise argparse.ArgumentTypeError("ROI must be x0,y0,x1,y1 in [0,1]")
    return a

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("video",type=Path);p.add_argument("--out",type=Path,required=True);p.add_argument("--model",type=Path,default=Path("models/pose_landmarker_heavy.task"));p.add_argument("--video-roi",type=parse_roi);p.add_argument("--image-roi",type=parse_roi)
    a=p.parse_args();v,i=extract_pair(a.video,a.out,a.model,a.video_roi,a.image_roi)
    print(json.dumps({"frames":len(v["frames"]),"VIDEO_detected":v["detected"],"IMAGE_detected":i["detected"]}))
if __name__=="__main__":main()
