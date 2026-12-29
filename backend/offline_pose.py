"""Linux cloud pose worker: fail closed before opening source media.

Network calls are denied by the kernel in the isolated worker and inherited
by its threads/subprocesses. The HTTP server and opt-in AI coach are separate.
No private input is opened until the guard has been installed successfully.
"""
from __future__ import annotations
import ctypes
import errno
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

def deny_worker_network():
    if sys.platform != "linux":
        raise RuntimeError("此环境未实现经过验证的骨架离线执行隔离")
    lib = ctypes.CDLL("libseccomp.so.2", use_errno=True)
    lib.seccomp_init.argtypes = [ctypes.c_uint32]
    lib.seccomp_init.restype = ctypes.c_void_p
    lib.seccomp_syscall_resolve_name.argtypes = [ctypes.c_char_p]
    lib.seccomp_syscall_resolve_name.restype = ctypes.c_int
    lib.seccomp_rule_add.argtypes = [ctypes.c_void_p, ctypes.c_uint32,
                                    ctypes.c_int, ctypes.c_uint]
    lib.seccomp_load.argtypes = [ctypes.c_void_p]
    lib.seccomp_release.argtypes = [ctypes.c_void_p]
    ctx = lib.seccomp_init(0x7fff0000)  # SCMP_ACT_ALLOW
    if not ctx:
        raise RuntimeError("无法初始化离线执行隔离")
    try:
        deny = 0x00050000 | errno.EPERM  # SCMP_ACT_ERRNO(EPERM)
        for name in ("socket", "socketpair", "connect", "sendto", "sendmsg",
                     "sendmmsg", "socketcall", "io_uring_setup", "io_uring_enter",
                     "io_uring_register"):
            number = lib.seccomp_syscall_resolve_name(name.encode())
            if number < 0:
                if name in ("socket", "connect", "sendto", "sendmsg"):
                    raise RuntimeError(f"未识别关键网络系统调用：{name}")
                continue
            if lib.seccomp_rule_add(ctx, deny, number, 0) != 0:
                raise RuntimeError(f"无法禁止系统调用：{name}")
        if lib.seccomp_load(ctx) != 0:
            raise RuntimeError("无法安装离线执行隔离")
    finally:
        lib.seccomp_release(ctx)
    # Effective test is mandatory before handling data, not a log-only promise.
    import socket
    for family in (socket.AF_INET, socket.AF_INET6):
        try:
            s = socket.socket(family, socket.SOCK_STREAM)
        except PermissionError:
            continue
        s.close()
        raise RuntimeError("离线执行隔离自检失败")

def _run(mode, source, model, roi, *, proxy=None, video_pose=None, progress=None):
    with tempfile.TemporaryDirectory(prefix="bm-pose-") as tmp:
        tmp = Path(tmp)
        request = {"mode": mode, "source": str(source.resolve()),
                   "model": str(model.resolve()), "roi": roi,
                   "proxy": str(proxy.resolve()) if proxy is not None else None,
                   "output": str(tmp / "output.json")}
        if video_pose is not None:
            request["video_pose"] = str(tmp / "video_pose.json")
            (tmp / "video_pose.json").write_text(json.dumps(video_pose), encoding="utf-8")
        req = tmp / "request.json"
        req.write_text(json.dumps(request), encoding="utf-8")
        # No inherited network descriptors; only local files and progress pipe.
        child = subprocess.Popen([sys.executable, "-m", "backend.offline_pose", str(req)],
                                 stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                 stderr=None, text=True, close_fds=True)
        try:
            for line in child.stdout:
                if progress and line.startswith("progress "):
                    count, total = json.loads(line[9:])
                    progress(count, total)
            if child.wait() or not (tmp / "output.json").exists():
                raise RuntimeError("离线骨架工作进程未成功完成，未回退至联网推理")
            return json.loads((tmp / "output.json").read_text(encoding="utf-8"))
        finally:
            if child.poll() is None:
                child.terminate()
                child.wait()

def process(source, proxy, model, roi, progress):
    return _run("VIDEO", source, model, roi, proxy=proxy, progress=progress)

def extract_image_pose(source, video_pose, model, roi):
    return _run("IMAGE", source, model, roi, video_pose=video_pose)

def main():
    deny_worker_network()
    if len(sys.argv) == 2 and sys.argv[1] == "--self-test":
        print("kernel network guard verified", flush=True)
        return
    request = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    from . import pose
    source, model = Path(request["source"]), Path(request["model"])
    if request["mode"] == "VIDEO":
        result = pose.process(source, Path(request["proxy"]), model, request["roi"],
                              lambda n,t: print("progress "+json.dumps([n,t]), flush=True))
    elif request["mode"] == "IMAGE":
        result = pose.extract_image_pose(source, json.loads(Path(request["video_pose"]).read_text(encoding="utf-8")),
                                         model, request["roi"])
    else:
        raise ValueError("Unknown pose mode")
    result["network_isolation"] = "linux-seccomp-deny-network-v1"
    Path(request["output"]).write_text(json.dumps(result, allow_nan=False), encoding="utf-8")

if __name__ == "__main__":
    main()
