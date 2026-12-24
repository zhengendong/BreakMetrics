"""Seed one already-evaluated clip into runtime/ so the workbench can
display a real evaluation without re-running extraction.

Inputs are local private artifacts (never committed): the playable
proxy, the Heavy VIDEO pose table and the evaluate_keyframe output
for the same clip. Usage:

  python -m research.seed_demo_clip --video proxy.mp4 \
      --pose video_pose.json --evaluation evaluate.json \
      --name "演示 · 标准示范" [--data runtime]
"""
from __future__ import annotations
import argparse, json, shutil
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]


def main():
    a = argparse.ArgumentParser(description=__doc__)
    a.add_argument("--video", type=Path, required=True)
    a.add_argument("--pose", type=Path, required=True)
    a.add_argument("--evaluation", type=Path, required=True)
    a.add_argument("--name", default="演示片段")
    a.add_argument("--data", type=Path, default=ROOT / "runtime")
    cfg = a.parse_args()
    pose = json.loads(cfg.pose.read_text(encoding="utf-8"))
    evaluation = json.loads(cfg.evaluation.read_text(encoding="utf-8"))
    if pose.get("clip_sha256") != evaluation.get("source_sha256"):
        raise SystemExit("pose 与 evaluation 不是同一段视频（clip_sha256 不一致）")
    clip_id = uuid4().hex
    dest = cfg.data / clip_id
    dest.mkdir(parents=True)
    shutil.copyfile(cfg.video, dest / "play.mp4")
    shutil.copyfile(cfg.pose, dest / "pose.json")
    shutil.copyfile(cfg.evaluation, dest / "evaluation.json")
    markers = []
    for seg in evaluation.get("results", []):
        if seg["phase"] == "E_BACK":
            markers.append({"frame": seg["anchor_frame"], "label": "起步"})
        elif seg["phase"] == "P_BACK":
            markers.append({"frame": seg["anchor_frame"], "label": "接圈"})
    (dest / "markers.json").write_text(
        json.dumps(markers, ensure_ascii=False), encoding="utf-8")
    job = {"id": clip_id, "name": cfg.name, "status": "ready", "roi": pose.get("roi"),
           "frames": len(pose["frames"]), "detected": pose.get("detected")}
    (dest / "job.json").write_text(
        json.dumps(job, ensure_ascii=False), encoding="utf-8")
    print(clip_id)


if __name__ == "__main__":
    main()
