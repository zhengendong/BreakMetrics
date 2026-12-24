"""BreakMetrics local-only single-user HTTP service."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import json
import mimetypes
from pathlib import Path
import re
import shutil
import threading
from urllib.parse import unquote,urlsplit
from uuid import uuid4
from .pose import process
from .analysis import report as analysis_report, frame_metrics
from . import coach

ROOT=Path(__file__).resolve().parents[1]
DIST=ROOT/"frontend"/"dist"
MAX_BYTES=150*1024*1024
ID=re.compile(r"[a-f0-9]{32}")
TAG={"起步","接圈"}

def save(path,data):
    tmp=path.with_name(path.name+"."+uuid4().hex+".tmp")
    tmp.write_text(json.dumps(data,ensure_ascii=False,allow_nan=False,separators=(",",":")),encoding="utf-8")
    tmp.replace(path)

def load(path):
    return json.loads(path.read_text(encoding="utf-8"))

class Store:
    def __init__(self,root,model):
        self.root=root;self.model=model
        self.root.mkdir(parents=True,exist_ok=True)
        self.worker=ThreadPoolExecutor(max_workers=1)
        self.lock=threading.Lock()
        for p in self.root.glob("*/job.json"):
            try:
                job=load(p)
                if job.get("status") in ("queued","processing"):
                    job.update(status="failed",error="处理已停止，请重新导入")
                    save(p,job)
            except (OSError,ValueError):pass
    def run(self,p,name,roi):
        def state(status,**x):
            save(p/"job.json",dict(id=p.name,name=name,status=status,roi=roi,**x))
        try:
            state("processing",processed=0,total=None)
            data=process(p/"input",p/"play.tmp.mp4",self.model,roi,
                         lambda count,total:state("processing",processed=count,total=total))
            (p/"play.tmp.mp4").replace(p/"play.mp4")
            save(p/"pose.json",data)
            state("ready",frames=len(data["frames"]),detected=data["detected"])
        except Exception as e:
            (p/"play.tmp.mp4").unlink(missing_ok=True)
            msg=str(e) if isinstance(e,ValueError) else "视频处理失败，请检查编码格式与模型依赖。"
            print("processing failed:",type(e).__name__,str(e)[:250],flush=True)
            state("failed",error=msg)

class Handler(BaseHTTPRequestHandler):
    protocol_version="HTTP/1.1"
    def policy(self):
        port=self.server.server_port
        ok={f"127.0.0.1:{port}",f"localhost:{port}"} | self.server.preview_hosts
        if self.headers.get("Host") not in ok:
            self.reply({"error":"仅允许本机访问"},403);return False
        if self.headers.get("Origin") and self.headers["Origin"] not in {"http://"+p for p in ok}:
            self.reply({"error":"不接受跨站请求"},403);return False
        return True
    def headers_for(self,t,n,status=200,extra=()):
        self.send_response(status)
        self.send_header("Content-Type",t);self.send_header("Content-Length",str(n))
        self.send_header("Cache-Control","no-store")
        self.send_header("X-Content-Type-Options","nosniff")
        self.send_header("Referrer-Policy","no-referrer")
        self.send_header("Content-Security-Policy","default-src 'self'; style-src 'self' 'unsafe-inline'; media-src 'self' blob:; img-src 'self' data:; frame-ancestors 'none'")
        for k,v in extra:self.send_header(k,str(v))
        self.end_headers()
    def reply(self,d,status=200):
        raw=json.dumps(d,ensure_ascii=False).encode()
        self.headers_for("application/json; charset=utf-8",len(raw),status)
        self.wfile.write(raw)
    def file(self,p,mime):
        n=p.stat().st_size; start=0;end=n-1;code=200; extra=[("Accept-Ranges","bytes")]
        rng=self.headers.get("Range"); match=re.fullmatch(r"bytes=(\d*)-(\d*)",rng or "")
        if rng:
            if not match or not any(match.groups()):
                self.headers_for(mime,0,416,[("Content-Range",f"bytes */{n}")]);return
            a,b=match.groups()
            if a:start=int(a);end=min(n-1,int(b)) if b else n-1
            else:start=max(0,n-int(b))
            if start> end or start>=n:
                self.headers_for(mime,0,416,[("Content-Range",f"bytes */{n}")]);return
            code=206;extra.append(("Content-Range",f"bytes {start}-{end}/{n}"))
        count=end-start+1;self.headers_for(mime,count,code,extra)
        try:
            with p.open("rb") as f:
                f.seek(start)
                while count>0:
                    block=f.read(min(count,262144))
                    if not block:break
                    self.wfile.write(block);count-=len(block)
        except (BrokenPipeError,ConnectionResetError):pass
    def coach_clip(self,path):
        m=re.fullmatch(r"/api/clips/([a-f0-9]{32})/ai-coach/(prompt|generate)",path)
        if m:
            p=self.server.store.root/m[1]
            if (p/"job.json").is_file():return p,m[2]
        return None,None
    def job(self,path):
        m=re.fullmatch(r"/api/clips/([a-f0-9]{32})(?:/(pose|video|markers|crop|analysis|anchors|frame-metrics))?",path)
        if m:
            p=self.server.store.root/m[1]
            if (p/"job.json").is_file():return p,m[2]
        return None,None
    def do_GET(self):
        if not self.policy():return
        path=urlsplit(self.path).path
        if path=="/api/health":return self.reply({"ok":True})
        if path=="/api/ai-coach/config":
            # Masked view only; the key itself never leaves the machine.
            return self.reply(coach.public_config(coach.load_config(self.server.store.root)))
        cp,cpart=self.coach_clip(path)
        if cp and cpart=="prompt":
            ev=cp/"evaluation.json"
            if not ev.exists():return self.reply({"error":"尚无评价参数，无法打包提示词"},404)
            try:return self.reply(coach.prompt_preview(load(ev)))
            except coach.CoachError as e:return self.reply({"error":str(e)},409)
        if path=="/api/clips":
            jobs=sorted(self.server.store.root.glob("*/job.json"),key=lambda p:p.stat().st_mtime,reverse=True)
            return self.reply([load(x) for x in jobs[:100]])
        p,part=self.job(path)
        if p:
            if part is None:return self.reply(load(p/"job.json"))
            if part=="markers":return self.reply(load(p/"markers.json") if (p/"markers.json").exists() else [])
            if load(p/"job.json")["status"]!="ready":return self.reply({"error":"视频尚未就绪"},409)
            if part=="analysis":
                ev=p/"evaluation.json"; an=p/"anchors.json"
                corrections={int(k):v for k,v in load(an).items()} if an.exists() else None
                return self.reply(analysis_report(p.name,load(ev) if ev.exists() else None,corrections))
            if part=="frame-metrics":
                ev=p/"evaluation.json"
                if not ev.exists():return self.reply({"error":"尚无评价，无法计算逐帧指标"},404)
                return self.reply(frame_metrics(load(p/"pose.json"),load(ev)))
            if part=="pose":return self.file(p/"pose.json","application/json")
            if part=="video":return self.file(p/"play.mp4","video/mp4")
        if path=="/":return self.file(DIST/"index.html","text/html; charset=utf-8") if (DIST/"index.html").exists() else self.reply({"error":"先构建前端"},503)
        if re.fullmatch(r"/assets/[\w.-]+",path):
            f=DIST/path.lstrip("/")
            if f.is_file():return self.file(f,mimetypes.guess_type(f)[0] or "application/octet-stream")
        self.reply({"error":"找不到资源"},404)
    def receive_length(self,limit):
        try:n=int(self.headers.get("Content-Length","0"))
        except ValueError:n=0
        if not 0<n<=limit:raise ValueError("文件为空或超过大小限制")
        return n
    def read_json(self):
        return json.loads(self.rfile.read(self.receive_length(16000)))
    def do_POST(self):
        if not self.policy():return
        path=urlsplit(self.path).path
        try:
            if path=="/api/ai-coach/config":
                try:return self.reply(coach.save_config(self.server.store.root,self.read_json()))
                except coach.CoachError as e:return self.reply({"error":str(e)},400)
            cp,cpart=self.coach_clip(path)
            if cp and cpart=="generate":
                ev=cp/"evaluation.json"
                if not ev.exists():return self.reply({"error":"尚无评价参数，无法生成建议"},404)
                cfg=coach.load_config(self.server.store.root)
                try:
                    advice=coach.generate(cfg,coach.build_messages(load(ev)))
                except coach.CoachError as e:
                    status=409 if "尚未配置" in str(e) else 502
                    return self.reply({"error":str(e)},status)
                return self.reply({"advice":advice,"model":cfg.get("model")})
            if path=="/api/clips":
                if not self.headers.get("Content-Type","").startswith("application/octet-stream"):
                    self.close_connection=True;return self.reply({"error":"需要视频文件"},415)
                n=self.receive_length(MAX_BYTES)
                name=unquote(self.headers.get("X-Filename","视频"))[:180].replace("\\","/").rsplit("/",1)[-1]
                p=self.server.store.root/uuid4().hex;p.mkdir()
                try:
                    with (p/"input").open("wb") as f:
                        while n:
                            b=self.rfile.read(min(n,262144))
                            if not b:raise ValueError("视频传输中断")
                            f.write(b);n-=len(b)
                except Exception:shutil.rmtree(p);raise
                save(p/"job.json",dict(id=p.name,name=name,status="queued",roi=None))
                self.server.store.worker.submit(self.server.store.run,p,name,None)
                return self.reply({"id":p.name},202)
            p,part=self.job(path)
            if p and part=="crop":
                roi=self.read_json()
                if not (isinstance(roi,list) and len(roi)==4 and all(type(v) in (int,float) and 0<=v<=1 for v in roi) and roi[2]-roi[0]>=.06 and roi[3]-roi[1]>=.06):
                    raise ValueError("分析区域不合法")
                with self.server.store.lock:
                    original=load(p/"job.json")
                    if original["status"]!="ready":return self.reply({"error":"请先等待处理完成"},409)
                    target=self.server.store.root/uuid4().hex;target.mkdir()
                    shutil.copyfile(p/"input",target/"input")
                    name=original["name"]+" · 选区"
                    save(target/"job.json",dict(id=target.name,name=name,status="queued",roi=roi))
                    self.server.store.worker.submit(self.server.store.run,target,name,roi)
                    return self.reply({"id":target.name},202)
            if p and part=="markers":
                data=self.read_json()
                count=load(p/"job.json").get("frames",0)
                if not isinstance(data,list) or len(data)>100:raise ValueError("标记数据不合法")
                out=[]
                for m in data:
                    if not isinstance(m,dict) or m.get("label") not in TAG or type(m.get("frame")) is not int or not 0<=m["frame"]<count:
                        raise ValueError("标记帧不合法")
                    tag={"frame":m["frame"],"label":m["label"]}
                    if tag not in out:out.append(tag)
                out.sort(key=lambda x:x["frame"]);save(p/"markers.json",out)
                return self.reply(out)
            if p and part=="anchors":
                # Manual anchor correction fallback; automatic segmentation
                # remains the primary path and is never overwritten on disk.
                data=self.read_json()
                count=load(p/"job.json").get("frames",0)
                if not isinstance(data,dict):raise ValueError("锚点修正不合法")
                out={}
                for k,v in data.items():
                    if not k.isdigit() or type(v) is not int or not 0<=v<count:
                        raise ValueError("锚点修正不合法")
                    out[k]=v
                save(p/"anchors.json",out)
                return self.reply(out)
            return self.reply({"error":"找不到资源"},404)
        except (ValueError,TypeError,OverflowError):
            self.close_connection=True
            return self.reply({"error":"请求无效；视频须小于 150 MB，选区和标记须有效。"},400)

def main():
    a=argparse.ArgumentParser()
    a.add_argument("--port",type=int,default=8765)
    a.add_argument("--preview-port",type=int,help="Optional loopback preview proxy port")
    a.add_argument("--data",type=Path,default=ROOT/"runtime")
    a.add_argument("--model",type=Path,default=ROOT/"models"/"pose_landmarker_heavy.task")
    cfg=a.parse_args()
    with ThreadingHTTPServer(("127.0.0.1",cfg.port),Handler) as http:
        http.preview_hosts={f"{h}:{cfg.preview_port}" for h in ("localhost","127.0.0.1")} if cfg.preview_port else set()
        http.store=Store(cfg.data,cfg.model)
        print(f"BreakMetrics: http://127.0.0.1:{http.server_port}",flush=True)
        http.serve_forever()
if __name__=="__main__":main()
