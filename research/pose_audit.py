"""Private analysis of verified pose frames; no predictions or grading."""
import argparse
import json
import math
from pathlib import Path

def point(points, index, width, height, min_visibility):
    if not points or len(points) != 33 or not points[index]:
        return None
    x, y, vis = points[index]
    if not all(map(math.isfinite,(x,y,vis))) or not (0<=x<=1 and 0<=y<=1 and vis>=min_visibility):
        return None
    return x*width, y*height

def angle(v,w):
    n=math.hypot(*v)*math.hypot(*w)
    if n<1e-9:return None
    return round(math.degrees(math.acos(max(-1,min(1,(v[0]*w[0]+v[1]*w[1])/n)))),2)

def vector(a,b):
    return (b[0]-a[0],b[1]-a[1])

def joint(a,b,c):
    return angle(vector(b,a),vector(b,c)) if a and b and c else None

def compute(data,min_visibility=.5):
    if not 0<=min_visibility<=1:
        raise ValueError("Visibility must be within [0,1]")
    width,height,clock=(data[k] for k in ("width","height","timebase"))
    if min(width,height,clock)<=0:raise ValueError("Invalid source dimensions or timebase")
    previous=-1; rows=[]
    for i,(tick,pts) in enumerate(data["frames"]):
        if type(tick) is not int or tick<=previous:raise ValueError("Invalid pose presentation timeline")
        previous=tick
        def p(k):return point(pts,k,width,height,min_visibility)
        hl,hr,kl,kr,al,ar,wl,wr=[p(k) for k in (23,24,25,26,27,28,15,16)]
        center=[round((hl[k]+hr[k])/2,2) for k in (0,1)] if hl and hr else None
        xy=lambda q: [round(x,2) for x in q] if q is not None else None
        rows.append(dict(frame=i,tick=tick,timeMs=round(tick*1000/clock,4),
                       knee_l_deg=joint(hl,kl,al),knee_r_deg=joint(hr,kr,ar),
                       leg_spread_deg=angle(vector(hl,al),vector(hr,ar)) if all((hl,hr,al,ar)) else None,
                       hip_center_px=center,ankle_l_px=xy(al),ankle_r_px=xy(ar),
                       wrist_l_px=xy(wl),wrist_r_px=xy(wr)))
    return rows

def summary(rows):
    keys=("knee_l_deg","knee_r_deg","leg_spread_deg","hip_center_px","ankle_l_px","ankle_r_px","wrist_l_px","wrist_r_px")
    return {k:sum(row[k] is not None for row in rows) for k in keys}

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pose",type=Path)
    parser.add_argument("--out",type=Path,required=True)
    parser.add_argument("--min-visibility",type=float,default=.5)
    args=parser.parse_args()
    rows=compute(json.loads(args.pose.read_text(encoding="utf-8")),args.min_visibility)
    report=dict(schemaVersion=1,system="image_pixels",minVisibility=args.min_visibility,
                frameCount=len(rows),coverage=summary(rows),rows=rows)
    with args.out.open("x",encoding="utf-8") as f:
        json.dump(report,f,ensure_ascii=False,allow_nan=False)
    print(json.dumps({k:v for k,v in report.items() if k!="rows"},ensure_ascii=False))
if __name__=="__main__": main()
