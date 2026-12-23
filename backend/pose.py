"""Canonical display timeline and MediaPipe extraction."""
from fractions import Fraction
import math
import hashlib
from pathlib import Path

CLOCK = 90_000
TBASE = Fraction(1, CLOCK)
MAX_SECONDS = 180
MAX_FRAMES = 12_000
MODEL_WEIGHTS = {
    "64437af838a65d18e5ba7a0d39b465540069bc8aae8308de3e318aad31fcbc7b": "MediaPipe Pose Landmarker Heavy",
    "59929e1d1ee95287735ddd833b19cf4ac46d29bc7afddbbf6753c459690d574a": "MediaPipe Pose Landmarker Lite",
}

def model_provenance(model: Path):
    digest=hashlib.sha256(model.read_bytes()).hexdigest()
    return {"name":MODEL_WEIGHTS.get(digest,"未识别模型"),"sha256":digest}


def crop_box(width, height, roi):
    if roi is None:
        return 0, 0, width, height
    a,b,c,d=roi
    l,t,r,u=round(a*width),round(b*height),round(c*width),round(d*height)
    if r-l<40 or u-t<40:
        raise ValueError("分析区域太小")
    return l,t,r,u

def acceptable_pose(current, previous):
    """Conservative break on a large apparent subject-center jump."""
    if current is None or previous is None:
        return True
    return math.dist(current, previous) <= 0.22

def process(source: Path, proxy: Path, model: Path, roi, progress):
    import av
    import mediapipe as mp
    if not model.is_file():
        raise ValueError("MediaPipe 模型文件未安装")
    provenance=model_provenance(model)
    opts=mp.tasks.vision.PoseLandmarkerOptions(
        base_options=mp.tasks.BaseOptions(model_asset_path=str(model),
                                       delegate=mp.tasks.BaseOptions.Delegate.CPU),
        running_mode=mp.tasks.vision.RunningMode.VIDEO,num_poses=1)
    frames=[]
    last_ts=-1
    first_pts=None
    previous=None
    last_packet=None
    last_delta=3000
    with av.open(str(source)) as src, mp.tasks.vision.PoseLandmarker.create_from_options(opts) as tracker, av.open(str(proxy),"w",options={"movflags":"+faststart","video_track_timescale":str(CLOCK)}) as dst:
        if not src.streams.video:
            raise ValueError("没有可解码的视频轨道")
        stream=src.streams.video[0]
        if stream.width*stream.height>9_000_000 or max(stream.width,stream.height)>4096:
            raise ValueError("首版支持最高 4K 视频")
        rotation = getattr(stream, "metadata", {}).get("rotate","0")
        if rotation not in ("0","360","-360"):
            raise ValueError("请先将视频导出为正常方向")
        total=stream.frames or None
        writer=None
        for i,f in enumerate(src.decode(stream)):
            if f.pts is None or not f.time_base:
                raise ValueError("视频缺少逐帧时间戳")
            absolute=Fraction(f.pts)*f.time_base
            if first_pts is None:
                first_pts=absolute
            tick=round((absolute-first_pts)*CLOCK)
            if tick<0 or (frames and tick<=frames[-1][0]):
                raise ValueError("视频帧时间戳不连续或重复")
            if i>=MAX_FRAMES or tick>CLOCK*MAX_SECONDS:
                raise ValueError("请先剪成不超过 3 分钟的片段")
            if getattr(f,"rotation",0):
                raise ValueError("请先将视频导出为正常方向")
            if writer is None:
                ratio=min(1,1280/max(f.width,f.height))
                w,h=max(2,int(f.width*ratio)//2*2),max(2,int(f.height*ratio)//2*2)
                sar=getattr(stream,"sample_aspect_ratio",None)
                if sar and sar!=1:
                    raise ValueError("请先将视频导出为方形像素")
                source_shape=(f.width,f.height)
                box=crop_box(w,h,roi)
                writer=dst.add_stream("libx264",rate=30,options={"crf":"21","preset":"fast","tune":"zerolatency","bf":"0"})
                writer.width=w;writer.height=h;writer.pix_fmt="yuv420p"
                writer.time_base=TBASE;writer.codec_context.time_base=TBASE
            if (f.width,f.height)!=source_shape:
                raise ValueError("视频中途改变分辨率")
            rgb=f.reformat(width=w,height=h,format="rgb24").to_ndarray()
            l,t,r,b=box
            img=mp.Image(image_format=mp.ImageFormat.SRGB,data=rgb[t:b,l:r].copy())
            ts=max(last_ts+1,round(tick*1000/CLOCK));last_ts=ts
            result=tracker.detect_for_video(img,ts)
            points=None
            if result.pose_landmarks:
                def point(p):
                    q=((p.x*(r-l)+l)/w,(p.y*(b-t)+t)/h,p.visibility or 0)
                    return [round(x,5) for x in q] if all(map(math.isfinite,q)) else None
                candidate=[point(p) for p in result.pose_landmarks[0]]
                hips=[candidate[k] for k in (23,24) if candidate[k] and candidate[k][2]>=.45]
                center=tuple(sum(p[k] for p in hips)/len(hips) for k in (0,1)) if hips else None
                if (center is None and previous is None) or (center is not None and acceptable_pose(center,previous)):
                    points=candidate
                    if center is not None:previous=center
            frames.append([tick,points])
            pix=f.reformat(width=w,height=h,format="yuv420p")
            pix.pts=tick;pix.time_base=TBASE
            for pkt in writer.encode(pix):
                if last_packet is not None:
                    last_delta=pkt.pts-last_packet.pts
                    last_packet.duration=last_delta
                    dst.mux(last_packet)
                last_packet=pkt
            if i%15==0:
                progress(i+1,total)
        if writer is None: raise ValueError("没有读到视频帧")
        for pkt in writer.encode():
            if last_packet is not None:
                last_delta=pkt.pts-last_packet.pts
                last_packet.duration=last_delta
                dst.mux(last_packet)
            last_packet=pkt
        if last_packet is not None:
            last_packet.duration=last_delta
            dst.mux(last_packet)
    # Compare the playable proxy timeline with input before exposing the job.
    with av.open(str(proxy)) as check:
        out=[round(Fraction(f.pts)*f.time_base*CLOCK) for f in check.decode(video=0)]
    if out != [x[0] for x in frames]:
        raise ValueError("播放副本的帧时间戳不匹配，已停止而非展示错位骨架")
    return {"timebase":CLOCK,"width":w,"height":h,"endTick":frames[-1][0]+last_delta,
            "frames":frames,"detected":sum(x[1] is not None for x in frames),
            "roi":roi,"pose_model":provenance}
