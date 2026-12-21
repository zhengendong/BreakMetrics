"""Summarize approved source intervals; automatic grades are never inferred."""
import argparse
import json
from pathlib import Path
from statistics import median
from .pose_audit import compute, summary

PHASES={"entry":("E1","E2"),"connection":("C1","C2")}
ANGLES=("knee_l_deg","knee_r_deg","leg_spread_deg")

def bounds(pair, length):
    if not isinstance(pair,list) or len(pair)!=2 or any(type(x) is not int for x in pair) or not 1<=pair[0]<=pair[1]<=length:
        raise ValueError("Invalid 1-based evidence range")
    return pair[0]-1,pair[1]-1

def duration_range(rows, start, end):
    a,b=bounds(start,len(rows)); c,d=bounds(end,len(rows))
    if b>=c:return None
    return [round(rows[c]["timeMs"]-rows[b]["timeMs"],3),round(rows[d]["timeMs"]-rows[a]["timeMs"],3)]

def make_report(data,reviews):
    rows=compute(data)
    if not rows:raise ValueError("No source frames")
    parts=[]
    for review in reviews:
        phase=review["phase"]
        if phase not in PHASES:raise ValueError("Unknown phase")
        seq=review.get("sequence")
        if phase=="connection" and (type(seq) is not int or seq<1):raise ValueError("Connection needs an ordinal")
        a,b=bounds(review["frames"],len(rows)); span=rows[a:b+1]
        coverage=summary(span)
        longest={k:0 for k in coverage};run=longest.copy()
        for row in span:
            for key in longest:
                run[key]=run[key]+1 if row[key] is None else 0
                longest[key]=max(longest[key],run[key])
        values={k:[row[k] for row in span if row[k] is not None] for k in ANGLES}
        annotations=review.get("grades",{}); grades={i:None for i in PHASES[phase]}
        if set(annotations)-set(grades):raise ValueError("Criterion does not belong to phase")
        for criterion,mark in annotations.items():
            grade=mark["grade"]
            if not str(mark.get("reviewer") or "").strip() or not str(mark.get("reason") or "").strip():
                raise ValueError("A manual decision must name a reviewer and reason")
            if grade is not None:
                if type(grade) is not int or grade not in (0,1,2):raise ValueError("Invalid grade")
                lo,hi=bounds(mark["evidence"],len(rows))
                if lo<a or hi>b:raise ValueError("Evidence lies outside the reviewed span")
                if criterion in {"E2","C1"} and grade==0 and review.get("outcome")!="confirmed_failed":
                    raise ValueError("Visible stop alone is not confirmed failure")
            grades[criterion]={**mark,"source":"manual"}
        parts.append({"phase":phase,"sequence":seq,"frames":review["frames"],
                      "ptsMs":[span[0]["timeMs"],span[-1]["timeMs"]],"count":len(span),
                      "coverage":coverage,"longestGapFrames":longest,"grades":grades,
                      "anglesMedianDeg":{k:round(median(v),2) if v else None for k,v in values.items()},
                      "outcome":review.get("outcome","unreviewed")})
    return {"rubricVersion":"flare-0.2","frameIndexBase":1,"type":"2D_projection",
            "visibilityFilter":.5,"sourceFrames":len(rows),"totalScore":None,"parts":parts}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("pose",type=Path);p.add_argument("reviews",type=Path);p.add_argument("--out",type=Path,required=True)
    a=p.parse_args()
    result=make_report(json.loads(a.pose.read_text(encoding="utf8")),json.loads(a.reviews.read_text(encoding="utf8")))
    with a.out.open("x",encoding="utf8") as out:json.dump(result,out,indent=2,ensure_ascii=False,allow_nan=False)
if __name__=="__main__": main()
