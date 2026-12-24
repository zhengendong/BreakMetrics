"""Extract a timeline-matched Heavy VIDEO and IMAGE comparison pair locally."""
from __future__ import annotations
import argparse,json,math
from pathlib import Path
from backend.pose import process,extract_image_pose,model_provenance

def extract_pair(src,out,model,video_roi=None,image_roi=None):
    if model_provenance(model)["name"]!="MediaPipe Pose Landmarker Heavy":
        raise ValueError("Use the exact supported Heavy weight file")
    out.mkdir(parents=True,exist_ok=True)
    video_path=out/"video_pose.json";image_path=out/"image_pose.json";proxy=out/"video_proxy.mp4"
    if any(p.exists() for p in (video_path,image_path,proxy)):raise ValueError("Output exists. Choose a new directory.")
    # process() already records clip_sha256 / running_mode / roi_mode;
    # extract_image_pose reuses that VIDEO result for the IMAGE pass.
    video=process(src,proxy,model,video_roi,lambda i,n:None)
    image=extract_image_pose(src,video,model,image_roi)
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
